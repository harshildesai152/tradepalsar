"""
Directional Movement Potential Engine (DMPE)
Scores every F&O stock 0–100 from 10 weighted factors.
Pure functions + Pydantic models — no DB, no async, no FastAPI.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from app.core.timeframes import IST

# ---------------------------------------------------------------------------
# DMPE composite weights (raw sum = 110; divide by 110 when computing score)
# ---------------------------------------------------------------------------
_W_MARKET_DIR = 25
_W_SECTOR = 15
_W_RS = 15
_W_VOLUME = 10
_W_OI = 10
_W_VWAP = 10
_W_STRUCTURE = 10
_W_LIQUIDITY = 5
_W_ATR_CAP = 5
_W_MOMENTUM = 5
_W_TOTAL = 110  # intentional; normalise by dividing


# ---------------------------------------------------------------------------
# Component score helpers
# ---------------------------------------------------------------------------


def _sector_score(strength: float) -> float:
    """Map sector strength (-∞ to +∞, typical ±100) to 0–100 bucket score."""
    if strength > 3:
        return 100.0
    if strength > 1:
        return 80.0
    if strength >= -1:
        return 60.0
    if strength >= -3:
        return 40.0
    return 20.0


def _sector_multiplier(score: float) -> float:
    if score >= 80:
        return 1.30
    if score >= 60:
        return 1.15
    if score >= 40:
        return 1.00
    if score >= 20:
        return 0.90
    return 0.75


def _volume_score(ratio: float) -> float:
    if ratio > 1.80:
        return 95.0
    if ratio > 1.20:
        return 75.0
    if ratio >= 0.80:
        return 55.0
    return 30.0


def _volume_multiplier(ratio: float) -> float:
    if ratio > 1.80:
        return 1.20
    if ratio > 1.20:
        return 1.10
    if ratio >= 0.80:
        return 1.00
    return 0.90


def _oi_score(oi_type: str) -> float:
    return {
        "LONG_BUILDUP": 100.0,
        "SHORT_COVERING": 90.0,
        "NEUTRAL": 55.0,
        "SHORT_BUILDUP": 40.0,
        "LONG_UNWINDING": 20.0,
    }.get(oi_type, 55.0)


def _rs_multiplier(rs_score: float) -> float:
    if rs_score >= 80:
        return 1.25
    if rs_score >= 60:
        return 1.15
    if rs_score >= 40:
        return 1.00
    return 0.90


def _liquidity_multiplier(score: float) -> float:
    if score >= 80:
        return 1.10
    if score >= 60:
        return 1.00
    if score >= 40:
        return 0.90
    return 0.80


def _atr_capacity_score(remaining_atr_pct: float) -> float:
    """How much ATR runway is still available."""
    if remaining_atr_pct > 1.5:
        return 100.0
    if remaining_atr_pct > 1.0:
        return 80.0
    if remaining_atr_pct > 0.5:
        return 60.0
    if remaining_atr_pct > 0.2:
        return 40.0
    return 20.0


def _market_direction_score(
    nifty_expected_move: float,
    base_projection: float,
    mpi_score: float,
) -> float:
    """
    Score alignment between stock projection and market direction (0–100).
    When nifty_expected_move == 0, return 50 (neutral); mpi acts as proxy.
    """
    if nifty_expected_move == 0.0:
        return 50.0
    aligned = (nifty_expected_move > 0) == (base_projection > 0)
    raw = 70.0 + mpi_score * 0.30 if aligned else 30.0 - mpi_score * 0.10
    return max(0.0, min(100.0, raw))


def _momentum_score_from_pct(pct_change: float, atr_pct: float) -> float:
    """
    Momentum proxy: fraction of ATR consumed today × 80.
    ponytail: single-day pct_change / ATR; real momentum needs multi-timeframe data.
    Upgrade path: accept [pct_1d, pct_5d, pct_20d] and blend.
    """
    if atr_pct <= 0:
        return 0.0
    return max(0.0, min(100.0, abs(pct_change) / atr_pct * 80.0))


def _compute_probability(
    mpi_score: float,
    sector_score: float,
    volume_score: float,
    oi_score: float,
    vwap_score: float,
    structure_score: float,
    rs_score: float,
    atr_capacity_score: float,  # ponytail: received but not in spec's 8-factor formula
    momentum_score: float,
    market_direction_score: float,  # ponytail: received but not in spec's 8-factor formula
) -> float:
    """
    Weighted probability 0–100.
    Weights: mpi×20, sector×15, volume×15, oi×15, vwap×10,
             structure×10, momentum×10, rs×5  → sum = 100.
    """
    raw = (
        mpi_score * 20
        + sector_score * 15
        + volume_score * 15
        + oi_score * 15
        + vwap_score * 10
        + structure_score * 10
        + momentum_score * 10
        + rs_score * 5
    ) / 100.0
    return max(0.0, min(100.0, raw))


def _dmpe_color(score: float) -> str:
    if score >= 90:
        return "#0A8F4A"
    if score >= 80:
        return "#16C784"
    if score >= 70:
        return "#8DC63F"
    if score >= 60:
        return "#F2C94C"
    if score >= 40:
        return "#F2994A"
    return "#EA3943"


# ---------------------------------------------------------------------------
# Result model
# ---------------------------------------------------------------------------


class DMPEResult(BaseModel):
    symbol: str
    sector: str
    category: str  # "NIFTY" | "NON_NIFTY_LIQUID" | "NON_NIFTY"
    rank: int = 0  # filled in after sorting

    direction: str  # "BUY" | "SELL" | "NEUTRAL"

    # Price
    cmp: float
    current_pct: float

    # Movement
    beta: float
    base_projection_pct: float
    expected_move_pct: float
    remaining_potential_pct: float

    # Technical context
    vwap: float
    above_vwap: bool
    vwap_distance_pct: float
    atr_pct: float
    remaining_atr_pct: float
    volume_ratio: float
    oi_type: str
    structure: str

    # Component scores (0–100)
    market_direction_score: float
    sector_score: float
    rs_score: float
    volume_score: float
    oi_score: float
    vwap_score: float
    structure_score: float
    liquidity_score: float
    atr_capacity_score: float
    momentum_score: float

    # Multipliers
    sector_multiplier: float
    rs_multiplier: float
    volume_multiplier: float
    liquidity_multiplier: float
    market_weight: float

    # Final scores
    dmpe_score: float  # 0–100
    probability: float  # 0–100
    color: str  # hex based on dmpe_score

    # AI
    ai_insight: str

    updated_at: datetime


# ---------------------------------------------------------------------------
# AI insight (template-based, no LLM)
# ---------------------------------------------------------------------------

_OI_LABELS: dict[str, str] = {
    "LONG_BUILDUP": "Long Build-up OI",
    "SHORT_COVERING": "Short Covering OI",
    "SHORT_BUILDUP": "Short Build-up OI",
    "LONG_UNWINDING": "Long Unwinding OI",
    "NEUTRAL": "Neutral OI",
}

_FACTOR_LABELS: dict[str, str] = {
    "market_direction": "market direction",
    "sector": "sector strength",
    "rs": "relative strength",
    "volume": "volume surge",
    "oi": "OI pattern",
    "vwap": "VWAP position",
    "structure": "price structure",
    "atr_capacity": "ATR capacity",
}


def generate_ai_insight(r: DMPEResult) -> str:
    named: dict[str, float] = {
        "market_direction": r.market_direction_score,
        "sector": r.sector_score,
        "rs": r.rs_score,
        "volume": r.volume_score,
        "oi": r.oi_score,
        "vwap": r.vwap_score,
        "structure": r.structure_score,
        "atr_capacity": r.atr_capacity_score,
    }
    top3 = sorted(named, key=named.__getitem__, reverse=True)[:3]

    parts: list[str] = []
    for k in top3:
        if k == "sector":
            parts.append(f"strong {r.sector} sector")
        elif k == "oi":
            parts.append(_OI_LABELS.get(r.oi_type, "OI pattern"))
        elif k == "vwap":
            parts.append("Above VWAP position" if r.above_vwap else "Below VWAP position")
        else:
            parts.append(_FACTOR_LABELS[k])

    return (
        f"{r.symbol} shows DMPE {r.dmpe_score:.0f}/100 ({r.direction}) "
        f"driven by {', '.join(parts)}. "
        f"Remaining movement: {r.remaining_potential_pct:.2f}%. "
        f"Probability: {r.probability:.0f}%."
    )


# ---------------------------------------------------------------------------
# Main evaluation function
# ---------------------------------------------------------------------------


def evaluate_stock_dmpe(
    *,
    symbol: str,
    sector: str,
    is_nifty: bool,
    is_liquid: bool,
    nifty_expected_move: float = 0.0,
    beta: float,
    sector_strength: float,
    current_pct_change: float,
    ltp: float,
    vwap: float | None,
    above_vwap: bool,
    vwap_distance_pct: float,
    vwap_score: float,
    rs_score: float,
    rs_ratio: float,
    volume_ratio: float,
    atr_pct: float,
    remaining_atr_pct: float,
    structure: str,
    structure_score: float,
    oi_type: str,
    liquidity_score: float,
    momentum_score: float,
    mpi_score: float,
) -> DMPEResult:
    """
    Score a single F&O stock using the DMPE formula chain.
    All inputs are primitives; no project imports required.
    """
    # --- Category ---
    if is_nifty:
        category = "NIFTY"
    elif is_liquid:
        category = "NON_NIFTY_LIQUID"
    else:
        category = "NON_NIFTY"

    # --- Step 1: base projection ---
    base_projection_pct = nifty_expected_move * beta

    # --- Steps 2–5: multipliers ---
    sec_score = _sector_score(sector_strength)
    sec_mult = _sector_multiplier(sec_score)
    rs_mult = _rs_multiplier(rs_score)
    vol_score = _volume_score(volume_ratio)
    vol_mult = _volume_multiplier(volume_ratio)
    liq_mult = _liquidity_multiplier(liquidity_score)

    # --- Step 6: market weight ---
    if is_nifty:
        mkt_weight = 1.10
    elif is_liquid:
        mkt_weight = 1.00
    else:
        mkt_weight = 0.90

    # --- Step 7: expected move ---
    expected_move_pct = base_projection_pct * sec_mult * rs_mult * vol_mult * liq_mult * mkt_weight

    # --- Step 8: ATR cap (preserve sign) ---
    if atr_pct > 0:
        sign = 1.0 if expected_move_pct >= 0 else -1.0
        expected_move_pct = min(abs(expected_move_pct), atr_pct) * sign

    # --- Step 9: remaining potential ---
    remaining_potential_pct = expected_move_pct - current_pct_change

    # --- Component scores ---
    md_score = _market_direction_score(nifty_expected_move, base_projection_pct, mpi_score)
    oi_score_v = _oi_score(oi_type)
    atr_cap_sc = _atr_capacity_score(remaining_atr_pct)
    # ponytail: momentum_score is passed from upstream; _momentum_score_from_pct is a
    #           fallback available if caller omits multi-TF computation.

    # --- Step 10: DMPE composite (weights ÷ 110) ---
    dmpe_score = (
        md_score * _W_MARKET_DIR
        + sec_score * _W_SECTOR
        + rs_score * _W_RS
        + vol_score * _W_VOLUME
        + oi_score_v * _W_OI
        + vwap_score * _W_VWAP
        + structure_score * _W_STRUCTURE
        + liquidity_score * _W_LIQUIDITY
        + atr_cap_sc * _W_ATR_CAP
        + momentum_score * _W_MOMENTUM
    ) / _W_TOTAL
    dmpe_score = max(0.0, min(100.0, dmpe_score))

    # --- Probability ---
    probability = _compute_probability(
        mpi_score=mpi_score,
        sector_score=sec_score,
        volume_score=vol_score,
        oi_score=oi_score_v,
        vwap_score=vwap_score,
        structure_score=structure_score,
        rs_score=rs_score,
        atr_capacity_score=atr_cap_sc,
        momentum_score=momentum_score,
        market_direction_score=md_score,
    )

    # --- Direction ---
    # ponytail: spec has dmpe_score<40 override AND >=45 final rule (inconsistent).
    #           Using >=45 from the explicit final rules; it's stricter and more conservative.
    near_zero = abs(remaining_potential_pct) < 0.05
    oi_buy_ok = oi_type in {"LONG_BUILDUP", "SHORT_COVERING", "NEUTRAL"}
    oi_sell_ok = oi_type in {"SHORT_BUILDUP", "LONG_UNWINDING", "NEUTRAL"}
    score_ok = dmpe_score >= 45 and not near_zero

    if base_projection_pct > 0 and oi_buy_ok and above_vwap and score_ok:
        direction = "BUY"
    elif base_projection_pct < 0 and oi_sell_ok and not above_vwap and score_ok:
        direction = "SELL"
    else:
        direction = "NEUTRAL"

    result = DMPEResult(
        symbol=symbol,
        sector=sector,
        category=category,
        rank=0,
        direction=direction,
        cmp=ltp,
        current_pct=current_pct_change,
        beta=beta,
        base_projection_pct=base_projection_pct,
        expected_move_pct=expected_move_pct,
        remaining_potential_pct=remaining_potential_pct,
        vwap=vwap if vwap is not None else ltp,
        above_vwap=above_vwap,
        vwap_distance_pct=vwap_distance_pct,
        atr_pct=atr_pct,
        remaining_atr_pct=remaining_atr_pct,
        volume_ratio=volume_ratio,
        oi_type=oi_type,
        structure=structure,
        market_direction_score=md_score,
        sector_score=sec_score,
        rs_score=rs_score,
        volume_score=vol_score,
        oi_score=oi_score_v,
        vwap_score=vwap_score,
        structure_score=structure_score,
        liquidity_score=liquidity_score,
        atr_capacity_score=atr_cap_sc,
        momentum_score=momentum_score,
        sector_multiplier=sec_mult,
        rs_multiplier=rs_mult,
        volume_multiplier=vol_mult,
        liquidity_multiplier=liq_mult,
        market_weight=mkt_weight,
        dmpe_score=dmpe_score,
        probability=probability,
        color=_dmpe_color(dmpe_score),
        ai_insight="",  # filled below to avoid chicken-and-egg
        updated_at=datetime.now(IST),
    )
    result.ai_insight = generate_ai_insight(result)
    return result
