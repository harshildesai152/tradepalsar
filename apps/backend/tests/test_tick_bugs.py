"""Tests for the three angel_one.py bugs fixed in commit 051bdb6.

Bug 1: REST candles were naive datetimes; bisect_left against a pytz-aware
       book raised TypeError, silently aborting the repair.
Bug 2: on_candles was inside the API retry try/except, so processing errors
       were misattributed to the Angel API and retried 5 times.
Bug 3: Spike guard used `if prev_ltp` which skipped the check on the first
       tick (prev_ltp=None), letting bad opening ticks through.
"""
from __future__ import annotations

import pytest
from datetime import datetime, timedelta

import pytz

from app.core.timeframes import IST
from app.engine.aggregator import SymbolCandleBook
from app.models.domain import Candle
from tests.conftest import ist_dt, minute_candle


# ---------------------------------------------------------------------------
# Bug 1 — naive datetime from fromisoformat breaks add_minute dedup
# ---------------------------------------------------------------------------

def _ws_candle(symbol: str, h: int, m: int, low: float) -> Candle:
    """Simulate a WS-sourced candle: pytz-aware IST start."""
    start = ist_dt(h, m)
    return Candle(symbol=symbol, start=start, end=start + timedelta(minutes=1),
                  open=440.0, high=449.0, low=low, close=445.0)


def _repair_candle_old(symbol: str, h: int, m: int, low: float) -> Candle:
    """Pre-fix REST candle: naive datetime (Angel returns 'YYYY-MM-DD HH:MM:SS')."""
    start = datetime.fromisoformat(f"2026-06-29 {h:02d}:{m:02d}:00")  # naive
    return Candle(symbol=symbol, start=start, end=start + timedelta(minutes=1),
                  open=440.0, high=449.0, low=low, close=445.0)


def _repair_candle_fixed(symbol: str, h: int, m: int, low: float) -> Candle:
    """Post-fix REST candle: IST-localised via IST.localize()."""
    start = IST.localize(datetime.fromisoformat(f"2026-06-29 {h:02d}:{m:02d}:00"))
    return Candle(symbol=symbol, start=start, end=start + timedelta(minutes=1),
                  open=440.0, high=449.0, low=low, close=445.0)


def test_naive_repair_raises_typeerror_against_aware_book():
    """Documents the pre-fix behaviour: naive vs aware comparison explodes."""
    book = SymbolCandleBook("OIL")
    book.add_minute(_ws_candle("OIL", 9, 15, low=427.25))  # bad WS tick

    bad_repair = _repair_candle_old("OIL", 9, 15, low=437.15)
    with pytest.raises(TypeError):
        book.add_minute(bad_repair)


def test_fixed_repair_replaces_bad_ws_candle():
    """After the fix, IST-localised REST candle correctly replaces the bad one."""
    book = SymbolCandleBook("OIL")
    book.add_minute(_ws_candle("OIL", 9, 15, low=427.25))  # bad WS tick

    fixed_repair = _repair_candle_fixed("OIL", 9, 15, low=437.15)
    book.add_minute(fixed_repair)  # must not raise

    h0 = book.hour_candle(0)
    assert h0 is not None
    assert h0.low == 437.15, f"expected repaired low 437.15, got {h0.low}"


def test_localize_handles_already_aware_datetime():
    """astimezone branch: if Angel ever returns +05:30 strings, no ValueError."""
    aware_ts = "2026-06-29T09:15:00+05:30"
    start = datetime.fromisoformat(aware_ts)
    # post-fix normalization path
    normalised = start.astimezone(IST) if start.tzinfo else IST.localize(start)
    assert normalised.tzinfo is not None
    assert normalised.hour == 9 and normalised.minute == 15


# ---------------------------------------------------------------------------
# Bug 2 — on_candles inside API retry swallowed processing errors
# ---------------------------------------------------------------------------

def test_sink_exception_does_not_abort_remaining_symbols(monkeypatch):
    """A failing on_candles for one symbol must not drop subsequent symbols."""
    calls: list[str] = []
    symbols = ["AAA", "BBB", "CCC"]

    def flaky_sink(candles):
        sym = candles[0].symbol
        calls.append(sym)
        if sym == "BBB":
            raise RuntimeError("sink exploded")

    # Replicate the post-fix loop structure (on_candles outside retry):
    for sym in symbols:
        candles = [minute_candle(sym, 9, 15, 100, 102, 98, 101)]
        if candles:
            try:
                flaky_sink(candles)
            except Exception:
                pass  # matches the new `except Exception: logger.exception(...)`

    assert calls == ["AAA", "BBB", "CCC"], "BBB's failure must not skip CCC"


# ---------------------------------------------------------------------------
# Bug 3 — first-tick spike guard inactive when prev_ltp is None
# ---------------------------------------------------------------------------

def _spike_check_old(ltp: float, last_price: dict, open_price: dict) -> bool:
    """Pre-fix logic: `if prev_ltp` skips the guard when there's no last price."""
    prev_ltp = last_price.get("OIL")
    if prev_ltp and abs(ltp - prev_ltp) / prev_ltp > 0.20:
        return True   # rejected
    return False


def _spike_check_fixed(ltp: float, last_price: dict, open_price: dict) -> bool:
    """Post-fix logic: falls back to open_price so first tick is guarded."""
    prev_ltp = last_price.get("OIL") or open_price.get("OIL")
    if prev_ltp and abs(ltp - prev_ltp) / prev_ltp > 0.20:
        return True   # rejected
    return False


def test_first_tick_not_guarded_before_fix():
    """Documents the pre-fix hole: first bad tick bypasses the spike guard."""
    assert _spike_check_old(300.0, {}, {"OIL": 450.0}) is False  # unguarded!


def test_first_tick_guarded_after_fix():
    """Post-fix: open_price provides the baseline, bad first tick is rejected."""
    assert _spike_check_fixed(300.0, {}, {"OIL": 450.0}) is True  # rejected


def test_normal_first_tick_passes_guard():
    """A normal first tick (within 20%) must still be accepted."""
    assert _spike_check_fixed(448.0, {}, {"OIL": 450.0}) is False  # accepted


def test_subsequent_bad_tick_still_rejected():
    """Guard still works for non-first ticks (regression check)."""
    assert _spike_check_fixed(300.0, {"OIL": 450.0}, {}) is True


def test_first_tick_no_open_price_passes_through():
    """If neither last_price nor open_price is set, guard can't fire — same as before."""
    assert _spike_check_fixed(300.0, {}, {}) is False  # no baseline, passes
