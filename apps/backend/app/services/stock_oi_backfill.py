"""Fill the minutes a focused stock is missing today from Angel's OI history.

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
* At most once per (symbol, day) per process, one backfill at a time.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime

from app.core.config import get_settings
from app.core.timeframes import IST
from app.engine.stock_oi_calc import resolve_baseline
from app.services.stock_oi_ingest import CLOSE_MINUTE, missing_minutes, overlap_check, rebuild_minutes

logger = logging.getLogger(__name__)

_done: set[tuple[str, date]] = set()
_lock = asyncio.Lock()


def _minute(dt: datetime) -> int:
    t = dt.astimezone(IST)
    return t.hour * 60 + t.minute


def _bucket(day: date, minute: int) -> datetime:
    naive = datetime(day.year, day.month, day.day, minute // 60, minute % 60)
    return IST.localize(naive) if hasattr(IST, "localize") else naive.replace(tzinfo=IST)


async def backfill_symbol(source, symbol: str, day: date | None = None, now: datetime | None = None) -> int:
    """Rebuild and insert today's missing minutes for `symbol`. Returns rows inserted."""
    from app.db import repository as repo

    settings = get_settings()
    sym = symbol.upper()
    day = day or datetime.now(IST).date()
    key = (sym, day)
    if not settings.stock_oi_backfill_enabled or key in _done:
        return 0
    if not hasattr(source, "fetch_stock_option_oi_history"):
        return 0
    async with _lock:
        if key in _done:
            return 0
        _done.add(key)  # once per day per process, success or not (a retry would re-spend ~200 calls)
        rows = await repo.load_stock_option_oi_day(sym, day)
        if not rows:
            return 0
        have = {_minute(r["bucket"]) for r in rows}
        # During the session the live collector owns the minutes after its last
        # snapshot; once the session is over the whole day up to 15:30 is filled.
        now = (now or datetime.now(IST)).astimezone(IST)
        over = now.date() > day or _minute(now) > CLOSE_MINUTE + 1
        last_m = CLOSE_MINUTE if over else max(have)
        todo = missing_minutes(have, last_m)
        if not todo:
            return 0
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
        spot_prev = next((r["spot_prev"] for r in reversed(rows) if r.get("spot_prev")), 0.0)
        fut_prev = next((r["fut_prev"] for r in reversed(rows) if r.get("fut_prev")), 0.0)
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
        logger.info(
            "stock-OI backfill %s: %d missing minutes, %d rows inserted "
            "(checked against %d live minutes, median deviation %.2f%%)",
            sym, len(todo), n, n_cmp, dev,
        )
        return n


_source = None
_queue: list[str] = []
_runner: asyncio.Task | None = None


def register_source(source) -> None:
    """Called once at startup with the live data source."""
    global _source
    _source = source


def schedule(symbol: str) -> bool:
    """Queue a backfill of today's missing minutes for `symbol` (non-blocking).

    Called when the Stock OI page asks for today's series and after each
    focus save. Cheap when already done today. Returns True if queued.
    """
    global _runner
    sym = (symbol or "").upper()
    day = datetime.now(IST).date()
    if not sym or _source is None or not get_settings().stock_oi_backfill_enabled:
        return False
    if (sym, day) in _done or sym in _queue:
        return False
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False
    _queue.append(sym)
    if _runner is None or _runner.done():
        _runner = loop.create_task(_run())
    return True


async def _run() -> None:
    from app.data.angel_pool import angel_budget_share, angel_priority, is_rate_limited

    share = get_settings().stock_oi_budget_share
    while _queue:
        sym = _queue[0]
        try:
            # lowest priority, inside the stock-OI share of the Angel budget
            with angel_budget_share("stock_oi", share), angel_priority(5):
                await backfill_symbol(_source, sym)
        except Exception as e:
            if is_rate_limited(e):
                logger.warning("stock-OI backfill %s rate-limited; skipped today", sym)
            else:
                logger.exception("stock-OI backfill %s failed: %r", sym, e)
        finally:
            _queue.pop(0)


def reset() -> None:
    """Test helper."""
    global _runner
    _done.clear()
    _queue.clear()
    _runner = None
