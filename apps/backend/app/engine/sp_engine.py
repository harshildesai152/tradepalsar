"""Part 2 -- SP ranking engine.

Rules (Part 2.4):
  RULE 1: rank set by 1st 5M SP at 09:20, LOCKED until 1H closes.
  RULE 2: after 1H closes (10:15), re-rank by 1H SP -> FINAL rank.
  RULE 3: 10M/15M/30M SP are recorded for observation, never re-rank.

Also builds the Overall Top-30 cross-sector ranking (Part 2.7) with three
filter tabs: NIFTY | NON-NIFTY | NON-NIFTY-LIQUID, each capped at 10 stocks.
"""
from __future__ import annotations

from app.core.timeframes import FINAL_RANK_TF, INITIAL_RANK_TF, Timeframe
from app.engine.aggregator import SymbolCandleBook
from app.engine.sp_math import directional_sp, resolve_bias
from app.models.domain import Instrument, StockCategory, StockSP

OVERALL_TOP_N = 30
TAB_LIMIT = 10


def compute_stock_sp(
    instrument: Instrument,
    book: SymbolCandleBook,
    category: StockCategory,
    pct_change: float,
    cumulative: dict | None = None,
) -> StockSP:
    """Compute SP across every available timeframe for a single stock.

    The bias (bullish/bearish) is set ONCE from the stock's own 1st 5M candle
    (Close vs Open; doji shifts 5M->10M->15M->30M->1H) and applied UNCHANGED to
    every timeframe -- Part 2.3. It is NOT derived from the sector direction.

    `cumulative` (timeframe label -> Candle) overrides the book's own first
    candle with the exact 09:15-to-close candle from ``sp_live.resolve_slots``
    (broker minutes or the exchange day OHLC) for every timeframe that closed.
    """
    # First candle (open, close) per timeframe -> resolve the fixed bias once.
    first_candles: dict[str, "object"] = {}
    oc_by_tf: dict[str, tuple[float, float]] = {}
    for tf in Timeframe:
        candle = (cumulative or {}).get(tf.value) or book.first_candle(tf)
        if candle is not None:
            first_candles[tf.value] = candle
            oc_by_tf[tf.value] = (candle.open, candle.close)
    bias = resolve_bias(oc_by_tf)

    sp_values: dict[str, float] = {}
    for tf_value, candle in first_candles.items():
        sp_values[tf_value] = directional_sp(
            candle.high, candle.low, candle.close, bias
        )
    return StockSP(
        symbol=instrument.symbol,
        sector=instrument.sector,
        category=category,
        sp=sp_values,
        bias=bias,
        pct_change=round(pct_change, 2),
        last_price=book.last_price,
    )


def _categorise(inst: Instrument) -> StockCategory:
    if inst.is_nifty:
        return StockCategory.NIFTY
    if inst.is_liquid:
        return StockCategory.NON_NIFTY_LIQUID
    return StockCategory.NON_NIFTY


def rank_by_timeframe(stocks: list[StockSP], tf: Timeframe) -> list[StockSP]:
    """Return a NEW list of stocks ranked DESC by their SP at `tf`.

    Stocks lacking that timeframe's SP sort to the bottom. `rank` is assigned
    1..N on the returned copies (originals are left untouched).
    """
    def key(s: StockSP) -> float:
        return s.sp.get(tf.value, -1.0)

    ordered = sorted(stocks, key=key, reverse=True)
    ranked: list[StockSP] = []
    for i, s in enumerate(ordered):
        copy = s.model_copy()
        copy.rank = i + 1
        ranked.append(copy)
    return ranked


def sector_ranking(stocks: list[StockSP], finalized: bool) -> list[StockSP]:
    """Rank stocks in a sector.

    Before 1H close -> rank by 5M SP (the locked initial rank).
    After  1H close -> rank by 1H SP (the final rank).
    The 10M/15M/30M values stay attached to each stock for display but never
    drive the order (Rule 3).
    """
    tf = FINAL_RANK_TF if finalized else INITIAL_RANK_TF
    return rank_by_timeframe(stocks, tf)


def overall_top30(stocks: list[StockSP], finalized: bool) -> list[StockSP]:
    """Cross-sector Overall ranking, top 30 by the active timeframe's SP."""
    tf = FINAL_RANK_TF if finalized else INITIAL_RANK_TF
    return rank_by_timeframe(stocks, tf)[:OVERALL_TOP_N]


def filter_tab(top30: list[StockSP], category: StockCategory) -> list[StockSP]:
    """One of the NIFTY / NON-NIFTY / NON-NIFTY-LIQUID tabs.

    Drawn from the already-ranked Top-30, capped at 10, preserving rank order
    (Part 2.7: "subject to availability", up to 10).
    """
    return [s for s in top30 if s.category is category][:TAB_LIMIT]


def build_sp_snapshot(
    instruments: list[Instrument],
    books: dict[str, SymbolCandleBook],
    pct_changes: dict[str, float],
    finalized: bool,
    cumulative: dict | None = None,
) -> dict:
    """Produce the full SP view: per-sector rankings + overall top-30 + tabs.

    Each stock's SP bias comes from its OWN 1st 5M candle (Part 2.3), so the
    sector's direction is no longer an input here -- sector direction still
    drives stock SELECTION (Part 1), just not the SP formula.
    """
    all_sp: list[StockSP] = []
    for inst in instruments:
        book = books.get(inst.symbol)
        if book is None:
            continue
        all_sp.append(
            compute_stock_sp(
                inst, book, _categorise(inst),
                pct_changes.get(inst.symbol, 0.0),
                (cumulative or {}).get(inst.symbol),
            )
        )

    # Per-sector rankings.
    by_sector: dict[str, list[StockSP]] = {}
    for s in all_sp:
        by_sector.setdefault(s.sector, []).append(s)
    sector_rankings = {
        sector: sector_ranking(members, finalized)
        for sector, members in by_sector.items()
    }

    top30 = overall_top30(all_sp, finalized)
    return {
        "finalized": finalized,
        "active_timeframe": (FINAL_RANK_TF if finalized else INITIAL_RANK_TF).value,
        "sectors": sector_rankings,
        "overall_top30": top30,
        "tabs": {
            StockCategory.NIFTY.value: filter_tab(top30, StockCategory.NIFTY),
            StockCategory.NON_NIFTY.value: filter_tab(top30, StockCategory.NON_NIFTY),
            StockCategory.NON_NIFTY_LIQUID.value: filter_tab(top30, StockCategory.NON_NIFTY_LIQUID),
        },
    }
