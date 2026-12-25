"""NIFTY / NON NIFTY / NON NIFTY LIQUID on the SCZ page.

NON NIFTY is every F&O stock outside the NIFTY 50. NON NIFTY LIQUID is a part of it: the
LIQUID_COUNT of those with the highest traded value a day, averaged over about 20 sessions.

Only the last few sessions of candles are stored, so the average itself is kept (one row of
system_settings) and every finished session is added to it once. It starts from the exchange's
daily figures for the 20 sessions to 23 Dec 2026 (data/turnover_seed.json).

The group is picked before the open and stays for the day. `Instrument.is_liquid` is neither
read nor changed for it: the DMPE score depends on that flag.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime
from pathlib import Path

from app.core.timeframes import IST

logger = logging.getLogger(__name__)

LIQUID_COUNT = 50
SESSIONS = 20
SETTING = "scz_turnover"
SEED_FILE = Path(__file__).resolve().parents[2] / "data" / "turnover_seed.json"


def add_session(avg: dict[str, float], session: dict[str, float]) -> dict[str, float]:
    """The averages after one more session. A stock seen for the first time starts at its own figure."""
    return {**avg, **{s: round(avg[s] + (v - avg[s]) / SESSIONS, 1) if s in avg else round(v, 1)
                      for s, v in session.items()}}


def most_traded(avg: dict[str, float], instruments, count: int) -> frozenset[str]:
    """The `count` stocks outside the NIFTY 50 with the highest average traded value."""
    outside = [i.symbol for i in instruments if not i.is_nifty and avg.get(i.symbol)]
    return frozenset(sorted(outside, key=avg.__getitem__, reverse=True)[:count])


def categories(orch) -> dict[str, str]:
    """symbol -> NIFTY | NON_NIFTY_LIQUID | NON_NIFTY (outside the NIFTY 50 and not among the liquid)."""
    liquid = orch.scz_liquid or {i.symbol for i in orch.instruments if i.is_liquid}
    return {
        i.symbol: "NIFTY" if i.is_nifty else "NON_NIFTY_LIQUID" if i.symbol in liquid else "NON_NIFTY"
        for i in orch.instruments
    }


async def refresh(orch) -> None:
    """Add the sessions finished since the last time and pick today's liquid stocks. Never raises."""
    state = json.loads(SEED_FILE.read_text(encoding="utf-8"))
    try:
        from app.db.repository import get_system_setting, set_system_setting, turnover_by_session

        saved = await get_system_setting(SETTING)
        if saved:
            state = json.loads(saved)
        new = await turnover_by_session(date.fromisoformat(state["day"]), datetime.now(IST).date())
        for day in sorted(new):
            state = {"day": day.isoformat(), "crore": add_session(state["crore"], new[day])}
        if new:
            await set_system_setting(SETTING, json.dumps(state))
    except Exception:
        logger.exception("SCZ groups: traded value not updated; using the figures of %s", state["day"])
    orch.scz_liquid = most_traded(state["crore"], orch.instruments, LIQUID_COUNT)
    logger.info("SCZ groups: %d NIFTY, %d NON NIFTY, %d of them liquid (traded value up to %s)",
                sum(i.is_nifty for i in orch.instruments), sum(not i.is_nifty for i in orch.instruments),
                len(orch.scz_liquid), state["day"])
