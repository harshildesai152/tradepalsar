"""Per-bucket OI caching: Redis first, Postgres for the gap, Angel last.

THE PROBLEM THIS SOLVES
-----------------------
The whole-response cache keys on the entire request, including the current
bucket. A poll at 11:34 and one at 11:37 therefore produce different keys, so
the 11:37 request misses completely and re-reads the WHOLE day from Postgres --
even though exactly one new 5-minute bucket appeared.

Caching per bucket instead:

    11:34  ->  buckets 09:15..11:30 served from Redis
    11:37  ->  buckets 09:15..11:30 still served from Redis (same keys),
               only 11:35 is fetched, then cached

A completed bucket is IMMUTABLE -- the market has moved past it and the
collector will never rewrite it -- which is what makes a long TTL safe. The
in-progress bucket is still being written, so it gets a short TTL instead.

THE FALLBACK CHAIN
------------------
    Redis  ->  Postgres (gap only)  ->  Angel (only if still missing)

The Angel leg is deliberately narrow. Angel has no historical option-OI API:
its chain endpoint returns the CURRENT chain and nothing else. So Angel can
only ever fill the newest bucket, never a gap from two hours ago. Asking it for
old data would burn rate-limit budget and return today's numbers stamped with a
historical timestamp -- worse than an honest hole. Older gaps stay gaps.
"""
from __future__ import annotations

import logging
from datetime import date as _date
from datetime import datetime, timedelta

from app.core.config import get_settings
from app.core.timeframes import IST, floor_to_bucket, to_ist

logger = logging.getLogger(__name__)


from datetime import time as _time

def _is_complete(bucket: datetime, now: datetime, interval: int) -> bool:
    """True once the market has moved past `bucket`, making it immutable."""
    if bucket.time().hour == 15 and bucket.time().minute == 40:
        return now.time() >= _time(15, 40)
    return bucket + timedelta(minutes=interval) <= now


def expected_buckets(
    trade_date: _date,
    from_time,
    to_time,
    interval: int,
    now_ist: datetime,
) -> list[datetime]:
    """Every bucket start the caller is asking for, oldest first.

    Capped at the current bucket for today -- there is nothing to serve for a
    slot the market has not reached yet, and generating those would make the
    cache chase keys that can never exist.
    """
    from app.core.timeframes import MARKET_CLOSE, MARKET_OPEN

    start_time = from_time or MARKET_OPEN
    end_time = to_time or MARKET_CLOSE

    if trade_date == now_ist.date():
        current = floor_to_bucket(now_ist, interval).time()
        if current < end_time:
            end_time = current

    if start_time > end_time:
        return []

    cursor = to_ist(datetime.combine(trade_date, start_time))
    end = to_ist(datetime.combine(trade_date, end_time))

    out = []
    while cursor <= end:
        b_dt = cursor
        if interval == 3 and b_dt.time().hour == 15 and b_dt.time().minute == 39:
            b_dt = b_dt.replace(minute=40)
        out.append(b_dt)
        cursor += timedelta(minutes=interval)
    return out


async def read_cached_buckets(
    index: str,
    trade_date: _date,
    expiries: list[str],
    buckets: list[datetime],
    *,
    include_strikes: bool,
) -> tuple[dict[tuple[str, str], dict], list[datetime]]:
    """Fetch what Redis already has.

    Returns `(hits, misses)` where hits is keyed by `(expiry, bucket_iso)` and
    misses lists the bucket starts that must come from Postgres. A bucket counts
    as a hit only when EVERY requested expiry is present for it -- a partial
    bucket would otherwise silently drop an expiry from the response.
    """
    from app.db.cache import bucket_key, get_buckets

    if not buckets:
        return {}, []

    date_str = trade_date.isoformat()
    # With no expiry filter we cannot enumerate keys, so the per-bucket cache
    # does not apply; the caller falls back to the whole-response path.
    if not expiries:
        return {}, list(buckets)

    keys: dict[str, tuple[str, str]] = {}
    for bucket in buckets:
        iso = bucket.isoformat()
        for expiry in expiries:
            keys[bucket_key(index, date_str, expiry, iso, strikes=include_strikes)] = (
                expiry,
                iso,
            )

    raw = await get_buckets(list(keys))

    hits: dict[tuple[str, str], dict] = {}
    for key, payload in raw.items():
        hits[keys[key]] = payload

    misses = [
        b for b in buckets
        if not all((e, b.isoformat()) in hits for e in expiries)
    ]
    return hits, misses


async def write_cached_buckets(
    index: str,
    trade_date: _date,
    rows_by_bucket: dict[tuple[str, str], dict],
    *,
    include_strikes: bool,
    now_ist: datetime,
    interval: int,
) -> None:
    """Cache freshly-read buckets, with a long TTL only for completed ones."""
    from app.db.cache import bucket_key, set_buckets

    if not rows_by_bucket:
        return

    cfg = get_settings()
    date_str = trade_date.isoformat()
    completed: dict[str, dict] = {}
    live: dict[str, dict] = {}

    for (expiry, bucket_iso), payload in rows_by_bucket.items():
        key = bucket_key(index, date_str, expiry, bucket_iso, strikes=include_strikes)
        try:
            bucket_dt = to_ist(datetime.fromisoformat(bucket_iso))
        except (TypeError, ValueError):
            continue
        if _is_complete(bucket_dt, now_ist, interval):
            completed[key] = payload
        else:
            live[key] = payload

    if completed:
        await set_buckets(completed, cfg.oi_bucket_ttl)
    if live:
        await set_buckets(live, cfg.oi_bucket_live_ttl)


def group_rows_by_bucket(
    summary: list[dict], strikes: list[dict]
) -> dict[tuple[str, str], dict]:
    """Reshape flat query results into one cacheable unit per (expiry, bucket)."""
    grouped: dict[tuple[str, str], dict] = {}

    for row in summary:
        key = (row.get("expiry") or "", row.get("bucket") or "")
        grouped.setdefault(key, {"summary": None, "strikes": []})["summary"] = row

    for row in strikes:
        key = (row.get("expiry") or "", row.get("bucket") or "")
        grouped.setdefault(key, {"summary": None, "strikes": []})["strikes"].append(row)

    return grouped


def flatten_buckets(
    grouped: dict[tuple[str, str], dict]
) -> tuple[list[dict], list[dict]]:
    """Inverse of `group_rows_by_bucket`, back to the response shape."""
    summary: list[dict] = []
    strikes: list[dict] = []
    for payload in grouped.values():
        if payload.get("summary"):
            summary.append(payload["summary"])
        strikes.extend(payload.get("strikes") or [])

    summary.sort(key=lambda r: (r.get("bucket") or "", r.get("expiry") or ""))
    strikes.sort(
        key=lambda r: (r.get("bucket") or "", r.get("strike") or 0, r.get("expiry") or "")
    )
    return summary, strikes


async def fill_current_bucket_from_angel(
    app, orch, index: str, expiries: list[str], now_ist: datetime, interval: int
) -> dict[tuple[str, str], dict]:
    """Last resort for the CURRENT bucket only, straight from the live chain.

    Angel exposes no historical option OI, so this can only ever produce the
    bucket the market is in right now. It reads the chain the collector already
    holds in memory rather than issuing a fetch -- a user request must never
    spend Angel rate-limit budget (see app/engine/oi_backfill.py for the 26-40s
    in-request stall this rule exists to prevent).
    """
    live = orch.state.oi_analytics if orch else {}
    if not live:
        return {}

    bucket_iso = floor_to_bucket(now_ist, interval).isoformat()
    out: dict[tuple[str, str], dict] = {}

    for expiry in expiries or [None]:
        chain = None
        if expiry and f"{index}:{expiry}" in live:
            chain = live[f"{index}:{expiry}"]
        elif index in live and (expiry is None or live[index].get("expiry") == expiry):
            chain = live[index]
        if not chain or not chain.get("spot"):
            continue

        resolved = chain.get("expiry") or expiry or ""
        out[(resolved, bucket_iso)] = {
            "summary": {
                "bucket": bucket_iso,
                "expiry": resolved,
                "spot": chain.get("spot", 0.0),
                "atm_strike": chain.get("atm_strike", 0.0),
                "total_call_oi": chain.get("total_call_oi", 0.0),
                "total_put_oi": chain.get("total_put_oi", 0.0),
                "total_call_oi_change": chain.get("total_call_oi_change", 0.0),
                "total_put_oi_change": chain.get("total_put_oi_change", 0.0),
                "pcr_oi": chain.get("pcr_oi", 0.0),
                "pcr_volume": chain.get("pcr_volume", 0.0),
                "max_pain": chain.get("max_pain", 0.0),
            },
            "strikes": [
                {
                    "bucket": bucket_iso,
                    "expiry": resolved,
                    "strike": s.get("strike", 0.0),
                    "call_oi": s.get("call_oi", 0.0),
                    "put_oi": s.get("put_oi", 0.0),
                    "call_oi_change": s.get("call_oi_change", 0.0),
                    "put_oi_change": s.get("put_oi_change", 0.0),
                    "call_ltp": s.get("call_ltp", 0.0),
                    "put_ltp": s.get("put_ltp", 0.0),
                    "call_volume": s.get("call_volume", 0.0),
                    "put_volume": s.get("put_volume", 0.0),
                }
                for s in (chain.get("strikes") or [])
                if isinstance(s, dict)
            ],
        }
    return out


async def warm_from_analytics(
    index: str,
    bucket: datetime,
    analytics_by_key: dict,
    *,
    interval: int,
) -> int:
    """Populate the bucket cache straight from what the collector just wrote.

    Called by the persistence loops immediately after `save_index_oi_5m`. The
    chain is already in memory at that moment, so caching it costs one pipelined
    Redis round-trip and saves the next reader a Postgres query for a bucket we
    were literally just holding.

    Without this, every 5-minute rollover guarantees a cold miss: the collector
    writes the bucket, then the first user to ask for it pays for a DB read of
    data that was in RAM seconds earlier.

    Returns the number of (expiry, bucket) units cached.
    """
    from app.db.cache import bucket_key, set_buckets

    if not analytics_by_key:
        return 0

    cfg = get_settings()
    bucket_iso = bucket.isoformat()
    trade_date = bucket.astimezone(IST).date().isoformat()

    # The orchestrator keys analytics as both "INDEX" and "INDEX:EXPIRY",
    # pointing at the same dict. Dedupe by the resolved expiry so a chain is
    # not cached twice under two names.
    by_expiry: dict[str, dict] = {}
    for key, chain in analytics_by_key.items():
        if not isinstance(chain, dict) or not chain.get("spot"):
            continue
        base = key.split(":", 1)[0]
        if base != index:
            continue
        expiry = chain.get("expiry") or ""
        if expiry:
            by_expiry.setdefault(expiry, chain)

    if not by_expiry:
        return 0

    summary_entries: dict[str, dict] = {}
    strike_entries: dict[str, dict] = {}

    for expiry, chain in by_expiry.items():
        summary = {
            "bucket": bucket_iso,
            "expiry": expiry,
            "spot": chain.get("spot", 0.0),
            "atm_strike": chain.get("atm_strike", 0.0),
            "total_call_oi": chain.get("total_call_oi", 0.0),
            "total_put_oi": chain.get("total_put_oi", 0.0),
            "total_call_oi_change": chain.get("total_call_oi_change", 0.0),
            "total_put_oi_change": chain.get("total_put_oi_change", 0.0),
            "pcr_oi": chain.get("pcr_oi", 0.0),
            "pcr_volume": chain.get("pcr_volume", 0.0),
            "max_pain": chain.get("max_pain", 0.0),
        }
        strikes = [
            {
                "bucket": bucket_iso,
                "expiry": expiry,
                "strike": s.get("strike", 0.0),
                "call_oi": s.get("call_oi", 0.0),
                "put_oi": s.get("put_oi", 0.0),
                "call_oi_change": s.get("call_oi_change", 0.0),
                "put_oi_change": s.get("put_oi_change", 0.0),
                "call_ltp": s.get("call_ltp", 0.0),
                "put_ltp": s.get("put_ltp", 0.0),
                "call_volume": s.get("call_volume", 0.0),
                "put_volume": s.get("put_volume", 0.0),
            }
            for s in (chain.get("strikes") or [])
            if isinstance(s, dict)
        ]
        summary_entries[
            bucket_key(index, trade_date, expiry, bucket_iso, strikes=False)
        ] = {"summary": summary, "strikes": []}
        strike_entries[
            bucket_key(index, trade_date, expiry, bucket_iso, strikes=True)
        ] = {"summary": summary, "strikes": strikes}

    # The bucket being written has just rolled over, so it is complete and gets
    # the long TTL.
    ttl = cfg.oi_bucket_ttl
    await set_buckets(summary_entries, ttl)
    await set_buckets(strike_entries, ttl)
    return len(by_expiry)
