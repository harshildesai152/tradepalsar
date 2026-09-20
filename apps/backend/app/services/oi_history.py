"""Assemble the stored OI time series for one index.

Extracted from what was a ~250-line route body that parsed params, built a cache
key, read Postgres, synthesised gaps, enqueued backfill and wrote the cache all
inline. Each of those is a named step here; the route just orchestrates them.

Read order:

    Redis  ->  Postgres  ->  live-gap synthesis  ->  background backfill enqueue

The endpoint NEVER fetches from Angel inline. A user request that can trigger an
Angel fetch is exactly the 26-40s stall `app/engine/oi_backfill.py` was written
to remove; missing expiries are queued for a background job instead.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date as _date
from datetime import datetime, time, timedelta

from app.core.timeframes import IST, MARKET_OPEN, floor_to_bucket, to_ist

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class HistoryRequest:
    """Everything needed to resolve one history read."""

    index: str
    trade_date: _date | None
    from_time: time | None
    to_time: time | None
    include_strikes: bool
    expiries: list[str]
    interval: int


def build_cache_key(req: HistoryRequest, *, current_bucket: str) -> str:
    """Cache key for one history read.

    `current_bucket` is included only for today's data, so today's entry rotates
    naturally at each bucket boundary while past days stay cacheable forever.
    The interval is part of the key -- without it a 15-min read would serve a
    5-min payload (or worse, the reverse).
    """
    expiry_part = ",".join(sorted(req.expiries)) if req.expiries else ""
    return (
        f"oi_history:{req.index}:{req.trade_date or ''}:{current_bucket}:"
        f"{req.from_time.strftime('%H:%M') if req.from_time else ''}:"
        f"{req.to_time.strftime('%H:%M') if req.to_time else ''}:"
        f"strikes={1 if req.include_strikes else 0}:{expiry_part}:i{req.interval}"
    )


def filter_to_valid_expiries(app, index: str, expiries: list[str]) -> list[str]:
    """Drop expiries that do not belong to this index.

    The valid set is warmed in the background; when it is not ready yet we pass
    the request through unfiltered rather than blocking on Angel (DB reads are
    index-scoped, so an unknown expiry simply matches nothing).
    """
    if not expiries:
        return expiries

    from app.engine.oi_backfill import get_valid_expiries, warm_valid_expiries

    valid = get_valid_expiries(index)
    if valid is None:
        warm_valid_expiries(app, index)
        return expiries

    kept = [e for e in expiries if e in valid]
    dropped = [e for e in expiries if e not in valid]
    if dropped:
        logger.warning(
            "oi history %s: dropped expiries not on this index: %s (valid: %s)",
            index, dropped, sorted(valid),
        )
    return kept


async def _live_sources_for(orch, index: str, expiries: list[str]) -> list[dict]:
    """The best available chain per requested expiry, for gap filling."""
    from app.db.repository import latest_index_oi_snapshot

    live = orch.state.oi_analytics if orch else {}
    sources: list[dict] = []

    if not expiries:
        if index in live:
            return [live[index]]
        snap = await latest_index_oi_snapshot(index)
        return [snap] if snap else []

    for expiry in expiries:
        keyed = f"{index}:{expiry}"
        if keyed in live:
            sources.append(live[keyed])
        elif index in live and live[index].get("expiry") == expiry:
            sources.append(live[index])
        else:
            snap = await latest_index_oi_snapshot(index, expiry)
            if snap:
                sources.append(snap)
    return sources


def _missing_buckets(
    result: dict, req: HistoryRequest, now_ist: datetime
) -> list[datetime]:
    """Bucket starts inside the requested window that storage has not written.

    The collector writes on bucket rollover, so the newest one or two buckets of
    a live session are routinely absent. Without filling them a "last 15 minutes"
    query during market hours would come back empty.
    """
    current_bucket = floor_to_bucket(now_ist, req.interval)
    window_end = current_bucket.time()
    window_start = MARKET_OPEN

    if req.from_time and req.from_time > window_start:
        window_start = req.from_time
    if req.to_time and req.to_time < window_end:
        window_end = req.to_time
    if window_start > window_end:
        return []

    # Compare normalised INSTANTS, not ISO strings. Two correct representations
    # of the same moment can differ textually (offset spelling, microseconds),
    # and a string miss here silently marks a stored bucket as missing -- which
    # then gets "filled" with a duplicate synthetic row.
    stored: set[datetime] = set()
    for row in result.get("summary", []):
        raw = row.get("bucket")
        if not raw:
            continue
        try:
            parsed = raw if isinstance(raw, datetime) else datetime.fromisoformat(raw)
        except (TypeError, ValueError):
            continue
        stored.add(to_ist(parsed))

    cursor = to_ist(datetime.combine(now_ist.date(), window_start))
    end = to_ist(datetime.combine(now_ist.date(), window_end))

    missing = []
    while cursor <= end:
        if cursor not in stored:
            missing.append(cursor)
        cursor += timedelta(minutes=req.interval)
    return missing


async def synthesize_live_buckets(
    result: dict, req: HistoryRequest, orch, now_ist: datetime
) -> dict:
    """Fill not-yet-written buckets from the live chain.

    Each missing bucket gets a COPY of the latest snapshot -- a flat fill, not an
    interpolation. That is deliberate: OI between two observations is genuinely
    unknown, and inventing a slope would draw a trend that never happened. The
    response sets `synthesized: true` so the client can tell.
    """
    missing = _missing_buckets(result, req, now_ist)
    if not missing:
        return result

    sources = await _live_sources_for(orch, req.index, req.expiries)
    if not sources:
        return result

    summary_rows, strike_rows = [], []
    for bucket in missing:
        bucket_iso = bucket.isoformat()
        for live in sources:
            if not live.get("spot"):
                continue
            expiry = live.get("expiry")
            summary_rows.append({
                "bucket": bucket_iso,
                "expiry": expiry,
                "spot": live.get("spot", 0.0),
                "atm_strike": live.get("atm_strike", 0.0),
                "total_call_oi": live.get("total_call_oi", 0.0),
                "total_put_oi": live.get("total_put_oi", 0.0),
                # A flat fill carries the LEVEL forward but NOT the change:
                # copying the source delta into every filled bucket would
                # assert the same OI flow happened N times, and a coarser
                # fold sums those deltas.
                "total_call_oi_change": 0.0,
                "total_put_oi_change": 0.0,
                "pcr_oi": live.get("pcr_oi", 0.0),
                "pcr_volume": live.get("pcr_volume", 0.0),
                "max_pain": live.get("max_pain", 0.0),
            })
            if not req.include_strikes:
                continue
            for s in live.get("strikes", []) or []:
                if not isinstance(s, dict):
                    continue
                strike_rows.append({
                    "bucket": bucket_iso,
                    "expiry": expiry,
                    "strike": s.get("strike", 0.0),
                    "call_oi": s.get("call_oi", 0.0),
                    "put_oi": s.get("put_oi", 0.0),
                    # Zero for the same reason as the summary rows above.
                    "call_oi_change": 0.0,
                    "put_oi_change": 0.0,
                    "call_ltp": s.get("call_ltp", 0.0),
                    "put_ltp": s.get("put_ltp", 0.0),
                    "call_volume": s.get("call_volume", 0.0),
                    "put_volume": s.get("put_volume", 0.0),
                })

    if not summary_rows:
        return result

    result["synthesized"] = True
    result["summary"] = sorted(
        result.get("summary", []) + summary_rows, key=lambda r: r["bucket"]
    )
    if strike_rows:
        result["strikes"] = sorted(
            result.get("strikes", []) + strike_rows,
            key=lambda r: (r["bucket"], r["strike"]),
        )
    result["count"] = len(result["summary"])
    return result


def enqueue_missing_expiries(app, result: dict, req: HistoryRequest) -> dict:
    """Queue a background fetch for requested expiries with no stored rows.

    Never blocks the response: the caller gets whatever exists now, and a later
    request sees the filled data.
    """
    if not req.expiries:
        return result

    stored = {row.get("expiry") for row in result.get("summary", [])}
    missing = [e for e in req.expiries if e not in stored]
    if missing:
        try:
            from app.engine.oi_backfill import enqueue_missing

            enqueue_missing(app, req.index, missing)
        except Exception:
            logger.exception("oi history: backfill enqueue failed for %s", req.index)
    result["missing_expiries"] = sorted(missing)
    return result


async def _load_via_bucket_cache(app, orch, req: HistoryRequest, now_ist: datetime):
    """Redis-per-bucket read, or None when this path does not apply.

        Redis (hits)  ->  Postgres (misses only)  ->  Angel (current bucket only)

    Returns None -- so the caller falls back to the plain query -- when there is
    no expiry filter, because the bucket keys are (index, date, expiry, bucket)
    and an unenumerable expiry set cannot be looked up.
    """
    from app.db.repository import load_index_oi_history
    from app.services import oi_bucket_cache as bc

    if not req.expiries:
        return None

    trade_date = req.trade_date or now_ist.date()
    wanted = bc.expected_buckets(
        trade_date, req.from_time, req.to_time, req.interval, now_ist
    )
    if not wanted:
        return None

    try:
        hits, misses = await bc.read_cached_buckets(
            req.index, trade_date, req.expiries, wanted,
            include_strikes=req.include_strikes,
        )
    except Exception:
        logger.exception("oi history: bucket cache read failed")
        return None

    grouped = dict(hits)
    fetched: dict = {}

    if misses:
        # One query spanning the missing range. Buckets inside it that Redis
        # already served are simply overwritten with identical data -- cheaper
        # than issuing a query per gap.
        gap = await load_index_oi_history(
            req.index,
            trade_date,
            misses[0].time(),
            misses[-1].time(),
            include_strikes=req.include_strikes,
            expiries=req.expiries,
            interval=req.interval,
        )
        fetched = bc.group_rows_by_bucket(gap.get("summary", []), gap.get("strikes", []))
        grouped.update(fetched)

        # Still missing the newest bucket? The collector has not written it yet.
        # Fill it from the live chain the collector already holds -- never by
        # issuing an Angel request from inside a user's HTTP call.
        current_iso = floor_to_bucket(now_ist, req.interval).isoformat()
        if trade_date == now_ist.date() and not any(
            b == current_iso for _, b in grouped
        ):
            live = await bc.fill_current_bucket_from_angel(
                app, orch, req.index, req.expiries, now_ist, req.interval
            )
            grouped.update(live)
            fetched.update(live)

    if not grouped:
        return None

    if fetched:
        try:
            await bc.write_cached_buckets(
                req.index, trade_date, fetched,
                include_strikes=req.include_strikes,
                now_ist=now_ist, interval=req.interval,
            )
        except Exception:
            logger.exception("oi history: bucket cache write failed")

    summary, strikes = bc.flatten_buckets(grouped)
    return {
        "index": req.index,
        "trade_date": trade_date.isoformat(),
        "from": req.from_time.strftime("%H:%M") if req.from_time else None,
        "to": req.to_time.strftime("%H:%M") if req.to_time else None,
        "expiry": req.expiries[0] if req.expiries else None,
        "expiries": req.expiries,
        "count": len(summary),
        "summary": summary,
        "strikes": strikes,
        "bucket_cache": {"hits": len(hits), "fetched": len(fetched)},
    }


async def load_history(app, orch, req: HistoryRequest) -> dict:
    """The full read: cache, storage, gap fill, backfill enqueue, cache write."""
    from app.core.config import get_settings
    from app.db.cache import get_oi_history, set_oi_history
    from app.db.repository import load_index_oi_history

    now_ist = datetime.now(IST)
    is_today = req.trade_date is None or req.trade_date == now_ist.date()
    current_bucket = (
        floor_to_bucket(now_ist, req.interval).strftime("%H:%M") if is_today else ""
    )
    cache_key = build_cache_key(req, current_bucket=current_bucket)

    result = None
    try:
        cached = await get_oi_history(cache_key)
        if cached and cached.get("summary"):
            result = cached
            result["cached"] = True
    except Exception:
        logger.exception("oi history: cache read failed")

    if result is None:
        req.expiries = filter_to_valid_expiries(app, req.index, req.expiries)
        # Per-bucket path: reuse every bucket Redis already holds and read only
        # the gap from Postgres. Needs an explicit expiry list, since without
        # one the cache keys cannot be enumerated.
        result = await _load_via_bucket_cache(app, orch, req, now_ist)
        if result is None:
            result = await load_index_oi_history(
                req.index,
                req.trade_date,
                req.from_time,
                req.to_time,
                include_strikes=req.include_strikes,
                expiries=req.expiries,
                interval=req.interval,
            )
        result["cached"] = False

    if is_today and now_ist.time() >= MARKET_OPEN:
        result = await synthesize_live_buckets(result, req, orch, now_ist)

    result = enqueue_missing_expiries(app, result, req)
    result["interval"] = req.interval

    # Never cache a synthesised payload: its filled buckets are a guess that
    # real data will replace within one bucket.
    if result.get("summary") and not result.get("synthesized") and not result.get("cached"):
        try:
            await set_oi_history(cache_key, result, get_settings().oi_history_cache_ttl)
        except Exception:
            logger.exception("oi history: cache write failed")

    return result
