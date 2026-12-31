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
* One backfill at a time. A stock is looked at again after 30 minutes (a later
  outage), after 10 when its last try failed: until 31 Dec 2026 one failed try
  left the cut in the chart for the whole day.

Two kinds: every minute of a stock that is open on the page (step 1), and the
5-minute grid of the sector charts (step 5) for any stock without a reading for
a quarter of an hour. The second runs for the stocks of an opened sector, and
for all of them once the session is over (`schedule_day`).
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
    rebuild_minutes,
    stale_grid_minutes,
)

logger = logging.getLogger(__name__)

GRID = 5                    # minutes: the step of the sector charts
_HOLE = {1: 3, GRID: 15}    # step -> minutes without a reading that are worth ~60-200 calls
_RETRY, _REST = 600.0, 1800.0

_next: dict[tuple[str, date, int], float] = {}  # not again before (monotonic)
_lock = asyncio.Lock()


def _minute(dt: datetime) -> int:
    t = dt.astimezone(IST)
    return t.hour * 60 + t.minute


def _bucket(day: date, minute: int) -> datetime:
    naive = datetime(day.year, day.month, day.day, minute // 60, minute % 60)
    return IST.localize(naive) if hasattr(IST, "localize") else naive.replace(tzinfo=IST)


def _resting(key: tuple[str, date, int]) -> bool:
    return time.monotonic() < _next.get(key, float("-inf"))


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
    async with _lock:
        if _resting(key):
            return 0
        _next[key] = time.monotonic() + _RETRY  # stays so when anything below fails
        rows = await repo.load_stock_option_oi_day(sym, day)
        if not rows:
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
        hist = await source.fetch_stock_option_oi_history(sym, day, last_m)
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
        live = {_minute(r["bucket"]): (r["call_oi"], r["put_oi"]) for r in rows}
        rebuilt = rebuild_minutes(hist["contracts"], hist["history"], prev, sorted(set(todo) | set(live)))
        ok, n_cmp, dev = overlap_check(rebuilt, live, settings.stock_oi_backfill_tolerance_pct)
        if not ok:
            logger.warning(
                "stock-OI backfill %s: rebuilt totals do not match live snapshots "
                "(%d minutes compared, median deviation %.2f%%); nothing written", sym, n_cmp, dev,
            )
            return 0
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
                "spot": hist.get("spot", {}).get(m, 0.0),
                "fut": hist.get("fut", {}).get(m, 0.0),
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
_queue: list[tuple[str, int]] = []  # (symbol, step); the first one is being worked on
_runner: asyncio.Task | None = None


def register_source(source) -> None:
    """Called once at startup with the live data source."""
    global _source
    _source = source


def pending() -> int:
    return len(_queue)


def schedule(symbol: str, step: int = 1) -> bool:
    """Queue a backfill of today's missing minutes for `symbol` (non-blocking).

    Called when the Stock OI page asks for today's series and after each
    focus save. Cheap when done a moment ago. A stock that is open on the page
    goes before those of a sector. Returns True if queued.
    """
    global _runner
    sym = (symbol or "").upper()
    day = datetime.now(IST).date()
    if not sym or _source is None or not get_settings().stock_oi_backfill_enabled:
        return False
    if _resting((sym, day, step)) or (sym, step) in _queue:
        return False
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False
    _queue.insert(next((i for i, (_, s) in enumerate(_queue) if i and s > step), len(_queue)), (sym, step))
    if _runner is None or _runner.done():
        _runner = loop.create_task(_run())
    return True


async def schedule_day(day: date) -> int:
    """After the session: queue every stock with a quarter of an hour or more missing."""
    from app.db import repository as repo

    minutes = await repo.stock_option_oi_minutes(day)
    late = [s for s, have in sorted(minutes.items()) if has_hole(have, CLOSE_MINUTE, _HOLE[GRID])]
    return sum(schedule(s, GRID) for s in late)


async def _run() -> None:
    from app.data.angel_pool import angel_budget_share, angel_priority, is_rate_limited

    share = get_settings().stock_oi_budget_share
    while _queue:
        sym, step = _queue[0]
        try:
            # lowest priority, inside the stock-OI share of the Angel budget
            with angel_budget_share("stock_oi", share), angel_priority(5):
                await backfill_symbol(_source, sym, step=step)
        except Exception as e:
            if is_rate_limited(e):
                logger.warning("stock-OI backfill %s rate-limited; tried again later", sym)
            else:
                logger.exception("stock-OI backfill %s failed: %r", sym, e)
        finally:
            _queue.pop(0)


def reset() -> None:
    """Test helper."""
    global _runner
    _next.clear()
    _queue.clear()
    _runner = None
