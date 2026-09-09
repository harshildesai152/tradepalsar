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
    from app.services.gemini import get_economic_calendar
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
    from app.services.gemini import get_stock_calendar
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
    # Official NSE 2026 holiday list (fixed; no Gemini needed).
    _2026 = [
        {"date": "26th Jan, Monday",  "name": "Republic Day",            "exchange": "BOTH"},
        {"date": "26th Feb, Thursday","name": "Mahashivratri",           "exchange": "BOTH"},
        {"date": "14th Mar, Saturday","name": "Holi",                    "exchange": "BOTH"},
        {"date": "31st Mar, Tuesday", "name": "Id-Ul-Fitr (Ramzan Eid)","exchange": "BOTH"},
        {"date": "2nd Apr, Thursday", "name": "Ram Navami",              "exchange": "BOTH"},
        {"date": "6th Apr, Monday",   "name": "Mahavir Jayanti",         "exchange": "BOTH"},
        {"date": "10th Apr, Friday",  "name": "Good Friday",             "exchange": "BOTH"},
        {"date": "14th Apr, Tuesday", "name": "Dr. Ambedkar Jayanti",    "exchange": "BOTH"},
        {"date": "1st May, Friday",   "name": "Maharashtra Day",         "exchange": "BOTH"},
        {"date": "15th Aug, Saturday","name": "Independence Day",        "exchange": "BOTH"},
        {"date": "7th Oct, Wednesday","name": "Dussehra",                "exchange": "BOTH"},
        {"date": "20th Oct, Tuesday", "name": "Diwali Laxmi Puja",      "exchange": "BOTH"},
        {"date": "21st Oct, Wednesday","name": "Diwali Balipratipada",   "exchange": "BOTH"},
        {"date": "2nd Nov, Monday",   "name": "Gurunanak Jayanti",       "exchange": "BOTH"},
        {"date": "25th Dec, Friday",  "name": "Christmas",               "exchange": "BOTH"},
    ]
    # Only 2026 is hardcoded; for other years return empty with a note.
    if year and year != 2026:
        return []
    return _2026
