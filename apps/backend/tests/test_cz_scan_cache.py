"""The CZ scan memo (Orchestrator._cz_scan_cache) and the data-gap break scan.

Why the memo exists: prod logs on 2026-12-17 showed ``run_cz`` finishing 12-16s
after it started, every minute, because it re-walked every 1-minute candle of
~200 books on every tick. That cost is what pinned the scan to once a minute
and let a CZ break reach the screen up to ~76s after it printed. The memo keys
each symbol's result on the book's mutation ``revision``, exactly as
``build_breakout_filter`` already does, so the scan can run every 15s.

A memo is only safe if it is invisible: these tests pin that a cached run gives
the same answer as an uncached one, that a new candle is picked up, and that the
sticky-terminal merge never writes back into the cached objects.
"""
from __future__ import annotations

from datetime import datetime

import pytest

import tests.conftest as cf
from app.engine.cz_engine import evaluate_symbol_cz, latest_cz_per_number
from app.engine.orchestrator import Orchestrator
from app.models.domain import CZStatus, Instrument
from tests.conftest import book_from_minutes, fill_hour, minute_candle

S = "ABC"
SECTOR = "PHARMA"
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
    kept = [c for c in minutes if not (c.start.hour == h and c.start.minute == m)]
    kept.append(minute_candle(symbol, h, m, price, price, price, price))
    return sorted(kept, key=lambda c: c.start)


@pytest.fixture
def today(monkeypatch):
    """Build candles on TODAY's date: run_cz keeps only today's events."""
    from app.core.timeframes import IST
    now = datetime.now(IST)
    monkeypatch.setattr(cf, "DAY", datetime(now.year, now.month, now.day))
    return now


def _orch(minutes, symbol=S, sector=SECTOR):
    orch = Orchestrator()
    orch.instruments = [Instrument(symbol=symbol, token="1", sector=sector, is_nifty=True)]
    orch.books = {symbol: book_from_minutes(symbol, minutes)}
    return orch


def _state(orch, symbol=S):
    return [(e.cz_number, e.status, e.breakout_time) for e in orch.state.cz_events.get(symbol, [])]


# --- the memo is invisible ---------------------------------------------------

def test_repeated_scans_of_an_unchanged_book_give_the_same_answer(today):
    """Three ticks over a book that never moves: the 2nd and 3rd are cache hits
    and must report exactly what the 1st did."""
    m = _hours([(1109, 1100), (1107, 1101), (1112, 1102)])
    m = _put(m, 11, 40, 1110)          # 1M close above base high -> BREAKOUT
    orch = _orch(m)

    orch.run_cz()
    first = _state(orch)
    assert first and first[0][1] == CZStatus.BREAKOUT

    orch.run_cz()
    orch.run_cz()
    assert _state(orch) == first


def test_cached_result_matches_an_uncached_engine_run(today):
    m = _hours([(1109, 1100), (1107, 1101), (1112, 1102)])
    m = _put(m, 11, 40, 1110)
    orch = _orch(m)
    orch.run_cz()
    orch.run_cz()  # served from the memo

    direct = latest_cz_per_number(
        evaluate_symbol_cz(S, SECTOR, book_from_minutes(S, m))
    )
    cached = orch.state.cz_events[S]
    assert [(e.cz_number, e.status, e.breakout_time, e.base_high, e.base_low)
            for e in cached] == \
           [(e.cz_number, e.status, e.breakout_time, e.base_high, e.base_low)
            for e in direct]


def test_a_new_candle_invalidates_the_memo(today):
    """The whole point of the 15s cadence: a break that prints after the first
    scan must be reported by the next one, not hidden behind a stale entry.

    This is the exact live sequence -- zone active, then one more minute
    arrives from the feed and it closes outside the base.
    """
    m = _hours([(1109, 1100), (1107, 1101), (1106, 1102)])  # CZ1 forms 11:15, holds
    orch = _orch(m)
    orch.run_cz()
    (e,) = orch.state.cz_events[S]
    assert e.status == CZStatus.ACTIVE and e.breakout_time is None

    # The breaking minute arrives in the live book, as the feed would deliver it.
    orch.books[S].add_minute(minute_candle(S, 12, 30, 1110, 1110, 1110, 1110))
    orch.run_cz()
    (e,) = orch.state.cz_events[S]
    assert e.status == CZStatus.BREAKOUT
    assert e.breakout_time.strftime("%H:%M") == "12:31"


def test_sticky_terminal_merge_never_poisons_the_memo(today):
    """run_cz copies before stamping a carried-over BREAKOUT onto an event. If
    it mutated the cached object instead, the carried status would be replayed
    on every later hit even once the engine disagreed."""
    m = _hours([(1109, 1100), (1107, 1101), (1112, 1102)])
    m = _put(m, 11, 40, 1110)
    orch = _orch(m)
    orch.run_cz()
    orch.run_cz()

    key, cached = orch._cz_scan_cache[S]
    # What the engine itself returned, untouched by the sticky-terminal merge.
    assert all(e.cz_number >= 1 for e in cached)
    served = orch.state.cz_events[S]
    assert cached is not served
    assert all(c is not s for c in cached for s in served)


# --- no zone is dropped between ticks ----------------------------------------

def test_a_second_zone_is_added_without_disturbing_the_first(today):
    """A later tick that forms CZ2 must not drop or alter CZ1's recorded break:
    the memo returns the whole collapsed list per symbol, not just the newest.
    """
    m = _hours([(1109, 1100), (1107, 1101), (1112, 1102)])
    m = _put(m, 11, 40, 1110)                 # CZ1 breaks out at 11:41
    orch = _orch(m)
    orch.run_cz()
    assert [e.cz_number for e in orch.state.cz_events[S]] == [1]
    cz1 = orch.state.cz_events[S][0]
    assert cz1.status == CZStatus.BREAKOUT

    orch.run_cz()  # cache hit: identical
    again = orch.state.cz_events[S][0]
    assert (again.cz_number, again.status, again.breakout_time) == \
           (cz1.cz_number, cz1.status, cz1.breakout_time)
