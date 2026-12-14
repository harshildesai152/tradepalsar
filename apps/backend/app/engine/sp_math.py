"""Strength of Price (SP) mathematics -- Part 2 of the strategy.

Pure, side-effect-free functions so they can be unit-tested directly against
the worked examples in the strategy documents.

Formulas (from the docs, verbatim):
    Base SP (%) = (Close - Low) / (High - Low) * 100
    Bearish SP  = 100 - Base SP            (only when the SELECTED SECTOR is negative)

Rounding rule (Part 2.2):
    If the fractional part >= 0.5  -> round UP to the next integer.
    If the fractional part  < 0.5  -> keep the value as-is (1-2 decimals).
    Examples: 66.67 -> 67, 90.60 -> 91, 90.40 -> 90.4, 45.20 -> 45.2
"""
from __future__ import annotations

import math


def base_sp(high: float, low: float, close: float) -> float:
    """Raw SP before rounding. Returns 0.0 for a zero-range candle (high == low)."""
    rng = high - low
    if rng <= 0:
        # Degenerate candle (no range). Close sits on the single price -> neutral 0.
        return 0.0
    return (close - low) / rng * 100.0


def round_sp(value: float) -> float:
    """Round SP to the nearest integer (frac >= 0.5 rounds up, else rounds down).

    Prices come in paise steps, so binary floats can land a hair under an exact
    .5 (e.g. 45.4999999999 for a true 45.5) and round the wrong way. Snap to 9
    decimals first so an exact half always rounds up, like a manual calculation.
    """
    value = round(value, 9)
    return float(math.floor(value) + (1 if value - math.floor(value) >= 0.5 else 0))


def sp(high: float, low: float, close: float) -> float:
    """Bullish (positive-sector) SP, rounded per the strategy rule."""
    return round_sp(base_sp(high, low, close))


def long_short_sp(high: float, low: float, close: float) -> tuple[float, float]:
    """(LONG SP, SHORT SP) of one candle, each rounded to a whole number.

    LONG  = (Close - Low)  / (High - Low) * 100  -- how near the close is to the high
    SHORT = (High - Close) / (High - Low) * 100  -- how near the close is to the low
    A zero-range candle has no position inside its range: both are 0.
    """
    if high - low <= 0:
        return 0.0, 0.0
    b = base_sp(high, low, close)
    return round_sp(b), round_sp(100.0 - b)


def bearish_sp(high: float, low: float, close: float) -> float:
    """Bearish SP = 100 - base SP, then rounded.

    Used ONLY when the selected sector is negative (Part 2.8 / bearish doc).
    A high value means the close is near the candle LOW = strong selling.
    """
    inverted = 100.0 - base_sp(high, low, close)
    return round_sp(inverted)


# --- per-stock bias (Part 2.3) ----------------------------------------------
#
# The SP formula's direction is set ONCE, by each stock's OWN 1st 5M candle
# (Close vs Open), and then applied UNCHANGED to every timeframe (10M/15M/30M/
# 1H) -- even if a later candle breaks the 5M high/low the other way. When the
# 1st 5M candle is a doji (Close == Open) there is no direction, so we shift to
# the next timeframe (10M -> 15M -> 30M -> 1H) until one resolves.

BULLISH = "bullish"
BEARISH = "bearish"

# Order in which timeframes are consulted for the doji (C==O) shift rule.
BIAS_SHIFT_ORDER = ("5M", "10M", "15M", "30M", "1H")


def bias_from_candle(open_: float, close: float, eps: float = 1e-9) -> str | None:
    """Bias from one candle: 'bullish' if C>O, 'bearish' if C<O, None if C==O.

    None means "no direction from this candle" -> caller shifts to the next
    timeframe per the doji rule.
    """
    if close > open_ + eps:
        return BULLISH
    if close < open_ - eps:
        return BEARISH
    return None


def resolve_bias(candles_by_tf: dict[str, tuple[float, float]]) -> str:
    """Resolve a stock's fixed bias from its first candles (open, close) per TF.

    `candles_by_tf` maps a timeframe label ('5M'.. '1H') to that first candle's
    (open, close). Walk 5M -> 10M -> 15M -> 30M -> 1H (the doji shift) and return
    the first non-doji direction. Falls back to BULLISH when every available
    candle is a doji (or none are present yet early in the session); the bias
    self-corrects on the next SP run as more candles close.
    """
    for tf in BIAS_SHIFT_ORDER:
        oc = candles_by_tf.get(tf)
        if oc is None:
            continue
        b = bias_from_candle(oc[0], oc[1])
        if b is not None:
            return b
    return BULLISH


def directional_sp(high: float, low: float, close: float, bias: str) -> float:
    """SP under a resolved per-stock bias (Part 2.3).

    Bullish bias -> plain SP = (C-L)/(H-L)*100.
    Bearish bias -> 100 - that. The bias is the stock's fixed 1st-5M direction,
    NOT the sector's and NOT the current candle's colour -- so a candle that
    closes near its high still yields a LOW bearish SP if the stock's bias is
    bearish, and vice-versa.
    """
    return bearish_sp(high, low, close) if bias == BEARISH else sp(high, low, close)
