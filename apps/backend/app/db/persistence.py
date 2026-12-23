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
            # Runs every 15s now. save_cz_events upserts every zone as its own
            # round-trip (~116 of them), so re-saving an unchanged scan four
            # times a minute is what pushed the instance past its health-check
            # budget. run_cz sets cz_changed when the rows actually moved; a
            # quiet scan touches the DB zero times and writes no app-log row
            # either, exactly as the breakout filter above does.
            if not getattr(orch, "cz_changed", True):
                return
            await repo.save_cz_events(orch.state.cz_events)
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
