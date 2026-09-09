"""Verify cumulative SP candles and hour-candle bucketing."""

from app.core.timeframes import Timeframe
from app.engine.aggregator import aggregate_timeframe
from tests.conftest import book_from_minutes, fill_hour, minute_candle


def test_first_5m_is_cumulative_from_open():
    # 09:15-09:20 = 5 one-minute candles. high 1010, low 990, last close 1005.
    minutes = [
        minute_candle("MCX", 9, 15, 1000, 1002, 998, 1001),
        minute_candle("MCX", 9, 16, 1001, 1006, 1000, 1004),
        minute_candle("MCX", 9, 17, 1004, 1010, 1003, 1008),  # high 1010
        minute_candle("MCX", 9, 18, 1008, 1009, 990, 1002),  # low 990
        minute_candle("MCX", 9, 19, 1002, 1007, 1001, 1005),  # close 1005
    ]
    book = book_from_minutes("MCX", minutes)
    c5 = book.first_candle(Timeframe.M5)
    assert c5 is not None
    assert c5.high == 1010
    assert c5.low == 990
    assert c5.close == 1005


def test_first_10m_extends_from_open_not_from_5m():
    minutes = [minute_candle("MCX", 9, 15 + i, 1000, 1000, 1000, 1000) for i in range(10)]
    # Inject an extreme in minute 7 (09:22) which is only in the 10M window.
    minutes[7] = minute_candle("MCX", 9, 22, 1000, 1020, 1000, 1010)
    book = book_from_minutes("MCX", minutes)
    c10 = book.first_candle(Timeframe.M10)
    assert c10 is not None
    assert c10.high == 1020  # captured because 10M spans 09:15-09:25


def test_hour_candle_zero_is_first_hour():
    minutes = fill_hour("OFSS", 9, 15, 10, 15, high=10630, low=10410, open_=10520, close=10570)
    book = book_from_minutes("OFSS", minutes)
    h0 = book.hour_candle(0)
    assert h0 is not None
    assert h0.high == 10630
    assert h0.low == 10410
    assert h0.close == 10570


def test_aggregate_timeframe_buckets_5m_from_open():
    minutes = [
        minute_candle("MCX", 9, 15 + i, 1000, 1000 + i, 990 + i, 1000 + i) for i in range(10)
    ]
    agg = aggregate_timeframe(minutes, 5)
    assert len(agg) == 2
    assert agg[0].start.hour == 9 and agg[0].start.minute == 15
    assert agg[1].start.hour == 9 and agg[1].start.minute == 20
    # First bucket: 09:15-09:20 -> open of first, close of last, merged volume.
    assert agg[0].open == 1000
    assert agg[0].close == 1004
    assert agg[0].volume == 5.0
    assert agg[1].close == 1009


def test_aggregate_timeframe_1m_passthrough():
    minutes = [minute_candle("MCX", 9, 15 + i, 1000, 1000, 1000, 1000) for i in range(3)]
    agg = aggregate_timeframe(minutes, 1)
    assert len(agg) == 3  # unchanged


def test_aggregate_timeframe_skips_gaps():
    minutes = [
        minute_candle("MCX", 9, 15, 1000, 1000, 1000, 1000),
        minute_candle("MCX", 9, 20, 1004, 1004, 1004, 1004),  # 09:16-09:19 missing
    ]
    agg = aggregate_timeframe(minutes, 5)
    assert len(agg) == 2  # each present minute starts its own bucket
