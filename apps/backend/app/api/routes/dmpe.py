"""DMPE (Directional Movement Potential Engine) + SOE routes.

GET  /api/dmpe                  — ranked list with all filters
GET  /api/dmpe/top-buy          — top 10 BUY candidates
GET  /api/dmpe/top-sell         — top 10 SELL candidates
GET  /api/dmpe/summary          — aggregate stats
GET  /api/dmpe/{symbol}         — single-stock DMPE detail
GET  /api/dmpe/nifty-input      — current NIFTY expected move
POST /api/dmpe/nifty-input      — set NIFTY expected move + recompute
GET  /api/soe                   — SOE: MPI-regime-throttled trade list
POST /api/soe/config            — (future) override SOE thresholds
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

router = APIRouter(tags=["DMPE"])

# ---------------------------------------------------------------------------
# SOE regime table: MPI score range -> trade parameters
# ---------------------------------------------------------------------------
_SOE_REGIMES = [
    {"min": 80, "label": "Institutional Trend", "min_dmpe": 70, "max_positions": 5, "stop_atr_mult": 1.5, "risk_pct": 2.0},
    {"min": 65, "label": "Strong Trend",         "min_dmpe": 60, "max_positions": 4, "stop_atr_mult": 1.5, "risk_pct": 1.5},
    {"min": 50, "label": "Good Trend",            "min_dmpe": 55, "max_positions": 3, "stop_atr_mult": 1.2, "risk_pct": 1.0},
    {"min": 40, "label": "Selective",             "min_dmpe": 60, "max_positions": 2, "stop_atr_mult": 1.0, "risk_pct": 0.75},
    {"min":  0, "label": "Avoid / Range",         "min_dmpe": 75, "max_positions": 1, "stop_atr_mult": 1.0, "risk_pct": 0.5},
]


def _soe_regime(mpi_score: float) -> dict:
    for r in _SOE_REGIMES:
        if mpi_score >= r["min"]:
            return r
    return _SOE_REGIMES[-1]


def _soe_payload(mpi_score: float, mpi, regime: dict, regime_applied: bool, trades: list, note) -> dict:
    """Flat SOE response — regime is a string label; per-trade params are top-level."""
    return {
        "mpi_score": mpi_score,
        "mpi_classification": mpi.classification if mpi else "Not yet computed",
        "regime": regime["label"],
        "regime_applied": regime_applied,
        "min_dmpe": regime["min_dmpe"],
        "max_positions": regime["max_positions"],
        "stop_atr_multiplier": regime["stop_atr_mult"],
        "size_multiplier": regime["risk_pct"],
        "risk_pct": regime["risk_pct"],
        "trade_count": len(trades),
        "trades": trades,
        "note": note,
    }


def _orch(request: Request):
    return request.app.state.orchestrator


# ---------------------------------------------------------------------------
# DMPE routes
# ---------------------------------------------------------------------------

@router.get("/api/dmpe")
async def get_dmpe(
    request: Request,
    direction: str | None = Query(None, description="BUY | SELL | NEUTRAL"),
    sector: str | None = Query(None),
    min_dmpe: float = Query(0.0, ge=0, le=100),
    min_remaining: float = Query(0.0, description="Minimum remaining_potential_pct (abs)"),
    oi_type: str | None = Query(None, description="LONG_BUILDUP | SHORT_BUILDUP | SHORT_COVERING | LONG_UNWINDING | NEUTRAL"),
    structure: str | None = Query(None, description="e.g. ORB_BREAKOUT, BREAKOUT, INSIDE_BAR"),
    above_vwap: bool | None = Query(None),
    category: str | None = Query(None, description="NIFTY | NON_NIFTY_LIQUID | NON_NIFTY"),
    sort: str = Query("dmpe_score", description="dmpe_score | probability | remaining_potential_pct | rank"),
    limit: int = Query(50, ge=1, le=200),
):
    """Ranked DMPE list with optional filters."""
    rankings = _orch(request).state.dmpe_rankings
    out = rankings
    if direction is not None:
        out = [r for r in out if r.direction == direction.upper()]
    if sector is not None:
        out = [r for r in out if r.sector.upper() == sector.upper()]
    if min_dmpe > 0:
        out = [r for r in out if r.dmpe_score >= min_dmpe]
    if min_remaining > 0:
        out = [r for r in out if abs(r.remaining_potential_pct) >= min_remaining]
    if oi_type is not None:
        out = [r for r in out if r.oi_type == oi_type.upper()]
    if structure is not None:
        out = [r for r in out if r.structure == structure.upper()]
    if above_vwap is not None:
        out = [r for r in out if r.above_vwap == above_vwap]
    if category is not None:
        out = [r for r in out if r.category == category.upper()]

    sort_key = sort if sort in {"dmpe_score", "probability", "remaining_potential_pct", "rank"} else "dmpe_score"
    reverse  = sort_key != "rank"
    out = sorted(out, key=lambda r: abs(getattr(r, sort_key)) if sort_key == "remaining_potential_pct" else getattr(r, sort_key), reverse=reverse)
    return {"total": len(out), "results": out[:limit]}


@router.get("/api/dmpe/top-buy")
async def get_top_buy(request: Request, limit: int = Query(10, ge=1, le=50)):
    rankings = _orch(request).state.dmpe_rankings
    buys = [r for r in rankings if r.direction == "BUY"]
    return {"results": buys[:limit]}


@router.get("/api/dmpe/top-sell")
async def get_top_sell(request: Request, limit: int = Query(10, ge=1, le=50)):
    rankings = _orch(request).state.dmpe_rankings
    sells = [r for r in rankings if r.direction == "SELL"]
    return {"results": sells[:limit]}


@router.get("/api/dmpe/summary")
async def get_dmpe_summary(request: Request):
    """Aggregate stats: counts by direction, avg score, category breakdown."""
    rankings = _orch(request).state.dmpe_rankings
    if not rankings:
        return {
            "total_stocks": 0, "buy_count": 0, "sell_count": 0, "neutral_count": 0,
            "avg_dmpe_score": 0, "avg_buy_score": 0, "avg_sell_score": 0,
            "category_breakdown": {}, "structure_breakdown": {}, "oi_type_breakdown": {},
            "updated_at": None,
        }

    buy_list  = [r for r in rankings if r.direction == "BUY"]
    sell_list = [r for r in rankings if r.direction == "SELL"]
    total     = len(rankings)

    return {
        "total_stocks": total,
        "buy_count":  len(buy_list),
        "sell_count": len(sell_list),
        "neutral_count": total - len(buy_list) - len(sell_list),
        "avg_dmpe_score": round(sum(r.dmpe_score for r in rankings) / total, 2) if total else 0,
        "avg_buy_score":  round(sum(r.dmpe_score for r in buy_list)  / len(buy_list), 2)  if buy_list  else 0,
        "avg_sell_score": round(sum(r.dmpe_score for r in sell_list) / len(sell_list), 2) if sell_list else 0,
        "category_breakdown": {
            cat: sum(1 for r in rankings if r.category == cat)
            for cat in ("NIFTY", "NON_NIFTY_LIQUID", "NON_NIFTY")
        },
        "structure_breakdown": _count_by(rankings, "structure"),
        "oi_type_breakdown":   _count_by(rankings, "oi_type"),
        "updated_at": rankings[0].updated_at if rankings else None,
    }


def _count_by(rows, field: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in rows:
        k = getattr(r, field)
        out[k] = out.get(k, 0) + 1
    return out


@router.get("/api/dmpe/nifty-input")
async def get_nifty_input(request: Request):
    orch = _orch(request)
    expected = orch.state.nifty_expected_move
    actual = orch.index_pct.get("NIFTY 50", 0.0)
    # ponytail: 0.1% dead-band avoids false conflict on flat open
    conflict = (expected > 0 and actual < -0.1) or (expected < 0 and actual > 0.1)
    return {
        "nifty_expected_move": expected,
        "nifty_actual_pct": round(actual, 2),
        "bias_conflict": conflict,
    }


class NiftyInput(BaseModel):
    nifty_expected_move: float


@router.post("/api/dmpe/nifty-input")
async def set_nifty_input(request: Request, body: NiftyInput):
    """Set NIFTY expected move (%), then recompute DMPE rankings."""
    orch = _orch(request)
    orch.state.nifty_expected_move = body.nifty_expected_move
    orch.run_dmpe()
    return {"ok": True, "nifty_expected_move": body.nifty_expected_move}


@router.get("/api/dmpe/{symbol}")
async def get_dmpe_symbol(request: Request, symbol: str):
    """Full DMPE detail for a single stock."""
    symbol = symbol.upper()
    rankings = _orch(request).state.dmpe_rankings
    match = next((r for r in rankings if r.symbol == symbol), None)
    if match is None:
        raise HTTPException(status_code=404, detail=f"{symbol} not found in DMPE rankings")
    return match


# ---------------------------------------------------------------------------
# SOE route
# ---------------------------------------------------------------------------

@router.get("/api/soe")
async def get_soe(request: Request, limit: int = Query(20, ge=1, le=100)):
    """SOE: MPI-throttled trade list — only DMPE stocks passing the regime gate."""
    orch     = _orch(request)
    mpi      = orch.state.mpi_state
    rankings = orch.state.dmpe_rankings

    mpi_score = mpi.score if mpi else 50.0
    regime    = _soe_regime(mpi_score)

    eligible = [
        r for r in rankings
        if r.direction in {"BUY", "SELL"} and r.dmpe_score >= regime["min_dmpe"]
    ][:limit]

    if not rankings:
        return _soe_payload(mpi_score, mpi, regime, False, [],
                            "DMPE not yet computed — will auto-populate at market open")

    # When regime threshold is too strict (e.g. Avoid/Range needs DMPE≥75 but stocks
    # score ~60), fall back to all directional stocks so the UI isn't empty.
    if not eligible:
        all_directional = [r for r in rankings if r.direction in {"BUY", "SELL"}][:limit]
        note = (
            f"No stocks meet the {regime['label']} regime threshold "
            f"(min DMPE: {regime['min_dmpe']}). Showing all directional stocks for reference."
        ) if all_directional else f"Regime: {regime['label']} — no directional stocks found yet."
        return _soe_payload(mpi_score, mpi, regime, False, all_directional, note)

    return _soe_payload(mpi_score, mpi, regime, True, eligible, None)


@router.post("/api/soe/config")
async def soe_config():
    """Placeholder — SOE regime overrides are a future feature."""
    return {"note": "SOE regime overrides not yet implemented"}
