"""Assemble the OI Analytics page payload for one index.

    expiry choices (instrument master + stored buckets)
      -> the day's stored chains, kept in memory (`app.engine.oi_day.ExpiryDay`)
      -> the live chain, while the market is open
      -> app.engine.oi_dashboard.build_from_prepared (all the maths)

Never fetches the option chain from Angel: it reads what the collector stored in
Postgres and the chain the live feed already holds in RAM.

Speed (Dec 2026)
----------------
Each day is read ONCE per (index, expiry); after that only buckets that are new
(or may have been rewritten) are read: 1-2 short rows instead of the ~25k-row
day that used to be reloaded on every 3-min bucket. That reload took 30 s+ in
market hours and blocked the event loop past Render's 5 s health check. A page
poll that brings nothing new is answered from memory.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time as _mono
from collections import OrderedDict
from datetime import date, datetime, time

from app.core.timeframes import IST, OI_BUCKET_MINUTES, floor_to_bucket, is_market_open
from app.engine import oi_dashboard as engine
from app.engine.oi_day import PARTIAL_SHARE, ExpiryDay, Reading, missing_share, pick_session

logger = logging.getLogger(__name__)

_DAYS_MAX = 12          # (index, expiry) days kept in memory, ~0.5 MB each
_CHECK_OPEN_S = 45      # look for newer buckets at least this often while they are being written
_CHECK_CLOSED_S = 300
_META_TTL_S = 60
_META_ROLLOVER_TTL_S = 5   # market open but today's first bucket not stored yet
_PAYLOADS_MAX = 32
_LIVE_TTL_S = 3         # viewers polling together share one read of the live chain
_LIVE_MAX_AGE_S = 120


class _Slot:
    """One loaded (index, expiry, day)."""

    __slots__ = ("day", "loaded", "dirty", "checked", "lock")

    def __init__(self, expiry: str) -> None:
        self.day = ExpiryDay(expiry)
        self.loaded = False
        self.dirty = False          # the collector stored something new for this index
        self.checked = 0.0          # monotonic time of the last read
        self.lock = asyncio.Lock()


_slots: "OrderedDict[tuple[str, str, date], _Slot]" = OrderedDict()
_payloads: "OrderedDict[tuple, bytes]" = OrderedDict()
_meta: dict[str, tuple[float, tuple]] = {}
_live: dict[str, tuple[float, tuple[str, Reading] | None]] = {}


# --------------------------------------------------------------- expiries ----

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


async def _expiry_meta(app, index: str, now: datetime) -> tuple[date | None, set[str], bool, list[str]]:
    """(day to show, expiries stored for it, nothing trades today, all contract
    expiries), cached a minute per index."""
    from app.db.repository import load_index_oi_sessions

    hit = _meta.get(index)
    if hit and hit[0] > _mono.monotonic():
        return hit[1]
    try:
        day, stored, idle = pick_session(await load_index_oi_sessions(index), now.date())
    except Exception:
        logger.exception("oi dashboard: stored days lookup failed for %s", index)
        if hit:
            return hit[1]  # last known answer beats an empty page
        raise
    val = (day, stored, idle, await _all_expiries(app, index, stored))
    if stored:  # don't pin an empty answer
        waiting = is_market_open(now) and day != now.date() and not idle
        _meta[index] = (_mono.monotonic() + (_META_ROLLOVER_TTL_S if waiting else _META_TTL_S), val)
    return val


# -------------------------------------------------------------- live chain ----

def _to_reading(chain: dict, spot: float) -> Reading | None:
    """The live chain (`strikes` as list of dicts) as a `Reading`, or None if unusable."""
    rows = sorted((s for s in chain.get("strikes") or [] if s.get("strike")), key=lambda s: s["strike"])
    as_of = chain.get("as_of")
    if not rows or not as_of:
        return None
    ts = as_of if isinstance(as_of, datetime) else datetime.fromisoformat(str(as_of))
    ts = ts.astimezone(IST)
    if (datetime.now(IST) - ts).total_seconds() > _LIVE_MAX_AGE_S:
        return None
    return Reading(
        floor_to_bucket(ts, OI_BUCKET_MINUTES).strftime("%H:%M"), ts, spot, 0.0,
        [float(s["strike"]) for s in rows],
        [float(s.get("call_oi") or 0) for s in rows], [float(s.get("put_oi") or 0) for s in rows],
    )


def _live_reading(app, orch, index: str, now: datetime) -> tuple[str, Reading] | None:
    """(expiry, chain as it is right now) from the live feed's RAM; None when closed / not streaming."""
    if not is_market_open(now):
        return None
    hit = _live.get(index)
    if hit and hit[0] > _mono.monotonic():
        return hit[1]
    out = None
    try:
        source = getattr(app.state, "data_source", None)
        chain = source.get_live_option_chain(index) if hasattr(source, "get_live_option_chain") else None
        if not chain:
            # Not streamed, or still filling after a (re)start: the last chain the
            # collector fetched, if recent enough.
            chain = orch.state.oi_analytics.get(index) if orch is not None else None
        if chain and chain.get("expiry"):
            spot = float((orch.indices.get(index) or {}).get("ltp") or chain.get("spot") or 0.0) if orch is not None else 0.0
            reading = _to_reading(chain, spot)
            if reading is not None:
                out = (str(chain["expiry"]).upper(), reading)
    except Exception:
        logger.exception("oi dashboard: live chain read failed for %s", index)
    _live[index] = (_mono.monotonic() + _LIVE_TTL_S, out)
    return out


# ------------------------------------------------------------- stored day ----

async def _refresh(slot: _Slot, index: str, trade_date: date) -> None:
    """Load the day, or just the buckets that are new since the last read."""
    from app.db.repository import load_index_oi_readings, load_index_prev_close_oi

    day = slot.day
    slot.dirty = False  # before the read: a bucket stored meanwhile is picked up next time
    prev = await load_index_prev_close_oi(index, day.expiry, trade_date)
    # The last two readings are read again: a bucket can be rewritten (a fuller
    # chain, or the final post-close one).
    since = day.readings[day.labels[-2]].ts if slot.loaded and len(day.labels) >= 2 else None
    rows = await load_index_oi_readings(
        index, trade_date, day.expiry, since=since, with_changes=prev is None and day.base is None)
    if prev is not None:
        day.set_base(prev["strikes"])
    day.add([
        Reading(r["bucket"].strftime("%H:%M"), r["bucket"], r["spot"], r["atm_strike"],
                r["strikes"], r["call_oi"], r["put_oi"], r.get("call_oi_change"), r.get("put_oi_change"))
        for r in rows
    ])
    slot.loaded = True
    slot.checked = _mono.monotonic()


async def _load_day(index: str, expiry: str, trade_date: date, now: datetime) -> ExpiryDay:
    key = (index, expiry, trade_date)
    slot = _slots.get(key)
    if slot is None:
        slot = _slots[key] = _Slot(expiry)
        while len(_slots) > _DAYS_MAX:
            _slots.popitem(last=False)
    _slots.move_to_end(key)

    # Buckets are written until the final post-close chain (stored by ~16:30).
    writing = trade_date == now.date() and time(9, 14) <= now.time() <= time(16, 45)

    def due() -> bool:
        age = _mono.monotonic() - slot.checked
        return not slot.loaded or slot.dirty or age > (_CHECK_OPEN_S if writing else _CHECK_CLOSED_S)

    if not due() or (slot.loaded and slot.lock.locked()):
        return slot.day  # current, or another request is already fetching the newest bucket
    async with slot.lock:
        if due():
            try:
                await _refresh(slot, index, trade_date)
            except Exception:
                if not slot.loaded:
                    raise
                slot.checked = _mono.monotonic()
                logger.exception("oi dashboard: refresh failed for %s %s; keeping the loaded day", index, expiry)
    return slot.day


# ---------------------------------------------------------------- payload ----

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
    return json.loads(await load_dashboard_json(
        app, orch, index, expiries=expiries, to_time=to_time, strike_count=strike_count, from_time=from_time))


async def load_dashboard_json(
    app,
    orch,
    index: str,
    *,
    expiries: list[str] | None,
    to_time: time | None,
    strike_count: int | None,
    from_time: time | None = None,
) -> bytes:
    """`load_dashboard`, serialized. Unchanged answers are served from memory."""
    now = datetime.now(IST)
    data_day, stored, idle, all_exps = await _expiry_meta(app, index, now)
    live = None if idle else _live_reading(app, orch, index, now)
    if live is not None:
        if data_day != now.date():  # first minutes of the session: nothing stored for today yet
            data_day, stored = now.date(), set()
        stored = stored | {live[0]}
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
    selected = [o["expiry"] for o in options if o["has_data"]] if all_selected else [e.upper() for e in expiries]

    days = [await _load_day(index, e, ref_day, now) for e in selected]
    live_by_expiry = {}
    if live is not None and live[0] in selected:
        # A half-filled chain (feed just reconnected) must not pass as "now".
        known = days[selected.index(live[0])].last_known_oi()
        if known is None or missing_share(live[1], known) <= PARTIAL_SHARE:
            live_by_expiry[live[0]] = live[1]

    # "open" | "waiting" (market hours, nothing for today yet) | "idle" (market
    # hours on a day without trading) | "closed"
    session = ("closed" if not is_market_open(now) else "idle" if idle
               else "open" if ref_day == now.date() else "waiting")
    key = (index, ref_day, tuple(selected), all_selected, to_time, from_time, strike_count, session,
           tuple(o["expiry"] + str(o["has_data"]) for o in options),
           tuple(d.version for d in days), tuple((e, r.ts) for e, r in live_by_expiry.items()))
    hit = _payloads.get(key)
    if hit is not None:
        _payloads.move_to_end(key)
        return hit

    payload = engine.build_from_prepared(
        index, days, to_time=to_time, from_time=from_time, strike_count=strike_count,
        open_baseline=True, candle_end=True, live=live_by_expiry,
    )
    used = payload.pop("expiries_used", [])
    has_rows = [d.expiry for d in days if d.labels or d.expiry in live_by_expiry]
    payload.update({
        "index": index,
        "trade_date": ref_day.isoformat(),
        "session": session,
        "expiry_options": options,
        "all_expiries": all_selected,
        "expiries": selected,
        "loaded_expiries": used,
        "missing_expiries": [e for e in (selected or [o["expiry"] for o in options]) if e not in used],
    })
    if not payload["has_data"]:
        # Why there is nothing: no data at all, or only later than the window asked for.
        firsts = [d.usable()[0].label for d in days if d.usable()]
        payload["first_time"] = min(firsts) if firsts else None
    if session == "open":
        _request_missing(app, index, [e for e in selected if e not in has_rows])

    body = json.dumps(payload, separators=(",", ":")).encode()
    _payloads[key] = body
    while len(_payloads) > _PAYLOADS_MAX:
        _payloads.popitem(last=False)
    return body


def _request_missing(app, index: str, missing: list[str]) -> None:
    """Queue a background fetch for a selected expiry nothing is stored for (never blocks)."""
    if not missing:
        return
    try:
        from app.engine.oi_backfill import enqueue_missing

        enqueue_missing(app, index, missing)
    except Exception:
        logger.exception("oi dashboard: backfill enqueue failed for %s", index)


def schedule_rewarm(app, orch, indices) -> None:
    """The collector stored a bucket: the next poll of these indices reads it."""
    wanted = {str(i).split(":", 1)[0] for i in indices}
    for (index, _expiry, _day), slot in _slots.items():
        if index in wanted:
            slot.dirty = True
    today = datetime.now(IST).date()
    for index in wanted:
        hit = _meta.get(index)
        if hit and hit[1][0] != today:
            _meta.pop(index, None)  # first bucket of a new day


def reset() -> None:
    """Forget everything loaded (tests)."""
    _slots.clear()
    _payloads.clear()
    _meta.clear()
    _live.clear()
