"""Live-feed pieces of one minute MERGE; broker (getCandleData) candles REPLACE.

Regression for 2026-12-09: on Render's 0.1 CPU the idle flusher closed a
minute while that minute's last ticks were still queued; those ticks formed a
second, partial candle that REPLACED the full one. The minute lost its real
high and close == high, so 10M / 15M SP read 100 (GAIL 09:20-09:25 stored
201.87/201.87 vs Angel's 202.00 high, 201.77 close).
"""

from datetime import datetime, timedelta
from types import SimpleNamespace

from app.core.timeframes import IST, Timeframe
from app.data.angel_one import AngelOneDataSource
from app.engine.aggregator import SymbolCandleBook
from app.engine.orchestrator import Orchestrator
from app.engine.sp_math import directional_sp
from app.models.domain import Candle

DAY = datetime(2026, 12, 9)


def _c(h, m, o, hi, lo, c, vol=10.0, sym="GAIL"):
    start = IST.localize(DAY.replace(hour=h, minute=m))
    return Candle(symbol=sym, start=start, end=start + timedelta(minutes=1),
                  open=o, high=hi, low=lo, close=c, volume=vol)


# --- book ---------------------------------------------------------------------

def test_late_live_piece_merges_instead_of_replacing():
    book = SymbolCandleBook("GAIL")
    book.add_minute(_c(9, 24, 201.74, 202.00, 201.74, 201.95), live=True)   # first piece (most ticks)
    stored = book.add_minute(_c(9, 24, 201.80, 201.80, 201.77, 201.77, vol=2), live=True)  # late ticks
    assert (stored.open, stored.high, stored.low, stored.close, stored.volume) == (201.74, 202.00, 201.74, 201.77, 12.0)
    assert len(book._minutes) == 1


def test_broker_candle_replaces_and_later_live_pieces_are_ignored():
    book = SymbolCandleBook("GAIL")
    book.add_minute(_c(9, 24, 201.74, 201.87, 201.74, 201.87), live=True)
    exact = _c(9, 24, 201.74, 202.00, 201.74, 201.77)
    assert book.add_minute(exact, live=False) == exact            # reconcile wins
    assert book.add_minute(_c(9, 24, 201.9, 201.9, 201.9, 201.9), live=True) == exact  # late tick ignored


def test_late_piece_of_an_older_minute_merges_in_place():
    book = SymbolCandleBook("GAIL")
    book.add_minute(_c(9, 23, 201.43, 201.75, 201.30, 201.70), live=True)
    book.add_minute(_c(9, 24, 201.74, 202.00, 201.74, 201.77), live=True)
    book.add_minute(_c(9, 23, 201.72, 201.76, 201.72, 201.75, vol=1), live=True)  # late, older minute
    m23 = book._minutes[0]
    assert len(book._minutes) == 2 and (m23.high, m23.close) == (201.76, 201.75)


def test_default_add_minute_still_replaces_for_existing_callers():
    book = SymbolCandleBook("GAIL")
    book.add_minute(_c(9, 24, 1, 2, 0.5, 1.5))
    book.add_minute(_c(9, 24, 1, 3, 0.4, 2.0))
    assert book._minutes[0].high == 3 and len(book._minutes) == 1


# --- end to end: today's GAIL pattern no longer forces SP 100 ------------------

GAIL_1M = [  # Angel/Yahoo 1-minute OHLC, 2026-12-09 09:15-09:29
    (9, 15, 199.70, 201.25, 199.70, 201.25), (9, 16, 201.30, 201.70, 201.02, 201.67),
    (9, 17, 201.70, 201.84, 200.93, 200.93), (9, 18, 200.88, 200.88, 200.56, 200.68),
    (9, 19, 200.75, 200.75, 200.48, 200.56), (9, 20, 200.65, 200.74, 200.56, 200.62),
    (9, 21, 200.64, 201.00, 200.61, 201.00), (9, 22, 201.06, 201.44, 201.06, 201.42),
    (9, 23, 201.43, 201.75, 201.30, 201.75), (9, 24, 201.74, 202.00, 201.74, 201.77),
    (9, 25, 201.80, 202.10, 201.78, 201.78), (9, 26, 201.70, 201.87, 201.51, 201.75),
    (9, 27, 201.70, 201.75, 201.60, 201.67), (9, 28, 201.69, 202.35, 201.60, 202.35),
    (9, 29, 202.38, 202.50, 202.00, 202.00),
]


def _orch_with_split_last_minutes():
    """Feed GAIL like the live builder did: the minutes before 09:25 and 09:30
    arrive in two pieces -- the bulk first, then a late partial."""
    orch = Orchestrator.__new__(Orchestrator)
    orch.books, orch.last_prices = {}, {}
    orch.last_candle_at = orch.feed_source = None
    for h, m, o, hi, lo, c in GAIL_1M:
        if (h, m) in {(9, 24), (9, 29)}:
            orch.ingest_minute(_c(h, m, o, hi, lo, (o + c) / 2))          # bulk of the minute
            orch.ingest_minute(_c(h, m, c, c, c, c, vol=1))              # late ticks -> real close
        else:
            orch.ingest_minute(_c(h, m, o, hi, lo, c))
    return orch


def test_split_minutes_give_the_true_10m_and_15m_sp():
    book = _orch_with_split_last_minutes().books["GAIL"]
    for tf, last in [(Timeframe.M10, 10), (Timeframe.M15, 15)]:
        part = GAIL_1M[:last]
        hi, lo, cl = max(r[3] for r in part), min(r[4] for r in part), part[-1][5]
        fc = book.first_candle(tf)
        assert (fc.high, fc.low, fc.close) == (hi, lo, cl)
        assert directional_sp(fc.high, fc.low, fc.close, "bullish") == directional_sp(hi, lo, cl, "bullish") < 100


def test_reconcile_source_is_authoritative_websocket_is_live():
    orch = Orchestrator.__new__(Orchestrator)
    orch.books, orch.last_prices = {}, {}
    orch.last_candle_at = orch.feed_source = None
    orch.ingest_minute(_c(9, 24, 201.74, 201.87, 201.74, 201.87))
    exact = _c(9, 24, 201.74, 202.00, 201.74, 201.77)
    assert orch.ingest_minute(exact, source="reconcile") == exact
    assert orch.last_prices["GAIL"] == 201.77


# --- idle flusher waits a few seconds past the minute -------------------------

def test_idle_flush_waits_for_the_grace_period():
    src = object.__new__(AngelOneDataSource)
    import threading
    src._building_lock = threading.Lock()
    src._loop = None  # _flush_minute becomes a no-op
    start = IST.localize(DAY.replace(hour=9, minute=24))
    src._building = {"GAIL": {"start": start, "o": 1, "h": 1, "l": 1, "c": 1}}
    assert src.flush_stale_building(start + timedelta(seconds=63)) == 0   # 09:25:03: still within grace
    assert src.flush_stale_building(start + timedelta(seconds=66)) == 1   # 09:25:06: flushed
