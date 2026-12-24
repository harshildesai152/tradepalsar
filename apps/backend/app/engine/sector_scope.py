"""Part 1 -- Sector Scope: market direction, sector strength, ranked stocks.

Logic (from Part 1 docs):
  - Market direction = BULLISH if majority of tracked indices are positive,
    else BEARISH.
  - Sector strength % = average % change of all F&O stocks in that sector.
  - Bullish -> sectors sorted by strength DESC (top gainers first).
    Bearish -> sectors sorted by strength ASC (top losers first).
  - Inside a selected sector, stocks are sorted by % change:
    DESC for a positive (bullish) sector, ASC for a negative (bearish) one.
"""
from __future__ import annotations

from collections import defaultdict

from pydantic import BaseModel

from app.core.sector_map import UNASSIGNED
from app.models.domain import Instrument, MarketDirection


class SectorStrength(BaseModel):
    sector: str
    strength: float          # average % change of member stocks
    rank: int
    up_count: int = 0        # advancers (pct_change > 0)
    down_count: int = 0      # decliners (pct_change < 0)
    neutral_count: int = 0   # flat (pct_change == 0)
    stock_count: int = 0


class RankedStock(BaseModel):
    symbol: str
    sector: str
    pct_change: float
    last_price: float
    rank: int


def determine_market_direction(index_pct_changes: dict[str, float]) -> MarketDirection:
    """BULLISH if majority of indices are positive, else BEARISH.

    Ties (equal positives/negatives, or empty) default to BULLISH, matching the
    doc's "if majority indices are positive" phrasing as the primary case.
    """
    if not index_pct_changes:
        return MarketDirection.BULLISH
    positives = sum(1 for v in index_pct_changes.values() if v > 0)
    negatives = sum(1 for v in index_pct_changes.values() if v < 0)
    return MarketDirection.BEARISH if negatives > positives else MarketDirection.BULLISH


def compute_sector_strength(
    instruments: list[Instrument],
    pct_changes: dict[str, float],
    direction: MarketDirection,
) -> list[SectorStrength]:
    """Average member % change per sector + advancers/decliners, ranked."""
    buckets: dict[str, list[float]] = defaultdict(list)
    for inst in instruments:
        if inst.symbol in pct_changes and inst.sector != UNASSIGNED:
            buckets[inst.sector].append(pct_changes[inst.symbol])

    rows = []
    for sector, vals in buckets.items():
        if not vals:
            continue
        rows.append((
            sector,
            sum(vals) / len(vals),
            sum(1 for v in vals if v > 0),    # up
            sum(1 for v in vals if v < 0),    # down
            sum(1 for v in vals if v == 0),   # neutral
            len(vals),
        ))
    # Bullish: strongest (most positive) first. Bearish: weakest first.
    reverse = direction is MarketDirection.BULLISH
    rows.sort(key=lambda x: x[1], reverse=reverse)

    return [
        SectorStrength(
            sector=sector, strength=round(strength, 2), rank=i + 1,
            up_count=up, down_count=down, neutral_count=neut, stock_count=total,
        )
        for i, (sector, strength, up, down, neut, total) in enumerate(rows)
    ]


def rank_sector_stocks(
    sector: str,
    instruments: list[Instrument],
    pct_changes: dict[str, float],
    last_prices: dict[str, float],
    sector_is_bearish: bool,
) -> list[RankedStock]:
    """Stocks within one sector, ranked by % change.

    Positive sector -> highest gainer at the top (DESC).
    Negative sector -> highest loser at the top (ASC, most negative first).
    """
    members = [
        inst for inst in instruments
        if inst.sector == sector and inst.symbol in pct_changes
    ]
    members.sort(
        key=lambda inst: pct_changes[inst.symbol],
        reverse=not sector_is_bearish,
    )
    return [
        RankedStock(
            symbol=inst.symbol,
            sector=sector,
            pct_change=round(pct_changes[inst.symbol], 2),
            last_price=last_prices.get(inst.symbol, 0.0),
            rank=i + 1,
        )
        for i, inst in enumerate(members)
    ]
