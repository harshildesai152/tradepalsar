"""Part 3 -- 1H Breakout Filter (independent subsystem).

This engine is completely separate from the CZ engine (Part 4). It watches the
first-hour zone (09:15-10:15) and records when a stock's 1-minute candle closes
above that zone's HIGH.

Rules (Part 3):
  - 1H Zone = high/low of 09:15-10:15.
  - Breakout = any 1-MINUTE candle CLOSE > 1H zone HIGH, any time AFTER 10:15.
    No upper cutoff -- a break at 11:30 or 14:00 still counts.
  - Direction is always UP (close > zone high), regardless of sector strength.
  - Ranking is by BREAKOUT TIME (earliest = rank 1). 1H SP is shown only as
    reference and does NOT affect the order.
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from app.core.timeframes import BREAKOUT_WINDOW_START
from app.engine.aggregator import SymbolCandleBook
from app.engine.sp_math import directional_sp


class BreakoutEntry(BaseModel):
    symbol: str
    sector: str
    one_hour_sp: float
    one_hour_high: float
    one_hour_low: float
    breakout_price: float
    breakout_time: datetime
    current_price: float
    rank: int | None = None


def detect_breakout(
    symbol: str,
    sector: str,
    book: SymbolCandleBook,
    sector_is_bearish: bool,
) -> BreakoutEntry | None:
    """Return a BreakoutEntry if this stock closed above its 1H zone high.

    Scans the 1-minute candles for the FIRST close above the zone HIGH any time
    after 10:15 (no upper cutoff). Direction is always UP regardless of sector;
    `sector_is_bearish` only picks the reference 1H SP value.
    Returns None if no qualifying break occurs.
    """
    zone = book.hour_candle(0)  # 09:15-10:15
    if zone is None:
        return None

    one_hour_sp = directional_sp(zone.high, zone.low, zone.close, sector_is_bearish)

    for minute in book.minutes_after(BREAKOUT_WINDOW_START):
        if minute.close > zone.high:
            return BreakoutEntry(
                symbol=symbol,
                sector=sector,
                one_hour_sp=one_hour_sp,
                one_hour_high=zone.high,
                one_hour_low=zone.low,
                breakout_price=minute.close,
                breakout_time=minute.end,
                current_price=book.last_price,
            )
    return None


def rank_breakouts(entries: list[BreakoutEntry]) -> list[BreakoutEntry]:
    """Rank by breakout time ascending (earliest = rank 1). SP is NOT used."""
    ordered = sorted(entries, key=lambda e: e.breakout_time)
    ranked: list[BreakoutEntry] = []
    for i, e in enumerate(ordered):
        copy = e.model_copy()
        copy.rank = i + 1
        ranked.append(copy)
    return ranked


def build_breakout_filter(
    instruments_with_sector_dir: list[tuple[str, str, bool]],  # (symbol, sector, is_bearish)
    books: dict[str, SymbolCandleBook],
) -> list[BreakoutEntry]:
    """Scan all tracked stocks and return the ranked Breakout Filter section."""
    entries: list[BreakoutEntry] = []
    for symbol, sector, is_bearish in instruments_with_sector_dir:
        book = books.get(symbol)
        if book is None:
            continue
        entry = detect_breakout(symbol, sector, book, is_bearish)
        if entry is not None:
            entries.append(entry)
    return rank_breakouts(entries)
