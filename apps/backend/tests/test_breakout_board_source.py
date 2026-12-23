"""What the Sector Scope board is allowed to show.

Three production symptoms are pinned here:

1. A stock whose break the engine has RETRACTED (its 09:15-10:15 zone was
   repaired with the broker's exact OHLC, so the close no longer clears it)
   must leave the board. The BreakoutEvent table never deletes a row, so a
   DB-sourced board showed such a stock for the rest of the day.
2. A break the live scan has just found must be on the board on that scan,
   without waiting for the DB write that follows it.
3. A stock the engine has NOT judged yet (its book still has no candles for
   today, or its 09:15-10:15 zone is not exact yet -- both normal for a while
   after a restart) must keep its stored row -- a retraction and "not looked at
   yet" are different things.
"""
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from app.api.payloads import _breakout_maps
from app.engine.orchestrator import Orchestrator

IST = ZoneInfo("Asia/Kolkata")
TODAY = date(2026, 12, 21)


def _t(h, m, day=TODAY):
    return datetime(day.year, day.month, day.day, h, m, tzinfo=IST)


class _Entry:
    """Stand-in for engine.breakout_filter's BreakoutEntry."""

    def __init__(self, symbol, direction, t, high=102.0, low=100.0, sp=80.0):
        self.symbol = symbol
        self.direction = direction
        self.breakout_time = t
        self.one_hour_high = high
        self.one_hour_low = low
        self.one_hour_sp = sp


class _Row:
    """Stand-in for a BreakoutEvent DB row."""

    def __init__(self, symbol, direction, t, high=102.0, low=100.0, sp=80.0):
        self.symbol = symbol
        self.direction = direction
        self.breakout_time = t
        self.one_hour_high = high
        self.one_hour_low = low
        self.one_hour_sp = sp


class _Book:
    def __init__(self, trading_date):
        self.trading_date = trading_date


class _State:
    def __init__(self, entries, scan_date):
        self.breakout_filter = entries
        self.breakout_scan_date = scan_date


class _Orch:
    """``zones``: stocks whose 09:15-10:15 zone is exact (default: all with a book)."""

    def __init__(self, entries, scan_date, books=None, zones=None):
        self.state = _State(entries, scan_date)
        self.books = books or {}
        self.instruments = [SimpleNamespace(symbol=s) for s in self.books]
        self._breakout_zones = {s: (TODAY, 102.0, 100.0, 101.0) for s in (self.books if zones is None else zones)}

    breakout_judged = Orchestrator.breakout_judged


@pytest.fixture
def db_rows(monkeypatch):
    """Patch the DB read in payloads to return whatever a test sets."""
    rows: list = []

    class _Result:
        def scalars(self):
            return self

        def all(self):
            return list(rows)

    class _DB:
        async def execute(self, _stmt):
            return _Result()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr("app.api.payloads.get_sessionmaker", lambda: (lambda: _DB()))
    return rows


@pytest.mark.asyncio
async def test_retracted_break_leaves_the_board(db_rows):
    # DB still holds the break detected at 10:16 against the un-repaired zone.
    db_rows.append(_Row("TCS", "BREAKOUT", _t(10, 16)))
    # The engine has scanned today and has a today-book for TCS: it looked and
    # found nothing.
    orch = _Orch([], TODAY, books={"TCS": _Book(TODAY)})

    bo, bd, panel = await _breakout_maps(orch, TODAY)

    assert bo == {} and bd == {} and panel == {}


@pytest.mark.asyncio
async def test_live_break_shows_without_waiting_for_the_db(db_rows):
    # Nothing written yet -- the scan has only just found it.
    orch = _Orch([_Entry("INFY", "BREAKOUT", _t(10, 22))], TODAY, books={"INFY": _Book(TODAY)})

    bo, bd, panel = await _breakout_maps(orch, TODAY)

    assert bo == {"INFY": "10:22 AM"}
    assert bd == {}
    assert panel["INFY"]["sp_panel_eligible"] is True
    assert panel["INFY"]["one_hour_range_pct"] == 2.0


@pytest.mark.asyncio
async def test_breakdown_outside_the_panel_window_is_not_displayed(db_rows):
    """The engine detects a break at any time after 10:15, but this page shows
    only the 10:15-11:15 window, so a 2:05 PM event is carried and flagged
    ineligible rather than listed."""
    orch = _Orch([_Entry("SBIN", "BREAKDOWN", _t(14, 5))], TODAY, books={"SBIN": _Book(TODAY)})

    bo, bd, panel = await _breakout_maps(orch, TODAY)

    assert bd == {"SBIN": "2:05 PM"}
    assert bo == {}
    assert panel["SBIN"]["sp_panel_eligible"] is False


@pytest.mark.asyncio
async def test_unrehydrated_symbol_keeps_its_stored_row(db_rows):
    """After a restart the engine has not judged this stock yet."""
    db_rows.append(_Row("WIPRO", "BREAKOUT", _t(10, 40)))
    orch = _Orch([], TODAY, books={})  # no book at all for WIPRO

    bo, _bd, panel = await _breakout_maps(orch, TODAY)

    assert bo == {"WIPRO": "10:40 AM"}
    assert panel["WIPRO"]["sp_panel_eligible"] is True


@pytest.mark.asyncio
async def test_restart_does_not_blank_the_board_while_zones_are_unknown(db_rows):
    """23 Dec 2026: after every restart the books were back within seconds but no
    zone was exact until the stock's next tick, so the scan skipped all 209 stocks
    and the page said "0 breakouts" for up to two minutes, with 83 on file."""
    db_rows.append(_Row("WIPRO", "BREAKDOWN", _t(11, 3), sp=95.0))
    db_rows.append(_Row("TCS", "BREAKOUT", _t(10, 16)))
    books = {"WIPRO": _Book(TODAY), "TCS": _Book(TODAY)}
    orch = _Orch([], TODAY, books=books, zones=["TCS"])   # TCS judged: no break

    bo, bd, panel = await _breakout_maps(orch, TODAY)

    assert bd == {"WIPRO": "11:03 AM"} and bo == {}
    assert panel["WIPRO"]["one_hour_sp"] == 95.0


@pytest.mark.asyncio
async def test_book_still_on_yesterday_keeps_its_stored_row(db_rows):
    db_rows.append(_Row("WIPRO", "BREAKOUT", _t(10, 40)))
    orch = _Orch([], TODAY, books={"WIPRO": _Book(TODAY - timedelta(days=1))})

    bo, _bd, _panel = await _breakout_maps(orch, TODAY)

    assert bo == {"WIPRO": "10:40 AM"}


@pytest.mark.asyncio
async def test_db_is_used_before_the_engine_has_scanned_today(db_rows):
    db_rows.append(_Row("TCS", "BREAKOUT", _t(10, 16)))
    orch = _Orch([], None, books={"TCS": _Book(TODAY)})  # scan has not run

    bo, _bd, _panel = await _breakout_maps(orch, TODAY)

    assert bo == {"TCS": "10:16 AM"}


@pytest.mark.asyncio
async def test_row_carrying_yesterdays_candle_is_never_shown(db_rows):
    db_rows.append(_Row("TCS", "BREAKOUT", _t(11, 15, TODAY - timedelta(days=1))))
    orch = _Orch([], None, books={})

    bo, bd, panel = await _breakout_maps(orch, TODAY)

    assert bo == {} and bd == {} and panel == {}


@pytest.mark.asyncio
async def test_live_entry_wins_over_a_stale_db_time(db_rows):
    """The zone was repaired, the real break came later; the board shows the
    engine's time, not the earlier one still sitting in the table."""
    db_rows.append(_Row("TCS", "BREAKOUT", _t(10, 16)))
    orch = _Orch([_Entry("TCS", "BREAKOUT", _t(10, 48))], TODAY, books={"TCS": _Book(TODAY)})

    bo, _bd, _panel = await _breakout_maps(orch, TODAY)

    assert bo == {"TCS": "10:48 AM"}


@pytest.mark.asyncio
async def test_db_failure_still_serves_the_live_scan(monkeypatch):
    def _boom():
        raise RuntimeError("db down")

    monkeypatch.setattr("app.api.payloads.get_sessionmaker", _boom)
    orch = _Orch([_Entry("INFY", "BREAKOUT", _t(10, 22))], TODAY, books={"INFY": _Book(TODAY)})

    bo, _bd, _panel = await _breakout_maps(orch, TODAY)

    assert bo == {"INFY": "10:22 AM"}


def test_engine_records_the_day_it_scanned():
    """run_breakout_filter must stamp the scan date even on an empty result --
    that stamp is what lets the payload tell "no breaks yet" apart from
    "the engine has not looked"."""
    from app.engine.orchestrator import Orchestrator

    orch = Orchestrator.__new__(Orchestrator)  # no broker / no event loop needed
    from app.engine.orchestrator import EngineState

    orch.state = EngineState()
    orch.instruments = []
    orch.books = {}
    orch._breakout_scan_cache = {}
    orch._sector_is_bearish = {}
    orch._touch = lambda: None

    assert orch.state.breakout_scan_date is None
    orch.run_breakout_filter()

    from datetime import datetime as _dt

    from app.core.timeframes import IST as _IST

    assert orch.state.breakout_scan_date == _dt.now(_IST).date()
    assert orch.state.breakout_filter == []
