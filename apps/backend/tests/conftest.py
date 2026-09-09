"""Shared test helpers for building synthetic candle books."""
from __future__ import annotations

from datetime import datetime, timedelta

from app.core.timeframes import IST
from app.engine.aggregator import SymbolCandleBook
from app.models.domain import Candle

# A fixed trading day (2026-06-29) so tests are deterministic.
DAY = datetime(2026, 6, 29)


def ist_dt(h: int, m: int) -> datetime:
    return IST.localize(DAY.replace(hour=h, minute=m))


def minute_candle(symbol: str, h: int, m: int, o: float, hi: float, lo: float, c: float) -> Candle:
    start = ist_dt(h, m)
    return Candle(
        symbol=symbol, start=start, end=start + timedelta(minutes=1),
        open=o, high=hi, low=lo, close=c, volume=1.0,
    )


def book_from_minutes(symbol: str, minutes: list[Candle]) -> SymbolCandleBook:
    book = SymbolCandleBook(symbol)
    for c in minutes:
        book.add_minute(c)
    return book


def fill_hour(
    symbol: str, start_h: int, start_m: int, end_h: int, end_m: int,
    high: float, low: float, open_: float, close: float,
) -> list[Candle]:
    """Generate 1-min candles spanning an hour bucket so the folded hour candle
    has exactly the requested O/H/L/C. The high lands in the 2nd minute, the low
    in the 3rd, open on the 1st, close on the last.
    """
    out: list[Candle] = []
    cur = ist_dt(start_h, start_m)
    end = ist_dt(end_h, end_m)
    minutes = []
    while cur < end:
        minutes.append((cur.hour, cur.minute))
        cur += timedelta(minutes=1)

    n = len(minutes)
    mid = open_  # filler price inside [low, high]
    for i, (h, m) in enumerate(minutes):
        if i == 0:
            out.append(minute_candle(symbol, h, m, open_, open_, open_, open_))
        elif i == 1:
            out.append(minute_candle(symbol, h, m, mid, high, mid, mid))
        elif i == 2:
            out.append(minute_candle(symbol, h, m, mid, mid, low, mid))
        elif i == n - 1:
            out.append(minute_candle(symbol, h, m, mid, mid, mid, close))
        else:
            out.append(minute_candle(symbol, h, m, mid, mid, mid, mid))
    return out
