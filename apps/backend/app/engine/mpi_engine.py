from __future__ import annotations

import math
from datetime import datetime

from pydantic import BaseModel

from app.core.timeframes import IST

# ---------------------------------------------------------------------------
# Result model
# ---------------------------------------------------------------------------

class MPIResult(BaseModel):
    score: float
    classification: str
    trading_guidance: str
    components: dict[str, float]
    weights_used: dict[str, float]
    fakeout_penalty: float
    consolidation_penalty: float
    # market stats
    ad_ratio: float
    advance_count: int
    decline_count: int
    positive_sectors: int
    negative_sectors: int
    positive_sector_pct: float
    above_vwap_pct: float
    index_alignment_label: str
    dominant_oi_regime: str
    updated_at: datetime


# ---------------------------------------------------------------------------
# Raw weights (sum = 110; normalised at call time)
# ---------------------------------------------------------------------------

_RAW_WEIGHTS: dict[str, float] = {
    "gap_quality":           5,
    "advance_decline":      15,
    "sector_participation": 15,
    "sector_leadership":    10,
    "index_alignment":      10,
    "volume":               10,
    "open_interest":        10,
    "breadth":              10,
    "trend_confirmation":    5,
    "momentum":              5,
    "volatility":            5,
    "liquidity":             5,
    "institutional":         5,  # dropped when score is None
}


# ---------------------------------------------------------------------------
# Component scorers
# ---------------------------------------------------------------------------

def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _gap_score(avg_pct: float) -> float:
    a = abs(avg_pct)
    if a >= 0.5:
        return 100.0
    if a >= 0.25:
        return 70.0
    if a >= 0.1:
        return 40.0
    return 20.0


def _ad_score(ratio: float) -> float:
    if ratio > 3:
        return 100.0
    if ratio >= 2:
        return 80.0
    if ratio >= 1.5:
        return 60.0
    if ratio >= 1:
        return 40.0
    return 20.0


def _sector_participation_score(pct: float) -> float:
    if pct >= 80:
        return 100.0
    if pct >= 60:
        return 80.0
    if pct >= 40:
        return 60.0
    if pct >= 20:
        return 40.0
    return 20.0


def _sector_leadership_score(strengths: list[float]) -> float:
    if not strengths:
        return 20.0
    spread = max(strengths) - min(strengths)
    return _clamp(spread / 4.0 * 100, 0, 100)


def _index_alignment_score(pcts: list[float]) -> float:
    # ponytail: simple sign-count heuristic; ignores magnitude of divergence
    signs = [1 if p > 0 else (-1 if p < 0 else 0) for p in pcts]
    non_zero = [s for s in signs if s != 0]
    if not non_zero:
        return 40.0
    pos = sum(1 for s in non_zero if s > 0)
    neg = len(non_zero) - pos
    dominant = max(pos, neg)
    if dominant == len(non_zero):
        return 100.0
    if dominant >= 4:
        return 70.0
    return 20.0


def _volume_score(ratio: float) -> float:
    if ratio >= 2:
        return 100.0
    if ratio >= 1.5:
        return 80.0
    if ratio >= 1.2:
        return 60.0
    if ratio >= 1.0:
        return 40.0
    return 20.0


_OI_REGIME_SCORES: dict[str, float] = {
    "LONG_BUILDUP":   100.0,
    "SHORT_COVERING":  85.0,
    "NEUTRAL":         60.0,
    "SHORT_BUILDUP":   50.0,
    "LONG_UNWINDING":  20.0,
}


def _oi_regime_score(counts: dict[str, int]) -> tuple[float, str]:
    if not counts:
        return 60.0, "NEUTRAL"
    dominant = max(counts, key=lambda k: counts[k])
    return _OI_REGIME_SCORES.get(dominant, 60.0), dominant


def _volatility_score(vix: float | None, atr_expansion: float) -> float:
    # ponytail: atr_expansion is a proxy for realised vol; VIX is implied — blending
    #           them is an approximation; separate model if divergence matters
    if vix is None:
        vix_score = 60.0
    elif vix < 10:
        vix_score = 60.0
    elif vix <= 15:
        vix_score = 80.0
    elif vix <= 20:
        vix_score = 70.0
    else:
        vix_score = 50.0
    atr_contribution = _clamp((atr_expansion - 0.8) * 80, 0, 40)
    return vix_score * 0.6 + atr_contribution


def _breadth_score(above_vwap_pct: float, pct_hhhl: float) -> float:
    return above_vwap_pct * 0.5 + pct_hhhl * 0.5


def _institutional_score(fii: float | None, dii: float | None) -> float | None:
    if fii is None and dii is None:
        return None
    net = (fii or 0.0) + (dii or 0.0)
    return _clamp(50 + net / 1000 * 12, 0, 100)


def _liquidity_score(total_value_cr: float, depth_score: float) -> float:
    return _clamp(math.log10(max(total_value_cr, 1)) * 12 + depth_score * 0.4, 0, 100)


def _trend_confirmation_score(
    above_vwap_pct: float,
    pct_hhhl: float,
    orb_count: int,
    bos_count: int,
    choch_count: int,
    total: int,
) -> float:
    structure_ratio = (orb_count + bos_count - choch_count) / max(total, 1) * 100
    return (
        above_vwap_pct * 0.4
        + pct_hhhl * 0.4
        + _clamp(structure_ratio, 0, 100) * 0.2
    )


def _momentum_score(roc_pct: float, atr_expansion: float) -> float:
    roc_score = _clamp(50 + roc_pct * 40, 0, 100)
    return roc_score * 0.7 + _clamp(atr_expansion * 40, 0, 100) * 0.3


# ---------------------------------------------------------------------------
# Penalty functions
# ---------------------------------------------------------------------------

def _fakeout_penalty(failed_breakouts: int) -> float:
    return _clamp(failed_breakouts * 3, 0, 20)


def _consolidation_penalty(
    inside_bar_count: int, range_pct: float, atr_expansion: float
) -> float:
    contraction = max(0.0, 1 - atr_expansion)
    return _clamp(
        inside_bar_count * 2
        + contraction * 30
        + _clamp((1.5 - range_pct) * 6, 0, 10),
        0,
        20,
    )


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------

def _classify_mpi(score: float) -> tuple[str, str]:
    if score >= 90:
        return "Institutional Trend Day", "Aggressive momentum strategies favored. Breakout probability high."
    if score >= 80:
        return "Strong Trend Day", "Trend-following setups preferred. Trail stops actively."
    if score >= 70:
        return "Good Trend Day", "Standard breakout rules apply. Confirm before sizing up."
    if score >= 60:
        return "Tradable Day", "Fixed targets. Avoid extending beyond plan."
    if score >= 50:
        return "Selective Trading", "Only premium setups. Wait for confirmation."
    if score >= 40:
        return "Range Day", "Favor mean-reversion. Avoid breakout chasing."
    if score >= 20:
        return "Low Participation", "Reduce exposure. Exceptional signals only."
    return "Avoid Trading", "Stand aside. Capital preservation mode."


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def compute_mpi(
    nifty_pct: float,
    banknifty_pct: float,
    finnifty_pct: float,
    midcap_pct: float,
    advancing: int,
    declining: int,
    positive_sector_count: int,
    total_sector_count: int,
    sector_strengths: list[float],
    oi_buildup_counts: dict[str, int],
    above_vwap_pct: float,
    index_volume_ratio: float,
    vix: float | None,
    fii_net_cr: float | None,
    dii_net_cr: float | None,
    completed_hour_count: int,
    orb_breakout_count: int,
    bos_count: int,
    choch_count: int,
    pct_hhhl: float,
    roc_pct: float,
    atr_expansion_ratio: float,
    failed_breakouts: int,
    inside_bar_count: int,
    range_pct: float,
    total_traded_value_cr: float,
    avg_market_depth_score: float,
    total_stocks: int,
) -> MPIResult:
    # --- compute each component ---
    avg_gap = (nifty_pct + banknifty_pct + finnifty_pct + midcap_pct) / 4
    ad_ratio = advancing / max(declining, 1)
    sector_pct = positive_sector_count / max(total_sector_count, 1) * 100
    oi_score, dominant_oi = _oi_regime_score(oi_buildup_counts)

    inst_score = _institutional_score(fii_net_cr, dii_net_cr)

    components: dict[str, float] = {
        "gap_quality":           _gap_score(avg_gap),
        "advance_decline":       _ad_score(ad_ratio),
        "sector_participation":  _sector_participation_score(sector_pct),
        "sector_leadership":     _sector_leadership_score(sector_strengths),
        "index_alignment":       _index_alignment_score([nifty_pct, banknifty_pct, finnifty_pct, midcap_pct]),
        "volume":                _volume_score(index_volume_ratio),
        "open_interest":         oi_score,
        "breadth":               _breadth_score(above_vwap_pct, pct_hhhl),
        "trend_confirmation":    _trend_confirmation_score(
                                     above_vwap_pct, pct_hhhl,
                                     orb_breakout_count, bos_count, choch_count,
                                     total_stocks,
                                 ),
        "momentum":              _momentum_score(roc_pct, atr_expansion_ratio),
        "volatility":            _volatility_score(vix, atr_expansion_ratio),
        "liquidity":             _liquidity_score(total_traded_value_cr, avg_market_depth_score),
    }
    if inst_score is not None:
        components["institutional"] = inst_score

    # --- normalise weights to active components ---
    active_raw = {k: _RAW_WEIGHTS[k] for k in components}
    weight_sum = sum(active_raw.values())
    weights_used = {k: v / weight_sum for k, v in active_raw.items()}

    weighted_score = sum(components[k] * weights_used[k] for k in components)

    # --- penalties ---
    fp = _fakeout_penalty(failed_breakouts)
    cp = _consolidation_penalty(inside_bar_count, range_pct, atr_expansion_ratio)

    final_score = _clamp(weighted_score - fp - cp, 0, 100)

    label, guidance = _classify_mpi(final_score)

    # --- index alignment label ---
    pcts = [nifty_pct, banknifty_pct, finnifty_pct, midcap_pct]
    pos_idx = sum(1 for p in pcts if p > 0)
    neg_idx = sum(1 for p in pcts if p < 0)
    if pos_idx == len(pcts):
        alignment_label = "ALL_UP"
    elif neg_idx == len(pcts):
        alignment_label = "ALL_DOWN"
    elif pos_idx > neg_idx:
        alignment_label = "MOSTLY_UP"
    elif neg_idx > pos_idx:
        alignment_label = "MOSTLY_DOWN"
    else:
        alignment_label = "MIXED"

    negative_sectors = total_sector_count - positive_sector_count

    return MPIResult(
        score=round(final_score, 2),
        classification=label,
        trading_guidance=guidance,
        components={k: round(v, 2) for k, v in components.items()},
        weights_used={k: round(v, 4) for k, v in weights_used.items()},
        fakeout_penalty=fp,
        consolidation_penalty=cp,
        ad_ratio=round(ad_ratio, 3),
        advance_count=advancing,
        decline_count=declining,
        positive_sectors=positive_sector_count,
        negative_sectors=negative_sectors,
        positive_sector_pct=round(sector_pct, 1),
        above_vwap_pct=above_vwap_pct,
        index_alignment_label=alignment_label,
        dominant_oi_regime=dominant_oi,
        updated_at=datetime.now(IST),
    )
