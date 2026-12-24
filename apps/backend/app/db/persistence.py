"""Persistence coordinator -- maps a finished scheduler job to DB writes.

The scheduler calls `persist_for(event, orchestrator)` after each run_* job.
This reads the orchestrator's fresh in-memory state and writes the relevant
slice. Keeping this mapping in one place means the orchestrator/engine stay
persistence-agnostic.
"""
from __future__ import annotations

import logging

from app.core.config import get_settings
from app.db import repository as repo

logger = logging.getLogger(__name__)


async def persist_for(event: str, orch) -> None:
    """Write the DB slice relevant to the scheduler `event` that just ran."""
    if not get_settings().persistence_enabled:
        return
    try:
        if event == "sector_scope":
            await repo.save_sector_scope(
                orch.state.market_direction.value, orch.state.sector_strength
            )
        elif event in ("sp_5m", "sp_10m", "sp_15m", "sp_30m"):
            await _persist_sp(orch, phase="INITIAL")
        elif event == "sp_1h_final":
            await _persist_sp(orch, phase="FINAL")
        elif event == "breakout_filter":
            await save_breakout_zones(orch)
            # Runs every 15s now. save_breakouts skips rows it already wrote, so
            # an unchanged scan touches the DB zero times -- and must not write
            # an app-log row either, or the quiet scans alone would add ~1200
            # rows a session.
            if await repo.save_breakouts(orch.state.breakout_filter) == 0:
                return
        elif event == "cz":
            # Runs every 15s. run_cz sets cz_changed when the rows actually moved,
            # and save_cz_events writes only those; a quiet scan touches the DB zero
            # times and writes no app-log row either, like the breakout filter above.
            await save_cz_marks(orch)
            if not (getattr(orch, "cz_changed", True) or orch.cz_corrections):
                return
            if await _save_cz(orch) == 0:
                return
        await repo.log_event("INFO", event, f"updated_at={orch.state.updated_at}")
    except Exception:
        # Persistence must never take down the live engine.
        logger.exception("persist_for(%s) failed", event)


BREAKOUT_ZONES_KEY = "bozones:"      # + ISO date; one small JSON row in system_settings per day


async def save_breakout_zones(orch) -> None:
    """Keep the day's exact 09:15-10:15 zones, so a restart judges the same stocks
    against the same levels at once instead of waiting for their next tick."""
    found = orch.dump_breakout_zones()
    if found is None:
        return
    day, raw = found
    try:
        await repo.set_system_setting(f"{BREAKOUT_ZONES_KEY}{day.isoformat()}", raw)
        await repo.prune_system_settings(BREAKOUT_ZONES_KEY, days=8)
    except Exception:
        orch._zones_unsaved = True       # the next scan tries again
        logger.exception("saving breakout zones failed")


CZ_MARKS_KEY = "czmarks:"            # + ISO date: the exchange's day high / low at each 1H close


async def save_cz_marks(orch) -> None:
    """Keep the day's exact hour marks: without them a restart judged the zones of the
    hours before it on tick-built candles again (24 Dec 2026: 80 stocks, then 59)."""
    found = orch.dump_cz_marks()
    if found is None:
        return
    day, raw = found
    try:
        await repo.set_system_setting(f"{CZ_MARKS_KEY}{day.isoformat()}", raw)
        await repo.prune_system_settings(CZ_MARKS_KEY, days=8)
    except Exception:
        orch._cz_marks_unsaved = True    # the next scan tries again
        logger.exception("saving CZ hour marks failed")


async def load_cz_marks(orch, day) -> int:
    raw = await repo.get_system_setting(f"{CZ_MARKS_KEY}{day.isoformat()}")
    return orch.load_cz_marks(day, raw) if raw else 0


async def _save_cz(orch) -> int:
    corrections, orch.cz_corrections = orch.cz_corrections, {}
    try:
        return await repo.save_cz_events(orch.state.cz_events, corrections)
    except Exception:
        orch.cz_corrections = {**corrections, **orch.cz_corrections}
        raise


async def restore_cz(orch) -> None:
    """After a restart: join the stored zones with what the engine just recomputed.

    The engine's verdict stands wherever its candles reach. From the DB come only a
    break recorded for a zone the engine still sees as active (its candles may end
    before the break), zones formed after its last candle, and -- when today has no
    zones yet -- the last session's. A stored zone of today that the engine should see
    but does not was wrong, and is retired instead of being shown until the next scan.
    """
    from datetime import datetime, timedelta

    from app.core.timeframes import IST
    from app.engine.cz_engine import same_cz_zone

    stored = await repo.load_cz_events()
    if not stored:
        return
    today = datetime.now(IST).date()
    zones = dict(orch.state.cz_events)
    kept = stale = 0
    for sym, events in stored.items():
        if events[0].formation_time.astimezone(IST).date() != today:
            zones.setdefault(sym, events)       # the last session
            continue
        book = orch.books.get(sym)
        seen_to = book.latest_minute_end() if book is not None and book.trading_date == today else None
        by_num = {e.cz_number: e for e in zones.get(sym, [])}
        for old in events:
            now_is = by_num.get(old.cz_number)
            if now_is is None:
                if seen_to is not None and seen_to >= old.formation_time.astimezone(IST).time():
                    orch.cz_corrections[(sym, old.cz_number)] = None
                    stale += 1
                else:
                    by_num[old.cz_number] = old
                    kept += 1
            elif (
                old.breakout_time is not None
                and now_is.breakout_time is None
                and same_cz_zone(old, now_is)
                and not book.is_exact(old.breakout_time - timedelta(minutes=1))
            ):
                now_is.status, now_is.signal = old.status, old.signal
                now_is.breakout_time = old.breakout_time
                kept += 1
        if by_num:
            zones[sym] = [by_num[n] for n in sorted(by_num)]
    orch.state.cz_events = zones
    logger.info("CZ after restart: %d stocks with zones, %d row(s) kept from the DB, %d stale row(s) retired",
                len(zones), kept, stale)


async def load_breakout_zones(orch, day) -> int:
    raw = await repo.get_system_setting(f"{BREAKOUT_ZONES_KEY}{day.isoformat()}")
    return orch.load_breakout_zones(day, raw) if raw else 0


async def _persist_sp(orch, phase: str) -> None:
    view = orch.state.sp_view
    if not view:
        return
    for sector, ranked in view.get("sectors", {}).items():
        await repo.save_sp_ranking(phase, sector, ranked)
    await repo.save_sp_ranking(phase, "OVERALL", view.get("overall_top30", []))


async def repersist_sp(orch) -> None:
    """Re-write SP rankings from current in-memory state.

    Called after any out-of-band run_sp() (rehydration, auto-backfill, admin
    recalc) so the DB never drifts from the live engine.
    """
    if not get_settings().persistence_enabled:
        return
    try:
        finalized = orch.state.sp_finalized
        phase = "FINAL" if finalized else "INITIAL"
        await _persist_sp(orch, phase)
        logger.info("repersist_sp: wrote phase=%s", phase)
    except Exception:
        logger.exception("repersist_sp failed")


async def persist_instruments(orch) -> None:
    if not get_settings().persistence_enabled:
        return
    try:
        await repo.save_instruments(orch.instruments)
    except Exception:
        logger.exception("persist_instruments failed")
