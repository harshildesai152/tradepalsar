"""News and calendar routes powered by the Gemini service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.api.routes.auth import get_current_user
from app.db import models

router = APIRouter(prefix="/api", tags=["News"])


@router.get("/news")
async def news(_user: models.User = Depends(get_current_user)):
    """Live Indian stock market news — grounded via Gemini + Google Search.
    Cached for 30 min; frontend should poll at that interval.
    Response: {items, count, grounded, updated_at, next_refresh_minutes}
    """
    from app.services.gemini import get_news
    return await get_news()


@router.post("/news/refresh")
async def news_refresh(_user: models.User = Depends(get_current_user)):
    """Force-expire the news cache and fetch fresh stories immediately."""
    from app.services.gemini import get_news, invalidate_news_cache
    invalidate_news_cache()
    return await get_news()


@router.get("/calendar/economic")
async def economic_calendar(
    _user: models.User = Depends(get_current_user),
    from_date: str | None = Query(None, alias="from"),
    to_date: str | None = Query(None, alias="to"),
):
    if not from_date or not to_date:
        raise HTTPException(400, detail={
            "error": True, "code": "MISSING_PARAMS",
            "message": "from and to query params are required (YYYY-MM-DD)"
        })
    from app.services.market_calendar import get_economic_calendar
    return await get_economic_calendar(from_date, to_date)


@router.get("/calendar/stocks")
async def stock_calendar(
    request: Request,
    _user: models.User = Depends(get_current_user),
    from_date: str | None = Query(None, alias="from"),
    to_date: str | None = Query(None, alias="to"),
    type: str | None = None,
):
    if not from_date or not to_date:
        raise HTTPException(400, detail={
            "error": True, "code": "MISSING_PARAMS",
            "message": "from and to query params are required (YYYY-MM-DD)"
        })
    orch = request.app.state.orchestrator
    from app.services.market_calendar import get_stock_calendar
    return await get_stock_calendar(
        from_date, to_date, type,
        last_prices=orch.last_prices,
        pct_changes=orch.pct_changes,
    )


@router.get("/calendar/holidays")
async def holidays(
    year: int | None = None,
    _user: models.User = Depends(get_current_user),
):
    """Official NSE trading holidays, live from NSE's holiday-master API."""
    from app.services.market_calendar import get_holidays
    return await get_holidays(year)


@router.post("/calendar/refresh")
async def calendar_refresh(_user: models.User = Depends(get_current_user)):
    """Drop every cached calendar so the next read re-fetches from source."""
    from app.services.market_calendar import invalidate
    invalidate()
    return {"ok": True}
