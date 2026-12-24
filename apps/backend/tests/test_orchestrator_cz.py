"""Regression: run_cz must purge DB-restored/carried CZ ghosts once the engine
re-evaluates a symbol with a valid base and forms nothing — but keep them while
the book is still rehydrating (no base yet)."""
from __future__ import annotations

from datetime import datetime

import pytest

import tests.conftest as cf
from app.core.timeframes import IST
from app.engine.orchestrator import Orchestrator
from app.models.domain import CZSignal, CZStatus, Instrument
from app.engine.cz_engine import CZEvent
from tests.conftest import book_from_minutes, fill_hour


@pytest.fixture(autouse=True)
def today(monkeypatch):
    """Candles of TODAY: a book that holds another day says nothing about today's zones."""
    now = datetime.now(IST)
    monkeypatch.setattr(cf, "DAY", datetime(now.year, now.month, now.day))


def _ghost(symbol: str) -> CZEvent:
    """A stale ACTIVE zone stamped TODAY (so it survives the today-filter)."""
    now = datetime.now(IST)
    return CZEvent(
        symbol=symbol, sector="INFRA", cz_number=1,
        base_high=396.35, base_low=388.65, cz_range=1.94,
        formation_time=now, last_seen_time=now,
        status=CZStatus.ACTIVE, signal=CZSignal.FORMATION,
    )


def _no_zone_minutes(symbol: str) -> list:
    """Full day where every hour widens past the base -> engine forms no CZ,
    yet hour_candle(0) exists (valid base)."""
    m = []
    m += fill_hour(symbol, 9, 15, 10, 15, high=110, low=100, open_=105, close=106)
    m += fill_hour(symbol, 10, 15, 11, 15, high=115, low=105, open_=112, close=113)
    m += fill_hour(symbol, 11, 15, 12, 15, high=120, low=110, open_=117, close=118)
    return m


def test_run_cz_purges_ghost_when_engine_has_base():
    orch = Orchestrator()
    orch.instruments = [Instrument(symbol="GHOST", token="1", sector="INFRA", is_nifty=True)]
    orch.books = {"GHOST": book_from_minutes("GHOST", _no_zone_minutes("GHOST"))}
    orch.state.cz_events = {"GHOST": [_ghost("GHOST")]}

    orch.run_cz()

    # Engine had a valid base and formed nothing -> ghost purged.
    assert "GHOST" not in orch.state.cz_events


def test_run_cz_keeps_carried_while_book_rehydrating():
    orch = Orchestrator()
    orch.instruments = [Instrument(symbol="REHYD", token="2", sector="INFRA", is_nifty=True)]
    # Only the 11:15-12:15 hour present: clock >= CZ_START but no 1st-hour base.
    minutes = fill_hour("REHYD", 11, 15, 12, 15, high=120, low=110, open_=115, close=116)
    orch.books = {"REHYD": book_from_minutes("REHYD", minutes)}
    ghost = _ghost("REHYD")
    orch.state.cz_events = {"REHYD": [ghost]}

    orch.run_cz()

    # No valid base yet -> engine can't reconcile, carried event kept.
    assert orch.state.cz_events.get("REHYD") == [ghost]

