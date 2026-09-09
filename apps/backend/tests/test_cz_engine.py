"""Verify the CZ engine against the documented TATACONSUMER / GJPROP cases."""
from app.engine.cz_engine import (
    cz_range_pct,
    evaluate_symbol_cz,
    is_inside,
    latest_cz_per_number,
)
from app.models.domain import CZSignal, CZStatus
from tests.conftest import book_from_minutes, fill_hour, minute_candle


def test_cz_range_gjprop():
    # Part 4.3: (1853-1832)/1853*100 = 1.13%
    assert cz_range_pct(1853, 1832) == 1.13


def test_inside_condition():
    from app.models.domain import Candle
    from tests.conftest import ist_dt

    base = Candle(symbol="X", start=ist_dt(9, 15), end=ist_dt(10, 15),
                  open=1109, high=1109, low=1100, close=1105)
    inside = Candle(symbol="X", start=ist_dt(10, 15), end=ist_dt(11, 15),
                    open=1104, high=1107, low=1101, close=1103)
    outside = Candle(symbol="X", start=ist_dt(10, 15), end=ist_dt(11, 15),
                     open=1104, high=1111, low=1105, close=1108)
    assert is_inside(base, inside) is True
    assert is_inside(base, outside) is False


def _tataconsumer_base_and_2nd(breakout_minute=None):
    """1st candle H1109/L1100, 2nd candle H1107/L1101 (inside -> CZ1)."""
    minutes = []
    minutes += fill_hour("TATACONSUMER", 9, 15, 10, 15, high=1109, low=1100, open_=1105, close=1106)
    minutes += fill_hour("TATACONSUMER", 10, 15, 11, 15, high=1107, low=1101, open_=1104, close=1105)
    if breakout_minute is not None:
        h, m, price = breakout_minute
        minutes.append(minute_candle("TATACONSUMER", h, m, price, price, price, price))
    return minutes


class TestCase1:
    """CZ1 forms at 11:15, breakout in same window (11:44)."""

    def test_cz1_forms_and_breaks_out(self):
        minutes = _tataconsumer_base_and_2nd(breakout_minute=(11, 44, 1112))
        book = book_from_minutes("TATACONSUMER", minutes)
        events = evaluate_symbol_cz("TATACONSUMER", "FMCG", book)

        assert len(events) >= 2
        formation = events[0]
        assert formation.cz_number == 1
        assert formation.signal is CZSignal.FORMATION
        assert formation.base_high == 1109
        assert formation.base_low == 1100

        breakout = [e for e in events if e.signal is CZSignal.BREAKOUT]
        assert breakout, "expected a breakout event"
        assert breakout[0].status is CZStatus.BREAKOUT
        assert breakout[0].cz_number == 1


class TestCase4:
    """No CZ at 11:15 (2nd candle breaks above 1st), CZ forms later."""

    def test_rolling_base_delayed_cz1(self):
        minutes = []
        # 1st base H1109/L1100.
        minutes += fill_hour("TC", 9, 15, 10, 15, high=1109, low=1100, open_=1105, close=1106)
        # 2nd candle H1111 > 1109 -> NOT inside -> becomes new base (Case 4).
        minutes += fill_hour("TC", 10, 15, 11, 15, high=1111, low=1105, open_=1107, close=1110)
        # 3rd candle H1110 < 1111 and L1107 > 1105 -> inside new base -> CZ1.
        minutes += fill_hour("TC", 11, 15, 12, 15, high=1110, low=1107, open_=1108, close=1109)
        book = book_from_minutes("TC", minutes)
        events = evaluate_symbol_cz("TC", "FMCG", book)

        formations = [e for e in events if e.signal is CZSignal.FORMATION]
        assert formations, "a CZ should eventually form on the rolling base"
        first = formations[0]
        # Still CZ1 even though delayed.
        assert first.cz_number == 1
        # Base must be the rolling (2nd) candle, not the original 1st.
        assert first.base_high == 1111
        assert first.base_low == 1105


def test_formation_time_pinned_across_continues():
    """A CZ that forms early and stays inside for several hours must keep its
    ORIGINAL formation_time; only last_seen_time advances. Regression for the
    bug where each hourly continue overwrote formation_time, so after collapsing
    to the latest event the reported formation drifted to the last hour (a zone
    that formed at 11:15 and held to 14:15 was wrongly reported as 14:15).
    """
    from tests.conftest import ist_dt

    minutes = []
    # 1st 1H base H1109/L1100.
    minutes += fill_hour("HOLD", 9, 15, 10, 15, high=1109, low=1100, open_=1105, close=1106)
    # Three consecutive inside hours (never breaks the base) -> CZ1 continues.
    minutes += fill_hour("HOLD", 10, 15, 11, 15, high=1107, low=1101, open_=1104, close=1105)
    minutes += fill_hour("HOLD", 11, 15, 12, 15, high=1106, low=1102, open_=1104, close=1105)
    minutes += fill_hour("HOLD", 12, 15, 13, 15, high=1108, low=1101, open_=1104, close=1105)
    book = book_from_minutes("HOLD", minutes)

    collapsed = latest_cz_per_number(evaluate_symbol_cz("HOLD", "FMCG", book))
    assert len(collapsed) == 1
    cz = collapsed[0]
    assert cz.cz_number == 1
    assert cz.status is CZStatus.ACTIVE
    # Formed when the FIRST inside candle closed (11:15), not the last (13:15).
    assert cz.formation_time == ist_dt(11, 15)
    # Freshness tracks the latest continued hour.
    assert cz.last_seen_time == ist_dt(13, 15)
    # Base is still the 1st-hour candle, untouched.
    assert cz.base_high == 1109
    assert cz.base_low == 1100


def test_no_first_hour_yields_no_events():
    # Only a couple of stray minutes, no complete first hour.
    minutes = [minute_candle("X", 9, 16, 100, 101, 99, 100)]
    book = book_from_minutes("X", minutes)
    assert evaluate_symbol_cz("X", "S", book) == []


class TestBearishCZ:
    """Part 4B -- SUN PHARMA bearish CZ. Trigger = 1M close BELOW base LOW."""

    def test_cz_range_sunpharma(self):
        # 4B.3: (1205-1165)/1205*100 = 3.32%
        assert cz_range_pct(1205, 1165) == 3.32

    def _sunpharma_book(self, breakdown_minute=None):
        # 1st 1H base H1205/L1165; 2nd 1H H1200/L1170 (inside) -> CZ1.
        minutes = []
        minutes += fill_hour("SUNPHARMA", 9, 15, 10, 15, high=1205, low=1165, open_=1185, close=1180)
        minutes += fill_hour("SUNPHARMA", 10, 15, 11, 15, high=1200, low=1170, open_=1185, close=1175)
        if breakdown_minute is not None:
            h, m, price = breakdown_minute
            minutes.append(minute_candle("SUNPHARMA", h, m, price, price, price, price))
        return book_from_minutes("SUNPHARMA", minutes)

    def test_case1_breakdown_below_low(self):
        # 4B.6 Case 1: 11:38 close 1162 < 1165 -> BREAKDOWN.
        book = self._sunpharma_book(breakdown_minute=(11, 38, 1162))
        events = evaluate_symbol_cz("SUNPHARMA", "PHARMA", book, sector_is_bearish=True)

        formation = events[0]
        assert formation.cz_number == 1
        assert formation.signal is CZSignal.FORMATION
        assert formation.base_low == 1165

        breakdowns = [e for e in events if e.signal is CZSignal.BREAKDOWN]
        assert breakdowns, "expected a BREAKDOWN event for a bearish CZ"
        assert breakdowns[0].status is CZStatus.BREAKDOWN
        assert breakdowns[0].breakout_time is not None

    def test_bearish_does_not_trigger_on_upward_escape(self):
        # A close ABOVE base HIGH must NOT count as a bearish breakdown.
        book = self._sunpharma_book(breakdown_minute=(11, 38, 1210))  # above 1205
        events = evaluate_symbol_cz("SUNPHARMA", "PHARMA", book, sector_is_bearish=True)
        assert not [e for e in events if e.signal is CZSignal.BREAKDOWN]

    def test_bullish_flag_would_emit_breakout_not_breakdown(self):
        # Same candles, but treated as bullish: a close above high = BREAKOUT.
        book = self._sunpharma_book(breakdown_minute=(11, 38, 1210))
        events = evaluate_symbol_cz("SUNPHARMA", "PHARMA", book, sector_is_bearish=False)
        assert [e for e in events if e.signal is CZSignal.BREAKOUT]


def test_latest_cz_per_number_collapses_stream():
    minutes = _tataconsumer_base_and_2nd(breakout_minute=(11, 44, 1112))
    book = book_from_minutes("TATACONSUMER", minutes)
    events = evaluate_symbol_cz("TATACONSUMER", "FMCG", book)
    latest = latest_cz_per_number(events)
    # CZ1 should collapse to its final (breakout) state.
    assert len(latest) == 1
    assert latest[0].cz_number == 1
    assert latest[0].status is CZStatus.BREAKOUT
