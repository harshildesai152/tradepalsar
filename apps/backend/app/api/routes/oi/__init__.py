"""OI routes, grouped by what the open interest is *on*.

    /api/oi/index/...    index option chains (NIFTY, BANKNIFTY, ...)
    /api/oi/stock/...    per-stock option + futures OI
    /api/oi/buildup/...  futures OI build-up classification

These replace a flat, inconsistent surface where `/api/oi-analytics/{index}`,
`/api/stock-oi/{symbol}` and `/api/oi` were three spellings of the same domain.

The OLD paths still work -- see `legacy_router` -- so the frontend keeps running
through the handover. They are marked deprecated in the OpenAPI schema and
should be removed once the client has migrated.
"""
from fastapi import APIRouter

from app.api.routes.oi import buildup, index_oi, stock_oi

router = APIRouter()
router.include_router(index_oi.router)
router.include_router(stock_oi.router)
router.include_router(buildup.router)

__all__ = ["router", "legacy_router"]


# --- backwards compatibility ------------------------------------------------
# Same handlers, old URLs, flagged deprecated. Kept deliberately thin: these
# forward to the exact functions above, so there is no second implementation to
# drift.

legacy_router = APIRouter(include_in_schema=True, deprecated=True)

legacy_router.add_api_route(
    "/api/oi-analytics", index_oi.list_indices, methods=["GET"],
    tags=["OI · Deprecated"], summary="Deprecated: use /api/oi/index",
)
legacy_router.add_api_route(
    "/api/oi-analytics/expiries", index_oi.list_expiries, methods=["GET"],
    tags=["OI · Deprecated"], summary="Deprecated: use /api/oi/index/expiries",
)
legacy_router.add_api_route(
    "/api/oi-analytics/buckets/count", index_oi.bucket_coverage, methods=["GET"],
    tags=["OI · Deprecated"], summary="Deprecated: use /api/oi/index/coverage",
)
legacy_router.add_api_route(
    "/api/oi-analytics/{index}", index_oi.index_snapshot, methods=["GET"],
    tags=["OI · Deprecated"], summary="Deprecated: use /api/oi/index/{index}",
)
legacy_router.add_api_route(
    "/api/oi-analytics/{index}/history", index_oi.index_history, methods=["GET"],
    tags=["OI · Deprecated"], summary="Deprecated: use /api/oi/index/{index}/history",
)
legacy_router.add_api_route(
    "/api/stock-oi/{symbol}", stock_oi.stock_oi, methods=["GET"],
    tags=["OI · Deprecated"], summary="Deprecated: use /api/oi/stock/{symbol}",
)
legacy_router.add_api_route(
    "/api/stock-oi/{symbol}/minute", stock_oi.stock_oi_minute, methods=["GET"],
    tags=["OI · Deprecated"], summary="Deprecated: use /api/oi/stock/{symbol}/minute",
)
legacy_router.add_api_route(
    "/api/stock-oi/{symbol}/futures-history", stock_oi.stock_oi_futures_history,
    methods=["GET"], tags=["OI · Deprecated"],
    summary="Deprecated: use /api/oi/stock/{symbol}/futures-history",
)
legacy_router.add_api_route(
    "/api/oi", buildup.open_interest, methods=["GET"],
    tags=["OI · Deprecated"], summary="Deprecated: use /api/oi/buildup",
)
legacy_router.add_api_route(
    "/api/oi/sectors", buildup.open_interest_sectors, methods=["GET"],
    tags=["OI · Deprecated"], summary="Deprecated: use /api/oi/buildup/sectors",
)
