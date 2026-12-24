"""CZ scanner rules (Dec 2026):

* Every stock is scanned for BOTH directions, whatever its sector is doing:
  first 1M close above base HIGH -> BREAKOUT, below base LOW -> BREAKDOWN.
* Strict comparisons ("close ABOVE / BELOW"): a close exactly at the edge is
  not a break.
* Breaks after the 6th 1H candle (15:15 -> 15:30) are captured, including for a
  zone that only formed at 15:15.
* Spec cases 2 / 3 / 4 (TATACONSUMER) with internally consistent candles.
* The orchestrator never lets the sector direction change a CZ result, and a
  previously recorded break is only carried onto the SAME zone.
"""
from __future__ import annotations

from datetime import datetime

import pytest

import tests.conftest as cf
from app.engine.aggregator import SymbolCandleBook
from app.engine.cz_engine import (
    CZEvent,
    evaluate_symbol_cz,
    latest_cz_per_number,
    same_cz_zone,
)
from app.engine.orchestrator import Orchestrator
from app.models.domain import CZSignal, CZStatus, Instrument
from tests.conftest import book_from_minutes, fill_hour, minute_candle

S = "TATACONSUMER"
HOURS = [(9, 15, 10, 15), (10, 15, 11, 15), (11, 15, 12, 15),
         (12, 15, 13, 15), (13, 15, 14, 15), (14, 15, 15, 15)]


def _hours(spec, symbol=S):
    out = []
    for i, (hi, lo) in enumerate(spec):
        a, b, c, d = HOURS[i]
        mid = round((hi + lo) / 2, 2)
        out += fill_hour(symbol, a, b, c, d, high=hi, low=lo, open_=mid, close=mid)
    return out


def _put(minutes, h, m, price, symbol=S):
    """Replace the 1M candle starting at h:m with a flat candle at `price`
    (it CLOSES at h:m+1, which is what the engine records)."""
    kept = [c for c in minutes if not (c.start.hour == h and c.start.minute == m)]
    kept.append(minute_candle(symbol, h, m, price, price, price, price))
    return sorted(kept, key=lambda c: c.start)


def _run(minutes, symbol=S):
    return latest_cz_per_number(evaluate_symbol_cz(symbol, "FMCG", book_from_minutes(symbol, minutes)))


def _hm(dt):
    return dt.strftime("%H:%M") if dt else None


# --- direction neutrality ----------------------------------------------------

def test_close_below_base_low_is_breakdown_for_any_stock():
    m = _put(_hours([(1109, 1100), (1107, 1101), (1105, 1095)]), 11, 40, 1099)
    (cz1,) = _run(m)
    assert cz1.status is CZStatus.BREAKDOWN
    assert cz1.signal is CZSignal.BREAKDOWN
    assert _hm(cz1.breakout_time) == "11:41"


def test_close_above_base_high_is_breakout_for_any_stock():
    m = _put(_hours([(1109, 1100), (1107, 1101), (1112, 1102)]), 11, 40, 1110)
    (cz1,) = _run(m)
    assert cz1.status is CZStatus.BREAKOUT
    assert _hm(cz1.breakout_time) == "11:41"


def test_first_side_to_break_wins():
    m = _hours([(1109, 1100), (1107, 1101), (1112, 1095)])
    m = _put(m, 11, 30, 1111)   # breakout closes 11:31
    m = _put(m, 11, 50, 1098)   # later breakdown is irrelevant
    (cz1,) = _run(m)
    assert cz1.status is CZStatus.BREAKOUT
    assert _hm(cz1.breakout_time) == "11:31"


def test_wick_beyond_edge_without_close_keeps_cz_active():
    # 3rd hour's HIGH pokes above 1109 but no 1M CLOSE does -> not a break.
    m = _hours([(1109, 1100), (1107, 1101), (1111, 1102)])
    (cz1,) = _run(m)
    assert cz1.status is CZStatus.ACTIVE
    assert cz1.breakout_time is None


# --- strict edge -------------------------------------------------------------

def test_close_exactly_at_base_high_is_not_a_breakout():
    m = _put(_hours([(1109, 1100), (1107, 1101), (1109, 1102)]), 11, 49, 1109)
    (cz1,) = _run(m)
    assert cz1.status is CZStatus.ACTIVE


def test_close_exactly_at_base_low_is_not_a_breakdown():
    m = _put(_hours([(1109, 1100), (1107, 1101), (1106, 1100)]), 11, 49, 1100)
    (cz1,) = _run(m)
    assert cz1.status is CZStatus.ACTIVE


# --- after 15:15 ---------------------------------------------------------------

def test_break_after_last_hour_candle_is_captured():
    m = _hours([(1109, 1100), (1107, 1101), (1106, 1102),
                (1106, 1102), (1106, 1102), (1106, 1102)])
    m.append(minute_candle(S, 15, 20, 1110, 1112, 1110, 1111))   # closes 15:21
    (cz1,) = _run(m)
    assert cz1.status is CZStatus.BREAKOUT
    assert _hm(cz1.breakout_time) == "15:21"


def test_zone_formed_on_sixth_candle_can_break_down_after_1515():
    # 2nd..5th widen (rolling base), 6th inside 5th -> CZ1 forms at 15:15.
    m = _hours([(1109, 1100), (1112, 1099), (1115, 1098),
                (1118, 1097), (1121, 1096), (1119, 1098)])
    m.append(minute_candle(S, 15, 25, 1095, 1095, 1094, 1094))   # closes 15:26
    (cz1,) = _run(m)
    assert _hm(cz1.formation_time) == "15:15"
    assert cz1.status is CZStatus.BREAKDOWN
    assert _hm(cz1.breakout_time) == "15:26"


def test_no_tail_scan_before_last_hour_closes():
    # Book stops at 14:40: the tail window must not run early.
    m = _hours([(1109, 1100), (1107, 1101), (1106, 1102), (1106, 1102), (1106, 1102)])
    (cz1,) = _run(m)
    assert cz1.status is CZStatus.ACTIVE


# --- spec cases ----------------------------------------------------------------

def test_spec_case2_continue_then_breakout_1230():
    m = _put(_hours([(1109, 1100), (1107, 1101), (1106, 1102), (1112, 1101)]), 12, 29, 1110)
    (cz1,) = _run(m)
    assert _hm(cz1.formation_time) == "11:15"
    assert _hm(cz1.last_seen_time) == "12:15"
    assert _hm(cz1.breakout_time) == "12:30"


def test_spec_case3_breakout_candle_becomes_cz2_base():
    m = _hours([(1109, 1100), (1107, 1101)])
    for mm in range(15, 43):
        m.append(minute_candle(S, 11, mm, 1104, 1105, 1103, 1104))
    m.append(minute_candle(S, 11, 43, 1105, 1110, 1105, 1110))          # BO closes 11:44
    for mm in range(44, 60):
        m.append(minute_candle(S, 11, mm, 1115, 1125 if mm == 50 else 1118, 1108, 1115))
    for mm in range(0, 15):
        m.append(minute_candle(S, 12, mm, 1115, 1118, 1108, 1115))
    m += fill_hour(S, 12, 15, 13, 15, high=1123, low=1112, open_=1115, close=1118)  # inside
    for mm in range(15, 18):
        m.append(minute_candle(S, 13, mm, 1118, 1120, 1116, 1118))
    m.append(minute_candle(S, 13, 18, 1120, 1127, 1120, 1126))          # BO closes 13:19
    cz1, cz2 = _run(m)
    assert cz1.status is CZStatus.BREAKOUT and _hm(cz1.breakout_time) == "11:44"
    assert (cz2.base_high, cz2.base_low) == (1125, 1103)
    assert _hm(cz2.formation_time) == "13:15"
    assert cz2.status is CZStatus.BREAKOUT and _hm(cz2.breakout_time) == "13:19"


def test_case3_after_breakdown_breakdown_candle_is_new_base():
    # Bearish PDF Case 3: CZ1 breaks down in the 3rd hour; 4th inside 3rd -> CZ2.
    m = _hours([(1205, 1165), (1200, 1170)])
    for mm in range(15, 60):
        m.append(minute_candle(S, 11, mm, 1166, 1168, 1166, 1167))
    for mm in range(0, 15):
        m.append(minute_candle(S, 12, mm, 1150, 1155, 1140 if mm == 5 else 1145, 1150))
    m += fill_hour(S, 12, 15, 13, 15, high=1160, low=1144, open_=1150, close=1150)
    cz1, cz2 = _run(m)
    assert cz1.status is CZStatus.BREAKDOWN and _hm(cz1.breakout_time) == "12:01"
    assert (cz2.base_high, cz2.base_low) == (1168, 1140)
    assert cz2.status is CZStatus.ACTIVE and _hm(cz2.formation_time) == "13:15"


def test_spec_case4_rolling_base():
    m = _hours([(1106, 1100), (1107, 1101), (1111, 1105), (1110, 1107)])
    (cz1,) = _run(m)
    assert cz1.cz_number == 1
    assert (cz1.base_high, cz1.base_low) == (1111, 1105)
    assert _hm(cz1.formation_time) == "13:15"


# --- same_cz_zone ----------------------------------------------------------------

def _ev(num=1, hi=1109.0, lo=1100.0, status=CZStatus.ACTIVE, sym="X"):
    t = datetime(2026, 6, 29, 11, 15)
    return CZEvent(symbol=sym, sector="S", cz_number=num, base_high=hi, base_low=lo,
                   cz_range=0.8, formation_time=t, last_seen_time=t, status=status,
                   signal=CZSignal.FORMATION)


def test_same_cz_zone():
    assert same_cz_zone(_ev(), _ev())
    assert not same_cz_zone(_ev(), _ev(hi=1110))
    assert not same_cz_zone(_ev(), _ev(num=2))
    assert not same_cz_zone(_ev(), _ev(sym="Y"))


# --- orchestrator ------------------------------------------------------------------

@pytest.fixture
def today(monkeypatch):
    """Build candles on TODAY's date: run_cz keeps only today's events."""
    from app.core.timeframes import IST
    now = datetime.now(IST)
    monkeypatch.setattr(cf, "DAY", datetime(now.year, now.month, now.day))
    return now


def _ticks(symbol, minutes):
    """The same candles, but built from our own ticks instead of the broker's."""
    book = SymbolCandleBook(symbol)
    for c in minutes:
        book.add_minute(c, live=True)
    return book


def _orch(symbol, minutes, sector="PHARMA"):
    orch = Orchestrator()
    orch.instruments = [Instrument(symbol=symbol, token="1", sector=sector, is_nifty=True)]
    orch.books = {symbol: book_from_minutes(symbol, minutes)}
    return orch


def test_orchestrator_ignores_sector_direction(today):
    m = _hours([(1109, 1100), (1107, 1101), (1112, 1102)], symbol="ABC")
    m = _put(m, 11, 40, 1110, symbol="ABC")
    results = []
    for bearish in (False, True):
        orch = _orch("ABC", m)
        orch._sector_is_bearish = {"PHARMA": bearish}
        orch.run_cz()
        (e,) = orch.state.cz_events["ABC"]
        results.append((e.status, _hm(e.breakout_time)))
    assert results[0] == results[1] == (CZStatus.BREAKOUT, "11:41")


def test_sticky_break_kept_only_for_same_zone(today):
    from app.core.timeframes import IST
    m = _hours([(1109, 1100), (1107, 1101), (1106, 1102)], symbol="ABC")   # CZ1 ACTIVE
    t = IST.localize(datetime(today.year, today.month, today.day, 11, 15))

    def prior(hi):
        return CZEvent(symbol="ABC", sector="PHARMA", cz_number=1, base_high=hi,
                       base_low=1100, cz_range=0.8, formation_time=t, last_seen_time=t,
                       breakout_time=t.replace(minute=30), status=CZStatus.BREAKOUT,
                       signal=CZSignal.BREAKOUT)

    # Same zone recorded as broken earlier -> stays broken.
    orch = _orch("ABC", m)
    orch.books = {"ABC": _ticks("ABC", m)}
    orch.state.cz_events = {"ABC": [prior(1109)]}
    orch.run_cz()
    assert orch.state.cz_events["ABC"][0].status is CZStatus.BREAKOUT

    # ... unless the broker's own candle of that minute closed inside the zone.
    orch.books["ABC"].add_minute(next(c for c in m if (c.start.hour, c.start.minute) == (11, 29)))
    orch.run_cz()
    assert orch.state.cz_events["ABC"][0].status is CZStatus.ACTIVE
    assert ("ABC", 1) in orch.cz_corrections        # the stored row follows

    # Different base (stale zone) -> NOT pasted on; engine verdict stands.
    orch = _orch("ABC", m)
    orch.state.cz_events = {"ABC": [prior(1150)]}
    orch.run_cz()
    assert orch.state.cz_events["ABC"][0].status is CZStatus.ACTIVE


def test_engine_break_wins_over_prior_break(today):
    from app.core.timeframes import IST
    m = _put(_hours([(1109, 1100), (1107, 1101), (1105, 1095)], symbol="ABC"),
             11, 40, 1099, symbol="ABC")
    t = IST.localize(datetime(today.year, today.month, today.day, 11, 15))
    stale = CZEvent(symbol="ABC", sector="PHARMA", cz_number=1, base_high=1109, base_low=1100,
                    cz_range=0.8, formation_time=t, last_seen_time=t,
                    breakout_time=t.replace(minute=50), status=CZStatus.BREAKOUT,
                    signal=CZSignal.BREAKOUT)
    orch = _orch("ABC", m)
    orch.state.cz_events = {"ABC": [stale]}
    orch.run_cz()
    (e,) = orch.state.cz_events["ABC"]
    assert e.status is CZStatus.BREAKDOWN and _hm(e.breakout_time) == "11:41"


# --- close calls & base candle -----------------------------------------------

from app.engine.cz_engine import has_cz_close_call  # noqa: E402


def test_close_call_when_hour_low_is_next_to_base_low():
    # AUBANK-like: 1st 977.70/948.00, 2nd low 948.40 (0.04% away) -> close call.
    m = _hours([(977.7, 948.0), (955.0, 948.4), (954.0, 950.0)])
    assert has_cz_close_call(S, "BANK", _ticks(S, m))
    assert not has_cz_close_call(S, "BANK", book_from_minutes(S, m))   # broker candles: settled


def test_no_close_call_when_decisions_are_clear():
    m = _hours([(1109, 1100), (1105, 1103), (1106, 1102.5)])
    assert not has_cz_close_call(S, "FMCG", _ticks(S, m))


def test_close_call_when_breaking_close_barely_past_edge():
    m = _put(_hours([(1109, 1100), (1105, 1103), (1110, 1102.5)]), 11, 40, 1109.5)
    assert has_cz_close_call(S, "FMCG", _ticks(S, m))
    assert not has_cz_close_call(S, "FMCG", book_from_minutes(S, m))
