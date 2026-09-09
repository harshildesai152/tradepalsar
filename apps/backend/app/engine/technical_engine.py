"""Technical engine -- pure indicator functions over a SymbolCandleBook.

All functions are stateless and side-effect-free; safe to call in any context.
Inputs are a SymbolCandleBook plus any live scalars needed (ltp, pct changes).
"""
from __future__ import annotations

from app.core.timeframes import IST
from app.engine.aggregator import SymbolCandleBook
from app.models.domain import Candle  # noqa: F401 -- re-exported for callers


# ---------------------------------------------------------------------------
# Internal helper
# ---------------------------------------------------------------------------

def _completed_hours(book: SymbolCandleBook) -> list[Candle]:
    """Hour candles that have fully closed per the book's data clock."""
    lme = book.latest_minute_end()
    if lme is None:
        return []
    return book.hour_candles_through(lme)


# ---------------------------------------------------------------------------
# VWAP
# ---------------------------------------------------------------------------

def compute_vwap(book: SymbolCandleBook) -> float | None:
    """VWAP = Σ(typical_price × volume) / Σ(volume) across today's 1-min candles.

    typical_price = (high + low + close) / 3.
    Returns None when total volume is zero (pre-market or empty book).
    """
    mins = book._minutes
    if not mins:
        return None
    # Date-guard: only candles from the most-recent trading date in the book.
    # ponytail: mirrors aggregator._slice's date logic to avoid a second full
    # pass; if _slice is ever made public this can delegate to it instead.
    trading_date = mins[-1].start.astimezone(IST).date()

    total_tv = 0.0
    total_v  = 0.0
    for c in mins:
        if c.start.astimezone(IST).date() != trading_date:
            continue
        tp = (c.high + c.low + c.close) / 3.0
        total_tv += tp * c.volume
        total_v  += c.volume

    return (total_tv / total_v) if total_v else None


# ---------------------------------------------------------------------------
# ATR
# ---------------------------------------------------------------------------

def compute_atr_pct(book: SymbolCandleBook, periods: int = 5) -> float:
    """ATR as a percentage of the last close, using completed 1H candles.

    True Range for each hour (i ≥ 1) = max(H−L, |H−prev_C|, |L−prev_C|).
    Averages the last *periods* TR values.
    Returns 0.0 when fewer than 2 completed hours are available.
    """
    completed = _completed_hours(book)
    if len(completed) < 2:
        return 0.0

    trs: list[float] = []
    for i in range(1, len(completed)):
        curr = completed[i]
        prev_close = completed[i - 1].close
        tr = max(
            curr.high - curr.low,
            abs(curr.high - prev_close),
            abs(curr.low  - prev_close),
        )
        trs.append(tr)

    last_n   = trs[-periods:]
    atr      = sum(last_n) / len(last_n)
    last_close = completed[-1].close
    return (atr / last_close * 100.0) if last_close else 0.0


# ---------------------------------------------------------------------------
# Remaining ATR
# ---------------------------------------------------------------------------

def compute_remaining_atr_pct(
    book: SymbolCandleBook,
    current_pct_change: float,
    atr_pct: float,
) -> float:
    """Remaining directional capacity = ATR% − |current move%|, floored at 0."""
    return max(0.0, atr_pct - abs(current_pct_change))


# ---------------------------------------------------------------------------
# Volume ratio
# ---------------------------------------------------------------------------

def compute_volume_ratio(book: SymbolCandleBook) -> float:
    """Ratio of the most-recently-completed 1H volume to the average across all
    completed 1H candles today.

    Returns 1.0 (neutral) when < 2 completed hours or any candle has zero volume.
    """
    completed = _completed_hours(book)
    if len(completed) < 2:
        return 1.0
    if any(c.volume == 0 for c in completed):
        return 1.0
    avg = sum(c.volume for c in completed) / len(completed)
    return completed[-1].volume / avg


# ---------------------------------------------------------------------------
# Structure detection
# ---------------------------------------------------------------------------

def detect_structure(book: SymbolCandleBook) -> tuple[str, float]:
    """Classify the intraday price structure from completed 1H candles.

    Returns (structure_name, score 0–100).  Conditions are checked in
    priority order; the first match wins.  Requires ≥ 2 completed hours.
    """
    completed = _completed_hours(book)
    if len(completed) < 2:
        return ("NEUTRAL", 50.0)

    curr = completed[-1]
    prev = completed[-2]
    base = completed[0]   # 09:15-10:15 -- ORB zone

    # ORB-based (base candle anchor)
    if curr.close > base.high * 1.001:
        return ("ORB_BREAKOUT", 90.0)
    if curr.close < base.low * 0.999:
        return ("ORB_BREAKDOWN", 85.0)

    # Swing-high / swing-low break (needs ≥ 3 hours)
    if len(completed) >= 3:
        third_last = completed[-3]
        if curr.close > max(prev.high, third_last.high) * 1.001:
            return ("BREAKOUT", 88.0)
        if curr.close < min(prev.low, third_last.low) * 0.999:
            return ("BREAKDOWN", 82.0)

    # Break of Structure
    if curr.high > prev.high and curr.low > prev.low:
        return ("BOS_BULLISH", 78.0)
    if curr.high < prev.high and curr.low < prev.low:
        return ("BOS_BEARISH", 72.0)

    # Change of Character (bullish: prior LL -> new HH)
    if len(completed) >= 3:
        third_last = completed[-3]
        if prev.low < third_last.low and curr.high > prev.high:
            return ("CHOCH", 68.0)

    # Fakeout / inside bar
    if curr.high > prev.high and curr.close < prev.high:
        return ("FAKEOUT", 35.0)
    if curr.high < prev.high and curr.low > prev.low:
        return ("INSIDE_BAR", 42.0)

    return ("CONSOLIDATION", 48.0)


# ---------------------------------------------------------------------------
# VWAP score
# ---------------------------------------------------------------------------

def compute_vwap_score(
    book: SymbolCandleBook,
    ltp: float,
) -> tuple[bool, float, float]:
    """Position and score relative to VWAP.

    Returns (above_vwap, vwap_distance_pct, score).
    Falls back to (True, 0.0, 50.0) when VWAP cannot be computed.
    Score range: 0–100.
    """
    vwap = compute_vwap(book)
    if vwap is None:
        return (True, 0.0, 50.0)

    distance_pct = (ltp - vwap) / vwap * 100.0
    above_vwap   = ltp >= vwap

    if above_vwap:
        score = min(60.0 + distance_pct * 5.0, 100.0)
    else:
        score = max(40.0 - abs(distance_pct) * 5.0, 0.0)

    return (above_vwap, distance_pct, score)


# ---------------------------------------------------------------------------
# Relative Strength score
# ---------------------------------------------------------------------------

def compute_rs_score(
    stock_pct: float,
    nifty_pct: float,
) -> tuple[float, float]:
    """RS ratio and score vs NIFTY.

    Returns (rs_ratio, score 0–100).
    rs_ratio > 1 means the stock outperforms the index in the same direction.
    Returns (1.0, 50.0) when the index move is too small to be meaningful.
    """
    if abs(nifty_pct) < 0.05:
        return (1.0, 50.0)

    rs_ratio = stock_pct / nifty_pct

    if   rs_ratio >= 1.5: score = 100.0
    elif rs_ratio >= 1.2: score = 85.0
    elif rs_ratio >= 1.0: score = 70.0
    elif rs_ratio >= 0.8: score = 55.0
    elif rs_ratio >= 0.5: score = 40.0
    else:                 score = 25.0

    return (rs_ratio, max(0.0, min(score, 100.0)))
