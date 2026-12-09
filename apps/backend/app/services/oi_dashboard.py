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

import logging
import time as _mono
from datetime import date, datetime, time

from app.core.timeframes import IST, MARKET_OPEN, OI_BUCKET_MINUTES, floor_to_bucket
from app.engine import oi_dashboard as engine

logger = logging.getLogger(__name__)

# (index, expiries, to, strike_count, bucket) -> (expires_at, payload). The page
# polls; within one 3-min bucket the answer cannot change.
_CACHE_TTL_S = 45
_CACHE_MAX = 64
_cache: dict[tuple, tuple[float, dict]] = {}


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
    data_day, stored = await _stored_expiries(index)
    ref_day = data_day or now.date()
    options = engine.expiry_options(await _all_expiries(app, index, stored), ref_day, stored)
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

    req = oi_history.HistoryRequest(
        index=index,
        trade_date=None,          # today, else the last session with data
        from_time=MARKET_OPEN,    # whole day: the window start is a bucket inside it
        to_time=to_time,
        include_strikes=True,
        expiries=list(selected),
        interval=OI_BUCKET_MINUTES,
    )
    history = await oi_history.load_history(app, orch, req)
    # Only the selected expiries count, whatever a cache layer handed back.
    want = set(selected)
    summary = [r for r in history.get("summary") or [] if str(r.get("expiry", "")).upper() in want]
    strikes = [r for r in history.get("strikes") or [] if str(r.get("expiry", "")).upper() in want]
    payload = engine.build_dashboard(
        index, summary, strikes, to_time=to_time, from_time=from_time, strike_count=strike_count
    )

    loaded = sorted({str(r.get("expiry", "")).upper() for r in summary if r.get("expiry")},
                    key=lambda e: engine.parse_expiry(e) or date.max)
    payload.update({
        "loaded_expiries": loaded,
        "missing_expiries": [e for e in selected if e not in loaded],
    })
    if history.get("trade_date"):
        meta["trade_date"] = str(history["trade_date"])

    if payload.get("has_data"):
        now_m = _mono.monotonic()
        for k in [k for k, (exp, _) in _cache.items() if exp <= now_m]:
            _cache.pop(k, None)
        while len(_cache) >= _CACHE_MAX:
            _cache.pop(next(iter(_cache)))
        _cache[key] = (now_m + _CACHE_TTL_S, payload)
    return {**payload, **meta}
