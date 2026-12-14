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

import asyncio
import gzip
import json
import logging
import time as _mono
from dataclasses import dataclass, replace
from datetime import date as _date
from datetime import datetime, time, timedelta

from app.core.timeframes import IST, MARKET_OPEN, OI_BUCKET_MINUTES, floor_to_bucket, to_ist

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
        current_dt = floor_to_bucket(now_ist, req.interval)
        current_iso = current_dt.isoformat()
        if (
            trade_date == now_ist.date()
            and current_dt in wanted
            and not any(b == current_iso for _, b in grouped)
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


def fill_missing_buckets(result: dict, req: HistoryRequest, now_ist: datetime) -> dict:
    """Disabled: never synthesize, forward-fill, or generate missing bucket records."""
    return result



async def _rebase_on_prev_close(index: str, result: dict) -> None:
    """Measure every change in `result` against the previous session's stored close."""
    from app.db.repository import index_prev_close_bases
    from app.engine.oi_prev_close import rebase_history

    try:
        day = _date.fromisoformat(str(result.get("trade_date")))
    except (TypeError, ValueError):
        return
    summary, strikes = result.get("summary") or [], result.get("strikes") or []
    try:
        bases = await index_prev_close_bases(
            index, {r.get("expiry") for r in summary} | {r.get("expiry") for r in strikes}, day
        )
        rebase_history(summary, strikes, bases)
    except Exception:
        logger.exception("oi history: prev-close rebase failed for %s", index)


def _cache_key_now(req: HistoryRequest, now_ist: datetime) -> str:
    is_today = req.trade_date is None or req.trade_date == now_ist.date()
    current_bucket = (
        floor_to_bucket(now_ist, req.interval).strftime("%H:%M") if is_today else ""
    )
    return build_cache_key(req, current_bucket=current_bucket)


async def load_history(app, orch, req: HistoryRequest, *, refresh: bool = False) -> dict:
    """The full read: cache, storage, gap fill, backfill enqueue, cache write.

    refresh=True skips the Redis read (used right after a bucket is persisted,
    when the cached entry for the current bucket may predate it).
    """
    from app.core.config import get_settings
    from app.db.cache import get_oi_history, set_oi_history
    from app.db.repository import load_index_oi_history

    now_ist = datetime.now(IST)
    cache_key = _cache_key_now(req, now_ist)

    result = None
    try:
        cached = None if refresh else await get_oi_history(cache_key)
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

    # Redis / bucket-cache payloads may predate the previous-close fix, so the
    # changes are re-measured here too (idempotent; the Postgres path already
    # did it before folding). Only at stored resolution: a folded row's change
    # is a within-bucket delta and is already derived from corrected rows.
    if req.interval <= OI_BUCKET_MINUTES and (result.get("summary") or result.get("strikes")):
        await _rebase_on_prev_close(req.index, result)

    result = fill_missing_buckets(result, req, now_ist)
    result = enqueue_missing_expiries(app, result, req)
    result["interval"] = req.interval

    if result.get("summary") and not result.get("cached"):
        try:
            await set_oi_history(cache_key, result, get_settings().oi_history_cache_ttl)
        except Exception:
            logger.exception("oi history: cache write failed")

    return result


# --- Serialized-response cache -------------------------------------------------
# A full-day strike history is ~25k rows / ~6 MB of JSON. Running it through
# response_model validation + jsonable_encoder cost ~1s of CPU per request on a
# laptop and ~10s on Render's free 0.1 CPU. So the body is serialized with plain
# json.dumps ONCE per cache key (the key rotates every bucket) and kept gzipped
# (~75 KB) in process memory; repeat reads are a dict lookup.
_BODY_TTL_S = 290  # < one 3-min bucket + slack; today's key rotates anyway
_BODY_MAX = 32     # gzipped bodies are small; this bounds memory to a few MB
_bodies: dict[str, tuple[float, bytes]] = {}  # key -> (expires_at, gzip body)
_locks: dict[str, asyncio.Lock] = {}
# Requests seen lately (key without bucket -> (last_seen, request)). After the
# collector writes a bucket these are rebuilt in the background, so the first
# user read of a new bucket is a cache hit too, not a cold DB load.
_recent: dict[str, tuple[float, HistoryRequest]] = {}
_RECENT_S = 600
_RECENT_MAX = 12
_bg: set[asyncio.Task] = set()


def _json_default(o):
    from app.core.jsonresponse import _stamp_ist

    if isinstance(o, datetime):
        return _stamp_ist(o).isoformat()
    if isinstance(o, _date):
        return o.isoformat()
    raise TypeError(f"not JSON serializable: {type(o).__name__}")


# Last good body per request (key WITHOUT the bucket). When today's key rotates
# at a bucket boundary, the first read used to rebuild the whole day cold --
# 10-30s on Render's small CPU, so opening the page showed a spinner that long.
# Now that read gets the previous body at once (it lacks at most the bucket that
# just closed; the page fills the forming bucket from the live snapshot) and the
# new body is built in the background for the next poll.
_last_body: dict[str, tuple[float, bytes]] = {}  # base key -> (stored_at, body)
_SWR_MAX_AGE_S = 600
_LAST_MAX = 48
_bg_keys: set[str] = set()


async def load_history_gzip(app, orch, req: HistoryRequest, *, refresh: bool = False) -> bytes:
    """`load_history`, serialized to gzipped JSON and cached per bucket."""
    base_key = build_cache_key(req, current_bucket="")
    if not refresh:
        _recent[base_key] = (_mono.monotonic(), replace(req, expiries=list(req.expiries)))
    now_ist = datetime.now(IST)
    key = _cache_key_now(req, now_ist)
    hit = _bodies.get(key)
    if hit and hit[0] > _mono.monotonic() and not refresh:
        return hit[1]

    is_today = req.trade_date is None or req.trade_date == now_ist.date()
    stale = _last_body.get(base_key)
    if (
        not refresh
        and is_today
        and stale
        and _mono.monotonic() - stale[0] < _SWR_MAX_AGE_S
    ):
        if key not in _bg_keys:
            _bg_keys.add(key)
            job = replace(req, expiries=list(req.expiries))

            async def _refresh_in_background() -> None:
                try:
                    await _compute_body(app, orch, job, key, base_key, refresh=False)
                except Exception:
                    logger.exception("oi history: background rebuild failed for %s", req.index)
                finally:
                    _bg_keys.discard(key)

            t = asyncio.create_task(_refresh_in_background())
            _bg.add(t)
            t.add_done_callback(_bg.discard)
        return stale[1]

    return await _compute_body(app, orch, req, key, base_key, refresh=refresh)


async def _compute_body(app, orch, req: HistoryRequest, key: str, base_key: str, *, refresh: bool) -> bytes:
    # One computation per key: concurrent cold requests wait for the first.
    lock = _locks.setdefault(key, asyncio.Lock())
    async with lock:
        hit = _bodies.get(key)
        if hit and hit[0] > _mono.monotonic() and not refresh:
            return hit[1]
        result = await load_history(app, orch, req, refresh=refresh)
        # Same shape the response_model produced.
        result.setdefault("synthesized", False)
        result.setdefault("missing_expiries", [])
        result.pop("bucket_cache", None)
        # Serialize + gzip in a thread: seconds of CPU on Render's 0.1 CPU.
        body = await asyncio.to_thread(
            lambda: gzip.compress(
                json.dumps(result, separators=(",", ":"), default=_json_default).encode(),
                compresslevel=5,
            )
        )
        if result.get("summary"):  # never pin an empty answer
            now = _mono.monotonic()
            for k in [k for k, (exp, _) in _bodies.items() if exp <= now]:
                _bodies.pop(k, None)
            while len(_bodies) >= _BODY_MAX:
                _bodies.pop(next(iter(_bodies)))
            _bodies[key] = (now + _BODY_TTL_S, body)
            _last_body.pop(base_key, None)
            while len(_last_body) >= _LAST_MAX:
                _last_body.pop(next(iter(_last_body)))
            _last_body[base_key] = (now, body)
    if not lock.locked():
        _locks.pop(key, None)
    return body


async def _rewarm(app, orch, indices: set[str]) -> None:
    now = _mono.monotonic()
    for k in [k for k, (seen, _) in _recent.items() if now - seen > _RECENT_S]:
        _recent.pop(k, None)
    today = datetime.now(IST).date()
    # Newest first; the cap bounds background CPU on a 0.1-CPU instance.
    reqs = sorted(_recent.values(), key=lambda v: v[0], reverse=True)[:_RECENT_MAX]
    for _, req in reqs:
        if req.index not in indices or (req.trade_date and req.trade_date != today):
            continue
        try:
            await load_history_gzip(app, orch, replace(req, expiries=list(req.expiries)), refresh=True)
        except Exception:
            logger.exception("oi history: rewarm failed for %s", req.index)


def schedule_rewarm(app, orch, indices) -> None:
    """Fire-and-forget rebuild of recently requested histories for `indices`."""
    t = asyncio.create_task(_rewarm(app, orch, set(indices)))
    _bg.add(t)
    t.add_done_callback(_bg.discard)
