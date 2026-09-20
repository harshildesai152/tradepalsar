"""Futures OI build-up, per stock and aggregated per sector.

Classification (in `app/engine/oi_engine.py`): price up + OI up = long buildup,
price down + OI up = short buildup, price up + OI down = short covering,
price down + OI down = long unwinding.

Distinct from index option OI (`index_oi.py`) -- this is FUTURES open interest
on individual stocks.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from app.api.payloads import build_oi_payload

router = APIRouter(prefix="/api/oi/buildup", tags=["OI · Buildup"])


def _orch(request: Request):
    return request.app.state.orchestrator


@router.get("")
async def open_interest(request: Request, sector: str | None = None):
    """Per-stock OI buildup (futures OI change x price change).

    Optional `?sector=IT` filters to one sector. Each row:
      { symbol, sector, ltp, price_change, price_change_pct,
        oi, prev_oi, oi_change, oi_change_pct,
        buildup }   # LONG_BUILDUP | SHORT_BUILDUP | SHORT_COVERING |
                    #   LONG_UNWINDING | NEUTRAL
    """
    orch = _orch(request)
    payload = build_oi_payload(orch, sector=sector)
    if payload["sector"] and not payload["stocks"]:
        raise HTTPException(404, f"No OI data for sector '{sector}'")
    return payload


@router.get("/sectors")
async def open_interest_sectors(request: Request):
    """Sector-aggregated OI buildup: total OI, OI change, bullish/bearish
    counts, and the dominant buildup per sector (ranked by total OI).
    """
    orch = _orch(request)
    return {
        "count": len(orch.state.sector_oi),
        "updated_at": orch.state.oi_updated_at,
        "sectors": [s.model_dump() for s in orch.state.sector_oi],
    }


