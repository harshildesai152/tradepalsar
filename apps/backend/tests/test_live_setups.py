"""Regression tests from REAL market setups (29 Jun 2026, NSE 5M charts).

Each models the documented hour-candle structure and asserts the CZ engine
produces the same formation / continuation / breakout the trader annotated on
TradingView. These lock the engine's behaviour to observed live patterns.

Charts verified:
  VEDL       -- CZ1 forms 11:15, CONTINUES 12:15, breakout 1:12 PM   (Case 2)
  LICI       -- CZ1 forms 11:15, CONTINUES twice, breakout 1:54 PM   (Case 2, extended)
  NATIONALUM -- CZ forms 11:15, breakout 11:26 AM same window        (Case 1)

Hour candles (start, end) per app.core.timeframes.HOUR_CANDLES:
  idx 0: 09:15-10:15 (base)   idx 1: 10:15-11:15   idx 2: 11:15-12:15
  idx 3: 12:15-13:15          idx 4: 13:15-14:15   idx 5: 14:15-15:15
"""
from app.engine.cz_engine import evaluate_symbol_cz, latest_cz_per_number
from app.models.domain import CZSignal, CZStatus
from tests.conftest import book_from_minutes, fill_hour, minute_candle


def _breakout_minute(symbol, close_h, close_m, price):
    """A 1-min candle that CLOSES at the annotated breakout time.

    A candle that starts at HH:MM closes at HH:MM+1, and the engine records the
    candle's END as the breakout time. So to make the break register at the
    annotated clock time, we start the candle one minute earlier.
    """
    start_m = close_m - 1
    start_h = close_h
    if start_m < 0:
        start_m += 60
        start_h -= 1
    return minute_candle(symbol, start_h, start_m, price, price, price, price)


class TestVEDL:
    """CZ1 at 11:15, CONTINUE at 12:15, breakout 1:12 PM. Base high ~277.27."""

    def _book(self):
        m = []
        # 1st 1H (base): wide opening range ~271-277.27.
        m += fill_hour("VEDL", 9, 15, 10, 15, high=277.27, low=271.00, open_=273, close=276)
        # 2nd 1H: inside base -> CZ1 forms at 11:15.
        m += fill_hour("VEDL", 10, 15, 11, 15, high=276.50, low=275.00, open_=276, close=276)
        # 3rd 1H: still inside base -> CZ1 CONTINUES at 12:15.
        m += fill_hour("VEDL", 11, 15, 12, 15, high=276.80, low=275.20, open_=276, close=276)
        # Breakout at 1:12 PM (4th 1H window): 1-min close above 277.27.
        m.append(_breakout_minute("VEDL", 13, 12, 277.50))
        return book_from_minutes("VEDL", m)

    def test_formation_continue_breakout(self):
        events = evaluate_symbol_cz("VEDL", "METAL", self._book(), sector_is_bearish=False)

        # CZ1 forms first.
        assert events[0].cz_number == 1
        assert events[0].signal is CZSignal.FORMATION
        assert round(events[0].base_high, 2) == 277.27

        # At least one CONTINUE (another FORMATION emit on same CZ1) before breakout.
        formations = [e for e in events if e.signal is CZSignal.FORMATION]
        assert len(formations) >= 2, "expected a CZ1 CONTINUE event"
        assert all(e.cz_number == 1 for e in formations)

        # Breakout occurs, still CZ1.
        brk = [e for e in events if e.signal is CZSignal.BREAKOUT]
        assert brk and brk[0].cz_number == 1
        assert brk[0].breakout_time.hour == 13 and brk[0].breakout_time.minute == 12

    def test_cz_range_close_to_annotation(self):
        # Annotated CZ1 RANGE = +2.35%. (277.27-271)/277.27*100 = 2.26% (chart-read).
        from app.engine.cz_engine import cz_range_pct
        assert abs(cz_range_pct(277.27, 271.00) - 2.35) < 0.2


class TestLICI:
    """CZ1 at 11:15, CONTINUE twice (stays CZ1), breakout 1:54 PM. Base high ~429.02."""

    def _book(self):
        m = []
        m += fill_hour("LICI", 9, 15, 10, 15, high=429.02, low=421.00, open_=423, close=428)
        # Three consecutive inside 1H candles -> CZ1, CONTINUE, CONTINUE.
        m += fill_hour("LICI", 10, 15, 11, 15, high=428.50, low=426.80, open_=428, close=427)
        m += fill_hour("LICI", 11, 15, 12, 15, high=428.00, low=426.50, open_=427, close=427)
        m += fill_hour("LICI", 12, 15, 13, 15, high=427.80, low=426.63, open_=427, close=427)
        # Breakout at 1:54 PM (5th 1H window): close above 429.02.
        m.append(_breakout_minute("LICI", 13, 54, 429.50))
        return book_from_minutes("LICI", m)

    def test_stays_cz1_through_multiple_continues(self):
        events = evaluate_symbol_cz("LICI", "FINANCE", self._book(), sector_is_bearish=False)

        # The whole consolidation must remain CZ1 -- never advance to CZ2 on a
        # mere continuation (only a real breakout advances the counter).
        assert all(e.cz_number == 1 for e in events), "continuation must stay CZ1"

        formations = [e for e in events if e.signal is CZSignal.FORMATION]
        assert len(formations) >= 3, "expected CZ1 + two CONTINUE events"

        latest = latest_cz_per_number(events)
        assert len(latest) == 1                      # exactly one CZ (CZ1)
        assert latest[0].status is CZStatus.BREAKOUT  # ended in breakout
        assert latest[0].breakout_time.hour == 13 and latest[0].breakout_time.minute == 54


class TestNATIONALUM:
    """CZ forms 11:15, breakout 11:26 AM in the SAME window. Base high ~339.69."""

    def _book(self):
        m = []
        m += fill_hour("NATIONALUM", 9, 15, 10, 15, high=339.69, low=335.00, open_=337, close=338)
        # 2nd 1H inside base -> CZ forms at 11:15.
        m += fill_hour("NATIONALUM", 10, 15, 11, 15, high=339.00, low=337.50, open_=338, close=338)
        # Breakout just 11 min after formation, within the 3rd 1H window.
        m.append(_breakout_minute("NATIONALUM", 11, 26, 340.00))
        return book_from_minutes("NATIONALUM", m)

    def test_same_window_breakout(self):
        events = evaluate_symbol_cz("NATIONALUM", "METAL", self._book(), sector_is_bearish=False)

        assert events[0].cz_number == 1
        assert events[0].signal is CZSignal.FORMATION
        assert round(events[0].base_high, 2) == 339.69

        brk = [e for e in events if e.signal is CZSignal.BREAKOUT]
        assert brk, "expected a same-window breakout"
        assert brk[0].breakout_time.hour == 11 and brk[0].breakout_time.minute == 26
