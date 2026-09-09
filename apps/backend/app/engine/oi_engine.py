"""Open Interest (OI) buildup analysis.

For each F&O stock we combine the FUTURES open-interest change with the price
change to classify the day's positioning, then aggregate per sector.

Buildup matrix (the standard interpretation):

    price up   + OI up    -> LONG_BUILDUP     (fresh longs, bullish)
    price down + OI up    -> SHORT_BUILDUP    (fresh shorts, bearish)
    price up   + OI down  -> SHORT_COVERING   (shorts exiting, bullish)
    price down + OI down  -> LONG_UNWINDING   (longs exiting, bearish)

Pure functions so the classification is unit-testable; the data fetch lives in
the Angel adapter.
"""
from __future__ import annotations

from enum import Enum

from pydantic import BaseModel


class Buildup(str, Enum):
    LONG_BUILDUP = "LONG_BUILDUP"
    SHORT_BUILDUP = "SHORT_BUILDUP"
    SHORT_COVERING = "SHORT_COVERING"
    LONG_UNWINDING = "LONG_UNWINDING"
    NEUTRAL = "NEUTRAL"           # no meaningful change in price or OI


# Bullish vs bearish grouping, for sector sentiment roll-ups.
BULLISH_BUILDUPS = {Buildup.LONG_BUILDUP, Buildup.SHORT_COVERING}
BEARISH_BUILDUPS = {Buildup.SHORT_BUILDUP, Buildup.LONG_UNWINDING}


def classify_buildup(price_change: float, oi_change: float, eps: float = 1e-9) -> Buildup:
    """Classify OI buildup from price change and OI change.

    `eps` guards against treating ~0 moves as directional (avoids noise on a
    flat stock). Either leg being ~0 -> NEUTRAL.
    """
    if abs(price_change) <= eps or abs(oi_change) <= eps:
        return Buildup.NEUTRAL
    price_up = price_change > 0
    oi_up = oi_change > 0
    if price_up and oi_up:
        return Buildup.LONG_BUILDUP
    if not price_up and oi_up:
        return Buildup.SHORT_BUILDUP
    if price_up and not oi_up:
        return Buildup.SHORT_COVERING
    return Buildup.LONG_UNWINDING


class StockOI(BaseModel):
    symbol: str
    sector: str
    ltp: float
    price_change: float           # absolute price change (netChange)
    price_change_pct: float
    oi: float                     # current open interest
    prev_oi: float                # baseline (prev day close OI), 0 if unknown
    oi_change: float              # oi - prev_oi
    oi_change_pct: float
    buildup: Buildup


def build_stock_oi(
    symbol: str,
    sector: str,
    ltp: float,
    price_change: float,
    price_change_pct: float,
    oi: float,
    prev_oi: float,
) -> StockOI:
    oi_change = oi - prev_oi if prev_oi else 0.0
    oi_change_pct = (oi_change / prev_oi * 100.0) if prev_oi else 0.0
    # When we have no prior-day OI baseline yet, fall back to NEUTRAL so we
    # never show a misleading buildup off a zero baseline.
    buildup = (
        classify_buildup(price_change, oi_change) if prev_oi else Buildup.NEUTRAL
    )
    return StockOI(
        symbol=symbol, sector=sector, ltp=ltp,
        price_change=round(price_change, 2),
        price_change_pct=round(price_change_pct, 2),
        oi=oi, prev_oi=prev_oi,
        oi_change=oi_change,
        oi_change_pct=round(oi_change_pct, 2),
        buildup=buildup,
    )


class SectorOI(BaseModel):
    sector: str
    total_oi: float
    total_oi_change: float
    oi_change_pct: float
    bullish_count: int            # stocks in long-buildup / short-covering
    bearish_count: int            # stocks in short-buildup / long-unwinding
    neutral_count: int
    dominant_buildup: Buildup     # the most common non-neutral buildup
    stock_count: int


def aggregate_sector_oi(sector: str, stocks: list[StockOI]) -> SectorOI:
    """Roll up per-stock OI into a sector-level sentiment view."""
    total_oi = sum(s.oi for s in stocks)
    total_prev = sum(s.prev_oi for s in stocks)
    total_change = total_oi - total_prev if total_prev else 0.0
    change_pct = (total_change / total_prev * 100.0) if total_prev else 0.0

    counts: dict[Buildup, int] = {}
    bullish = bearish = neutral = 0
    for s in stocks:
        counts[s.buildup] = counts.get(s.buildup, 0) + 1
        if s.buildup in BULLISH_BUILDUPS:
            bullish += 1
        elif s.buildup in BEARISH_BUILDUPS:
            bearish += 1
        else:
            neutral += 1

    non_neutral = {b: c for b, c in counts.items() if b is not Buildup.NEUTRAL}
    dominant = max(non_neutral, key=non_neutral.get) if non_neutral else Buildup.NEUTRAL

    return SectorOI(
        sector=sector,
        total_oi=total_oi,
        total_oi_change=total_change,
        oi_change_pct=round(change_pct, 2),
        bullish_count=bullish,
        bearish_count=bearish,
        neutral_count=neutral,
        dominant_buildup=dominant,
        stock_count=len(stocks),
    )
