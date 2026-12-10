"""Assemble the OI Analytics page payload for one index.

    expiry choices (instrument master + stored buckets)
      -> stored history for the selected expiries (oi_history, cached)
      -> app.engine.oi_dashboard.build_dashboard (all the maths)

Never fetches the option chain from Angel inline: history reads go through
`oi_history.load_history`, which only reads Redis / Postgres and queues
background backfill for anything missing. The instrument master read is the
same cached scrip-master lookup the /expiries endpoint already uses.
"""
from __future__ import annotations

import asyncio
import logging
import time as _mono
from datetime import date, datetime, time

from app.core.timeframes import IST, MARKET_OPEN, OI_BUCKET_MINUTES, floor_to_bucket
from app.engine import oi_dashboard as engine

logger = logging.getLogger(__name__)

# (index, expiries, to, from, strike_count, bucket) -> (expires_at, payload).
_CACHE_TTL_S = 45
_CACHE_MAX = 64
_cache: dict[tuple, tuple[float, dict]] = {}

# Speed (Dec 2026): the whole day is read ONCE per (index, expiries, 3-min
# bucket) and kept indexed in memory. Moving the time window or the strike
# range is then pure in-memory maths (milliseconds) instead of a fresh
# ~25k-row history read per window (seconds on Render's small CPU). After the
# collector stores a bucket, recently used days are reloaded in the background
# (`schedule_rewarm`), so the first read of a new bucket is warm too.
_DAY_TTL_S = 75          # also refreshes mid-bucket once the bucket is stored
_DAY_MAX = 8
_day: dict[tuple, tuple[float, dict]] = {}   # key -> (expires_at, day)
_day_locks: dict[tuple, asyncio.Lock] = {}
_recent_days: dict[tuple, float] = {}        # (index, expiries) -> last used
_RECENT_S = 600
_bg: set = set()


async def _stored_expiries(index: str) -> tuple[date | None, set[str]]:
    """Trade day the stored data is for (today, else the last session) and its expiries."""
    from app.db.repository import count_index_oi_buckets

    try:
        res = await count_index_oi_buckets(index_name=index)
    except Exception:
        logger.exception("oi dashboard: bucket count failed for %s", index)
        return None, set()
    day = None
    try:
        day = date.fromisoformat(str(res.get("trade_date")))
    except (TypeError, ValueError):
        pass
    stored: set[str] = set()
    for p in res.get("per_index") or []:
        if str(p.get("index_name", "")).upper() == index.upper():
            stored |= {str(e.get("expiry", "")).upper() for e in p.get("expiries") or [] if e.get("bucket_count")}
    return day, stored


async def _all_expiries(app, index: str, stored: set[str]) -> list[str]:
    """Every contract expiry for the index; stored expiries if the master is unavailable."""
    source = getattr(app.state, "data_source", None)
    if source is not None and hasattr(source, "get_available_expiries"):
        try:
            exps = await source.get_available_expiries(index)
            if exps:
                return list(exps)
        except Exception:
            logger.exception("oi dashboard: instrument master expiries failed for %s", index)
    return sorted(stored, key=lambda e: engine.parse_expiry(e) or date.max)


_META_TTL_S = 60
_meta: dict[str, tuple[float, tuple]] = {}


async def _expiry_meta(app, index: str) -> tuple[date | None, set[str], list[str]]:
    """(data day, stored expiries, all contract expiries), cached a minute per index.

    These were two reads (a Postgres count + the instrument master) on every
    request; the expiry set only changes when a new expiry starts collecting.
    """
    hit = _meta.get(index)
    if hit and hit[0] > _mono.monotonic():
        return hit[1]
    data_day, stored = await _stored_expiries(index)
    all_exps = await _all_expiries(app, index, stored)
    val = (data_day, stored, all_exps)
    if stored:  # don't pin an empty answer from a failed read
        _meta[index] = (_mono.monotonic() + _META_TTL_S, val)
    return val


async def load_dashboard(
    app,
    orch,
    index: str,
    *,
    expiries: list[str] | None,
    to_time: time | None,
    strike_count: int | None,
    from_time: time | None = None,
) -> dict:
    """The full OI Analytics payload. `expiries=None` means every offered expiry with data."""
    from app.services import oi_history

    now = datetime.now(IST)
    data_day, stored, all_exps = await _expiry_meta(app, index)
    ref_day = data_day or now.date()
    options = engine.expiry_options(all_exps, ref_day, stored)
    # An expiry with stored data that the calendar no longer lists (e.g. after
    # the session that expired it) is still offered, so the last session shows.
    offered = {o["expiry"] for o in options}
    for e in sorted(stored - offered, key=lambda x: engine.parse_expiry(x) or date.max):
        d = engine.parse_expiry(e)
        if d is not None and d >= ref_day:
            continue  # beyond the offered window on purpose
        options.insert(0, {"expiry": e, "label": engine.expiry_label(e), "type": "Expiry", "has_data": True})

    all_selected = not expiries
    if all_selected:
        selected = [o["expiry"] for o in options if o["has_data"]]
    else:
        selected = [e.upper() for e in expiries]

    meta = {
        "index": index,
        "trade_date": ref_day.isoformat(),
        "expiry_options": options,
        "all_expiries": all_selected,
        "expiries": selected,
    }
    if not selected:
        return {**meta, "has_data": False, "loaded_expiries": [],
                "missing_expiries": [o["expiry"] for o in options]}

    key = (index, tuple(sorted(selected)), to_time.strftime("%H:%M") if to_time else "",
           from_time.strftime("%H:%M") if from_time else "", strike_count, floor_to_bucket(now, OI_BUCKET_MINUTES).strftime("%Y%m%d%H%M"))
    hit = _cache.get(key)
    if hit and hit[0] > _mono.monotonic():
        return {**hit[1], **meta}

    day = await _load_day(app, orch, index, selected)
    payload = engine.build_from_prepared(
        index, day["prep"], to_time=to_time, from_time=from_time, strike_count=strike_count,
        open_baseline=True, candle_end=True,
    )
    loaded = day["loaded"]
    payload.update({
        "loaded_expiries": loaded,
        "missing_expiries": [e for e in selected if e not in loaded],
    })
    if day.get("trade_date"):
        meta["trade_date"] = str(day["trade_date"])
    if payload.get("has_data"):
        now_m = _mono.monotonic()
        for k in [k for k, (exp, _) in _cache.items() if exp <= now_m]:
            _cache.pop(k, None)
        while len(_cache) >= _CACHE_MAX:
            _cache.pop(next(iter(_cache)))
        _cache[key] = (now_m + _CACHE_TTL_S, payload)
    return {**payload, **meta}


def _day_key(index: str, selected: list[str]) -> tuple:
    return (index, tuple(sorted(selected)),
            floor_to_bucket(datetime.now(IST), OI_BUCKET_MINUTES).strftime("%Y%m%d%H%M"))


async def _load_day(app, orch, index: str, selected: list[str], *, refresh: bool = False) -> dict:
    """The day's history for these expiries, indexed for the engine (cached, single-flight)."""
    from app.services import oi_history

    key = _day_key(index, selected)
    if not refresh:
        _recent_days[(index, key[1])] = _mono.monotonic()
        hit = _day.get(key)
        if hit and hit[0] > _mono.monotonic():
            return hit[1]
    lock = _day_locks.setdefault(key, asyncio.Lock())
    async with lock:
        hit = _day.get(key)
        if hit and hit[0] > _mono.monotonic() and not refresh:
            return hit[1]
        req = oi_history.HistoryRequest(
            index=index,
            trade_date=None,          # today, else the last session with data
            from_time=MARKET_OPEN,
            to_time=None,             # whole day; the window is picked in memory
            include_strikes=True,
            expiries=list(selected),
            interval=OI_BUCKET_MINUTES,
        )
        history = await oi_history.load_history(app, orch, req, refresh=refresh)
        # Only the selected expiries count, whatever a cache layer handed back.
        want = set(selected)
        summary = [r for r in history.get("summary") or [] if str(r.get("expiry", "")).upper() in want]
        strikes = [r for r in history.get("strikes") or [] if str(r.get("expiry", "")).upper() in want]
        prep = await asyncio.to_thread(engine.prepare_rows, summary, strikes)
        day = {
            "prep": prep,
            "trade_date": history.get("trade_date"),
            "loaded": sorted({str(r.get("expiry", "")).upper() for r in summary if r.get("expiry")},
                             key=lambda e: engine.parse_expiry(e) or date.max),
        }
        if prep["labels"]:  # never pin an empty day
            now = _mono.monotonic()
            for k in [k for k, (exp, _) in _day.items() if exp <= now]:
                _day.pop(k, None)
            while len(_day) >= _DAY_MAX:
                _day.pop(next(iter(_day)))
            _day[key] = (now + _DAY_TTL_S, day)
    if not lock.locked():
        _day_locks.pop(key, None)
    return day


async def _rewarm(app, orch, indices: set[str]) -> None:
    now = _mono.monotonic()
    for k in [k for k, seen in _recent_days.items() if now - seen > _RECENT_S]:
        _recent_days.pop(k, None)
    for (index, exps), _ in sorted(_recent_days.items(), key=lambda kv: kv[1], reverse=True)[:6]:
        if index not in indices:
            continue
        try:
            await _load_day(app, orch, index, list(exps), refresh=True)
        except Exception:
            logger.exception("oi dashboard: rewarm failed for %s", index)
    # Payloads computed from the previous bucket's day are stale now.
    _cache.clear()


def schedule_rewarm(app, orch, indices) -> None:
    """Reload recently viewed days after the collector stores a bucket (non-blocking)."""
    wanted = {str(i) for i in indices}
    if not any(i in wanted for i, _ in _recent_days):
        return
    task = asyncio.create_task(_rewarm(app, orch, wanted))
    _bg.add(task)
    task.add_done_callback(_bg.discard)
