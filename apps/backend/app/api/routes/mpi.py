"""MPI (Market Participation Index) routes.

GET /api/mpi              — current MPI state with all components
GET /api/mpi/history      — score history for the session
GET /api/mpi/classification — just score + label + guidance
POST /api/mpi/inputs      — set external inputs (vix, fii_net_cr, dii_net_cr, ...)
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

router = APIRouter(prefix="/mpi", tags=["MPI"])


def _orch(request: Request):
    return request.app.state.orchestrator


@router.get("")
async def get_mpi(request: Request):
    """Full MPI state: score, components, weights, penalties, market stats."""
    orch = _orch(request)
    state = orch.state.mpi_state
    if state is None:
        raise HTTPException(status_code=503, detail="MPI not yet computed — trigger via POST /api/admin/run/mpi or wait for market open")
    return state


@router.get("/history")
async def get_mpi_history(request: Request):
    """Session score history (max 60 entries, one per minute)."""
    return {"history": _orch(request).state.mpi_history}


@router.get("/classification")
async def get_mpi_classification(request: Request):
    """Lightweight: just score + label + guidance + dominant regime."""
    state = _orch(request).state.mpi_state
    if state is None:
        raise HTTPException(status_code=503, detail="MPI not yet computed — trigger via POST /api/admin/run/mpi or wait for market open")
    return {
        "score": state.score,
        "classification": state.classification,
        "trading_guidance": state.trading_guidance,
        "dominant_oi_regime": state.dominant_oi_regime,
        "index_alignment": state.index_alignment_label,
        "ad_ratio": state.ad_ratio,
        "above_vwap_pct": state.above_vwap_pct,
        "updated_at": state.updated_at,
    }


class MPIInputs(BaseModel):
    vix: float | None = None
    fii_net_cr: float | None = None
    dii_net_cr: float | None = None
    index_volume_ratio: float | None = None
    pct_hhhl: float | None = None
    atr_expansion_ratio: float | None = None
    avg_market_depth_score: float | None = None


@router.post("/inputs")
async def set_mpi_inputs(request: Request, body: MPIInputs):
    """Update external MPI inputs (VIX, FII/DII flows, etc.) and recompute."""
    orch = _orch(request)
    update = {k: v for k, v in body.model_dump().items() if v is not None}
    orch.state.mpi_external_inputs.update(update)
    orch.run_mpi()
    return {"ok": True, "inputs_applied": list(update.keys()), "score": orch.state.mpi_state.score}
