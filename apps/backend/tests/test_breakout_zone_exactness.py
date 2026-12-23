"""The 1H zone the breakout scan judges against must come from an exact source.

Our own 1-minute candles are built by sampling LTP ticks, so the high they
record sits inside the minute's true range. Folded over 09:15-10:15 those misses
compound into an UNDERSTATED zone high (and overstated low), and the stock then
only has to reach that wrong level for the scan to report a breakout the market
never printed. That is what put a long list of stocks that had not broken out on
the Sector Scope board.
"""
from types import SimpleNamespace
from datetime import date, datetime, timedelta

import pytz

from app.engine.aggregator import SymbolCandleBook
from app.engine.breakout_filter import build_breakout_filter, detect_breakout
from app.models.domain import Candle

IST = pytz.timezone("Asia/Kolkata")
DAY = date(2026, 12, 21)


def _minute(sym, h, m, o, hi, lo, c):
    start = IST.localize(datetime(DAY.year, DAY.month, DAY.day, h, m))
    return Candle(symbol=sym, start=start, end=start + timedelta(minutes=1),
                  open=o, high=hi, low=lo, close=c, volume=1.0)


def _book_with_tick_zone(sym="TCS"):
    """A book whose 09:15-10:15 ticks topped out at 100.0 while the real first
    hour reached 103.0, then a 10:20 close at 101.0 -- above the tick zone,
    below the real one."""
    b = SymbolCandleBook(sym)
    for i in range(60):
        h, m = divmod(9 * 60 + 15 + i, 60)
        b.add_minute(_minute(sym, h, m, 99.0, 100.0, 98.0, 99.5), live=True)
    b.add_minute(_minute(sym, 10, 20, 100.5, 101.0, 100.0, 101.0), live=True)
    return b


def test_tick_zone_alone_reports_a_breakout_that_never_happened():
    """Pins the old behaviour, so the regression is visible if it returns."""
    entry = detect_breakout("TCS", "IT", _book_with_tick_zone(), False)
    assert entry is not None
    assert entry.direction == "BREAKOUT"
    assert entry.one_hour_high == 100.0  # the understated tick high


def test_exact_zone_rejects_the_same_candle():
    entry = detect_breakout(
        "TCS", "IT", _book_with_tick_zone(), False, zone=(103.0, 97.0, 99.5)
    )
    assert entry is None


def test_exact_zone_still_reports_a_real_break():
    b = _book_with_tick_zone()
    b.add_minute(_minute("TCS", 10, 30, 103.0, 104.0, 102.9, 103.5), live=True)
    entry = detect_breakout("TCS", "IT", b, False, zone=(103.0, 97.0, 99.5))
    assert entry is not None
    assert entry.direction == "BREAKOUT"
    assert entry.breakout_price == 103.5
    assert entry.one_hour_high == 103.0


def test_exact_zone_reports_a_breakdown_below_the_real_low():
    b = _book_with_tick_zone()
    b.add_minute(_minute("TCS", 10, 35, 97.0, 97.1, 96.0, 96.4), live=True)
    entry = detect_breakout("TCS", "IT", b, False, zone=(103.0, 97.0, 99.5))
    assert entry.direction == "BREAKDOWN"
    assert entry.one_hour_low == 97.0


def test_symbol_without_an_exact_zone_is_skipped_entirely():
    books = {"TCS": _book_with_tick_zone()}
    out = build_breakout_filter(
        [("TCS", "IT", False)], books, zones={}, require_exact_zone=True,
        trading_date=DAY,
    )
    assert out == []


def test_symbol_with_an_exact_zone_is_judged_against_it():
    books = {"TCS": _book_with_tick_zone()}
    out = build_breakout_filter(
        [("TCS", "IT", False)], books,
        zones={"TCS": (103.0, 97.0, 99.5)}, require_exact_zone=True,
        trading_date=DAY,
    )
    assert out == []  # 101.0 does not clear the real 103.0

    books["TCS"].add_minute(_minute("TCS", 10, 40, 103.0, 104.0, 102.9, 103.4), live=True)
    out = build_breakout_filter(
        [("TCS", "IT", False)], books,
        zones={"TCS": (103.0, 97.0, 99.5)}, require_exact_zone=True,
        trading_date=DAY,
    )
    assert [e.symbol for e in out] == ["TCS"]


def test_a_repaired_zone_retracts_a_break_found_against_the_tick_zone():
    """The scan is memoised per book revision; the zone is part of that key, so
    a zone corrected by the first-hour repair forces a rescan instead of leaving
    the wrong break cached."""
    books = {"TCS": _book_with_tick_zone()}
    cache: dict = {}
    first = build_breakout_filter(
        [("TCS", "IT", False)], books, cache=cache,
        zones={"TCS": (100.0, 98.0, 99.5)}, require_exact_zone=True,
        trading_date=DAY,
    )
    assert [e.symbol for e in first] == ["TCS"]

    after = build_breakout_filter(
        [("TCS", "IT", False)], books, cache=cache,
        zones={"TCS": (103.0, 97.0, 99.5)}, require_exact_zone=True,
        trading_date=DAY,
    )
    assert after == []


# --- the orchestrator's source gate -----------------------------------------

def _at(h, m, s=0):
    return IST.localize(datetime(DAY.year, DAY.month, DAY.day, h, m, s))


def _orch_with(src, slot=(99.0, 103.0, 97.0, 99.5), live_at=None):
    from app.engine.orchestrator import EngineState, Orchestrator
    from app.engine.sp_live import SLOT_COUNT

    class _Inst:
        symbol, sector = "TCS", "IT"

    o = Orchestrator.__new__(Orchestrator)
    o.state = EngineState()
    o.instruments = [_Inst()]
    o._breakout_zones = {}
    o._breakout_zone_reported = None
    # the stock's own ticks have moved past 10:15 (what lets a zone be frozen)
    o.sp_tracker = SimpleNamespace(live=lambda _s: (*slot, live_at or _at(10, 20)))
    slots = [None] * SLOT_COUNT
    srcs = [None] * SLOT_COUNT
    slots[SLOT_COUNT - 1] = slot
    srcs[SLOT_COUNT - 1] = src
    o.resolved_slots = lambda _s, _n: {"date": DAY, "slots": slots, "src": srcs, "done": SLOT_COUNT}
    return o


def test_broker_sourced_zone_is_accepted():
    o = _orch_with("broker")
    assert o._exact_first_hour_zones(IST.localize(datetime(DAY.year, DAY.month, DAY.day, 10, 30))) \
        == {"TCS": (103.0, 97.0, 99.5)}


def test_exchange_sourced_zone_is_accepted():
    o = _orch_with("exchange")
    assert "TCS" in o._exact_first_hour_zones(
        IST.localize(datetime(DAY.year, DAY.month, DAY.day, 10, 30)))


def test_exchange_zone_waits_until_the_stocks_ticks_pass_1015():
    """A tick of 10:10-10:15 still on the way can widen the zone, so an exchange
    zone must not be frozen from a stream that has only reached 10:14."""
    o = _orch_with("exchange", live_at=_at(10, 14, 50))
    assert o._exact_first_hour_zones(_at(10, 15, 17)) == {}
    assert o._breakout_zones == {}


def test_tick_sourced_zone_is_refused():
    o = _orch_with("ticks")
    assert o._exact_first_hour_zones(
        IST.localize(datetime(DAY.year, DAY.month, DAY.day, 10, 30))) == {}
    assert o._breakout_zones == {}  # not frozen either -- retry after repair
