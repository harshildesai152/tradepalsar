"""Fill the minutes a stock is missing today from Angel's OI history.

Why (Dec 10 2026): stocks outside STOCK_OI_SECTORS are collected only while
they are in the focus tier, i.e. while someone has them open on the Stock OI
page. Everything before the first view (09:15 -> first open) and every minute
the focus lapsed was simply never collected, so the Stock OI charts showed
cuts. Angel's getOIData returns each contract's OI per minute, so those
snapshots can be rebuilt from exchange data.

Safety rules
------------
* Today only: the chain is the CURRENT nearest expiry, and must be the same
  expiry as the stored live rows.
* All or nothing: any contract that fails (other than "no rows") aborts.
* The rebuilt totals must match the stored live snapshots of the same minutes
  (median deviation <= STOCK_OI_BACKFILL_TOLERANCE_PCT, both sides) or nothing
  is written. This catches a unit mismatch or an incomplete history.
* Insert-only: a live snapshot is never replaced (ON CONFLICT DO NOTHING).
* A stock is looked at again after 30 minutes (a later outage), after 10 when its
  last try failed: until 31 Dec 2026 one failed try left the cut in the chart for
  the whole day.

Two lanes that do not wait for each other:
* VIEWED (step 1): every minute of a stock that is open on the page, at once and
  outside the background share of the Angel budget.
* THE REST (step 5, the grid of the sector charts): every stock without a reading
  for a quarter of an hour. `schedule_day` finds them by itself, all day long, so
  nobody has to open a stock first; an opened sector goes to the front.
Until 31 Dec 2026 (noon) there was one lane, one contract at a time, and each stock
waited minutes for candle calls Angel was refusing: 9 stocks in 38 minutes. The
prices now come from our own tables (`load_minute_prices`).
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import date, datetime

from app.core.config import get_settings
from app.core.timeframes import IST
from app.engine.stock_oi_calc import previous_close, resolve_baseline
from app.services.stock_oi_ingest import (
    CLOSE_MINUTE,
    has_hole,
    missing_minutes,
    overlap_check,
    parse_strikes,
    rebuild_minutes,
    stale_grid_minutes,
    strike_key,
)

logger = logging.getLogger(__name__)

GRID = 5                    # minutes: the step of the sector charts
_HOLE = {1: 3, GRID: 15}    # step -> minutes without a reading that are worth ~60-200 calls
_COUNTED = 5                # minutes after which a trade is in the live OI for certain
_RAW_TOLERANCE = 20.0       # % the history may differ from the live OI before `_COUNTED` is applied
_NO_PRICE = 20              # minutes without a stored futures price that are worth asking Angel
# Contracts asked at the same time. A stock on the page is done in ~15 s with 8; for the rest 2
# give nearly the same speed, and with 8 the live pass over all stocks took twice as long.
_AT_ONCE = {1: 8, GRID: 2}
_RETRY, _REST = 600.0, 1800.0

_next: dict[tuple[str, date, int], float] = {}  # not again before (monotonic)


def _minute(dt: datetime) -> int:
    t = dt.astimezone(IST)
    return t.hour * 60 + t.minute


def _bucket(day: date, minute: int) -> datetime:
    naive = datetime(day.year, day.month, day.day, minute // 60, minute % 60)
    return IST.localize(naive) if hasattr(IST, "localize") else naive.replace(tzinfo=IST)


def _resting(key: tuple[str, date, int]) -> bool:
    return time.monotonic() < _next.get(key, float("-inf"))


def _differences(hist: dict, rebuilt: dict | None, live: dict, prev: dict) -> str:
    """For the log: the contracts whose rebuilt OI is furthest from the newest live reading."""
    out = []
    for c in hist["contracts"]:
        k, side = strike_key(c["strike"]), 0 if c["type"] == "CE" else 1
        was, got, now = ((d.get(k) or [0, 0])[side] or 0 for d in (prev, (rebuilt or {}).get("strikes", {}), live))
        out.append((abs(got - now), f"{k} {c['type']} close {was:.0f} rebuilt {got:.0f} live {now:.0f} "
                                    f"({len(hist['history'].get(c['token']) or [])} rows)"))
    return "; ".join(text for _, text in sorted(out, reverse=True)[:5])


async def _prices(source, sym: str, day: date, last_m: int, ask: bool) -> dict[str, dict[int, float]]:
    """{"spot": {minute: price}, "fut": {...}} of the day from what we stored ourselves (the
    futures price every 5 minutes); a missing one stays missing. `ask`: get the futures
    prices of an outage from Angel. The OI is written whatever comes of it."""
    from app.db import repository as repo

    out: dict[str, dict[int, float]] = {"spot": {}, "fut": {}}
    try:
        out = await repo.load_minute_prices(sym, day)
        if ask and has_hole(set(out["fut"]), last_m, _NO_PRICE) and hasattr(source, "fetch_futures_minutes"):
            out["fut"] = {**await source.fetch_futures_minutes(sym, day, last_m), **out["fut"]}
    except Exception as exc:
        logger.warning("stock-OI backfill %s: prices incomplete: %r", sym, exc)
    return out


async def backfill_symbol(source, symbol: str, day: date | None = None, now: datetime | None = None,
                          step: int = 1) -> int:
    """Rebuild and insert today's missing minutes for `symbol`. Returns rows inserted."""
    from app.db import repository as repo

    settings = get_settings()
    sym = symbol.upper()
    day = day or datetime.now(IST).date()
    key = (sym, day, step)
    if not settings.stock_oi_backfill_enabled or _resting(key):
        return 0
    if not hasattr(source, "fetch_stock_option_oi_history"):
        return 0
    _next[key] = time.monotonic() + _RETRY  # stays so when anything below fails
    rows = await repo.load_stock_option_oi_day(sym, day)
    if not rows:        # nothing to check the history against yet: the next pass brings it
        _next[key] = time.monotonic() + 60
        return 0
    have = {_minute(r["bucket"]) for r in rows}
    # During the session the live collector owns the minutes after its last
    # snapshot; once the session is over the whole day up to the close is filled.
    now = (now or datetime.now(IST)).astimezone(IST)
    over = now.date() > day or _minute(now) > CLOSE_MINUTE + 1
    last_m = CLOSE_MINUTE if over else max(have)
    if not has_hole(have, last_m, _HOLE[step]):
        _next[key] = time.monotonic() + _REST
        return 0
    todo = missing_minutes(have, last_m) if step == 1 else stale_grid_minutes(have, last_m, step)
    live_exp = rows[-1].get("expiry")
    hist = await source.fetch_stock_option_oi_history(sym, day, last_m, at_once=_AT_ONCE[step])
    if not hist or not hist.get("contracts"):
        logger.info("stock-OI backfill %s: chain unknown, skipped", sym)
        return 0
    if live_exp and hist.get("expiry") and hist["expiry"] != live_exp:
        logger.warning("stock-OI backfill %s: chain expiry %s != stored %s, skipped",
                       sym, hist["expiry"], live_exp)
        return 0
    baseline = await repo.load_stock_option_oi_baseline(sym, before=day)
    prev, source_name = resolve_baseline(baseline, rows)
    if source_name != "prev_close":
        # Without the previous close the OI before a contract's first trade
        # today is unknown: do not guess it.
        logger.info("stock-OI backfill %s: no previous-close baseline, skipped", sym)
        return 0
    # Only trades change the OI. A contract without one had the OI of the newest reading all
    # day; any other has had it since the minute after its last trade (the history gives the
    # OI of a minute before the exchange has counted that minute's trades).
    newest, now_oi = max(have), parse_strikes(rows[-1].get("strikes"))
    start, history = {k: list(v) for k, v in prev.items()}, dict(hist["history"])
    for c in hist["contracts"]:
        k, side = strike_key(c["strike"]), 0 if c["type"] == "CE" else 1
        if k not in now_oi:
            continue
        past = [p for p in hist["history"].get(c["token"]) or [] if p[0] <= newest]
        if c["token"] in hist.get("idle", ()):
            start.setdefault(k, [0.0, 0.0])[side] = now_oi[k][side]
        elif past and k not in prev:    # a strike our close does not know (complete_close_strikes)
            start.setdefault(k, [0.0, 0.0])[side] = past[0][1]
        if past and past[-1][0] <= newest - _COUNTED:
            history[c["token"]] = [*past, (past[-1][0] + 1, float(now_oi[k][side] or 0))]
    live = {_minute(r["bucket"]): (r["call_oi"], r["put_oi"]) for r in rows}
    rebuilt = rebuild_minutes(hist["contracts"], history, start, sorted(set(todo) | set(live)))
    ok, n_cmp, dev = overlap_check(rebuilt, live, settings.stock_oi_backfill_tolerance_pct)
    if ok:      # and the history as it came is of the same size: not lots for shares
        raw = rebuild_minutes(hist["contracts"], hist["history"], start, sorted(live))
        ok, n_cmp, dev_raw = overlap_check(raw, live, _RAW_TOLERANCE)
        dev = dev if ok else dev_raw
    if not ok:
        logger.warning(
            "stock-OI backfill %s: rebuilt totals do not match live snapshots "
            "(%d minutes compared, median deviation %.2f%%); nothing written; %s", sym, n_cmp, dev,
            _differences(hist, rebuilt.get(max(live)), now_oi, prev),
        )
        return 0
    prices = await _prices(source, sym, day, last_m, ask=step == 1 or over)
    spot_prev = previous_close(rows, "spot_prev") or 0.0
    fut_prev = previous_close(rows, "fut_prev") or 0.0
    out = {}
    for m in todo:
        rec = rebuilt.get(m)
        if not rec:
            continue
        out[_bucket(day, m)] = {
            **rec,
            "expiry": live_exp or hist.get("expiry"),
            "spot": prices["spot"].get(m, 0.0),
            "fut": prices["fut"].get(m, 0.0),
            "spot_prev": spot_prev,
            "fut_prev": fut_prev,
        }
    n = await repo.insert_missing_stock_option_oi(sym, out)
    _next[key] = time.monotonic() + _REST
    logger.info(
        "stock-OI backfill %s: %d missing minutes, %d rows inserted "
        "(checked against %d live minutes, median deviation %.2f%%)",
        sym, len(todo), n, n_cmp, dev,
    )
    return n


_source = None
_lanes: dict[int, list[str]] = {1: [], GRID: []}    # step -> stocks waiting, in order
_runners: dict[int, asyncio.Task] = {}              # step -> the task working on that lane


def register_source(source) -> None:
    """Called once at startup with the live data source."""
    global _source
    _source = source


def schedule(symbol: str, step: int = 1, first: bool = False) -> bool:
    """Queue a backfill of today's missing minutes for `symbol` (non-blocking).

    step 1: a stock open on the page (called on every request of its series and after
    each focus save); GRID: any other. Cheap when done a moment ago. `first`: before the
    others of its lane. Returns True if queued.
    """
    sym = (symbol or "").upper()
    lane = _lanes[step]
    if not sym or _source is None or not get_settings().stock_oi_backfill_enabled:
        return False
    if _resting((sym, datetime.now(IST).date(), step)):     # done, failed or being worked on
        return False
    if sym in lane:
        if first:
            lane.insert(0, lane.pop(lane.index(sym)))
        return False
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False
    lane.insert(0 if first else len(lane), sym)
    if step not in _runners or _runners[step].done():
        _runners[step] = loop.create_task(_run(step))
    return True


async def schedule_day(now: datetime) -> int:
    """Queue every stock without a reading for a quarter of an hour or more: during the
    session up to its newest reading, afterwards up to the close. Returns how many."""
    from app.db import repository as repo

    now = now.astimezone(IST)
    over = _minute(now) > CLOSE_MINUTE
    minutes = await repo.stock_option_oi_minutes(now.date())
    late = [s for s, have in sorted(minutes.items())
            if has_hole(have, CLOSE_MINUTE if over else max(have), _HOLE[GRID])]
    return sum(schedule(s, GRID) for s in late)


async def _run(step: int) -> None:
    from contextlib import nullcontext

    from app.data.angel_pool import angel_budget_share, angel_priority, is_rate_limited

    lane = _lanes[step]
    while lane:
        sym = lane.pop(0)
        share = nullcontext() if step == 1 else angel_budget_share("stock_oi", get_settings().stock_oi_budget_share)
        try:
            with share, angel_priority(2 if step == 1 else 5):
                await backfill_symbol(_source, sym, step=step)
        except Exception as e:
            if is_rate_limited(e):
                logger.warning("stock-OI backfill %s rate-limited; tried again later", sym)
            else:
                logger.exception("stock-OI backfill %s failed: %r", sym, e)


def reset() -> None:
    """Test helper."""
    _next.clear()
    _runners.clear()
    for lane in _lanes.values():
        lane.clear()
