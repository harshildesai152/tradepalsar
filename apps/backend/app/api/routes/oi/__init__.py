"""OI routes, grouped by what the open interest is *on*.

    /api/oi/index/...    index option chains (NIFTY, BANKNIFTY, ...)
    /api/oi/stock/...    per-stock option + futures OI
    /api/oi/buildup/...  futures OI build-up classification

These replace a flat, inconsistent surface where `/api/oi-analytics/{index}`,
`/api/stock-oi/{symbol}` and `/api/oi` were three spellings of the same domain.
The old paths are gone -- there is exactly one URL per resource.
"""
from fastapi import APIRouter

from app.api.routes.oi import buildup, index_oi, stock_oi

router = APIRouter()
router.include_router(index_oi.router)
router.include_router(stock_oi.router)
router.include_router(buildup.router)

__all__ = ["router"]
