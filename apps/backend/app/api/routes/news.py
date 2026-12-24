"""The News page: market news and the three calendars."""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response

from app.api.routes.auth import get_current_user
from app.core.timeframes import IST
from app.db import models

router = APIRouter(prefix="/api", tags=["News"])

_SYMBOL = re.compile(r"[A-Z0-9&\-]{1,20}")


@router.get("/news")
async def news(_user: models.User = Depends(get_current_user)):
    """Indian market news from the publishers' RSS feeds, newest first.

    Answered from memory; a copy older than a few minutes is renewed in the background
    (`refreshing: true`). Response: {items, count, sources, updated_at, refreshing,
    next_refresh_minutes, ...}
    """
    from app.services.gemini import get_news
    return await get_news()


@router.post("/news/refresh")
async def news_refresh(_user: models.User = Depends(get_current_user)):
    """Read the feeds now (at most once a minute) and return the result."""
    from app.services.gemini import get_news
    return await get_news(refresh=True)


def _need_range(from_date: str | None, to_date: str | None) -> None:
    if not from_date or not to_date:
        raise HTTPException(400, detail={
            "error": True, "code": "MISSING_PARAMS",
            "message": "from and to query params are required (YYYY-MM-DD)"
        })


async def _answer(rows: list[dict], sources: list[dict], meta: bool) -> Response:
    """The bare list, or with `meta=1` also where it comes from and how fresh it is.

    A results season has thousands of rows: written off the event loop."""
    body = {"items": rows, "count": len(rows), "sources": sources} if meta else rows
    text = await asyncio.to_thread(json.dumps, body, ensure_ascii=False, separators=(",", ":"))
    return Response(text, media_type="application/json")


# What the page shows of a stock event; empty values are left out.
_EVENT_FIELDS = ("id", "date_iso", "date", "symbol", "stock_name", "event", "details",
                 "sector", "liquid", "price", "change_pct")


@router.get("/calendar/economic")
async def economic_calendar(
    _user: models.User = Depends(get_current_user),
    from_date: str | None = Query(None, alias="from"),
    to_date: str | None = Query(None, alias="to"),
    meta: bool = False,
):
    """Economic releases and central bank decisions, on their IST day and time."""
    _need_range(from_date, to_date)
    from app.services.market_calendar import get_economic_calendar
    return await _answer(*await get_economic_calendar(from_date, to_date), meta)


@router.get("/calendar/stocks")
async def stock_calendar(
    request: Request,
    _user: models.User = Depends(get_current_user),
    from_date: str | None = Query(None, alias="from"),
    to_date: str | None = Query(None, alias="to"),
    type: str | None = None,
    meta: bool = False,
):
    """Results, board meetings and corporate actions of NSE companies.

    F&O stocks carry their live price; /calendar/prices has it for every stock.
    """
    _need_range(from_date, to_date)
    from app.services.calendar_prices import fno_symbols, prices_for
    from app.services.market_calendar import get_stock_calendar

    state = request.app.state
    rows, sources = await get_stock_calendar(from_date, to_date, type, await fno_symbols(state.data_source))
    prices, _ = await prices_for(state.orchestrator, state.data_source,
                                 list({r["symbol"] for r in rows}), broker=False)
    for row in rows:
        row.update(prices.get(row["symbol"]) or {"price": None, "change_pct": None})
    if meta:
        rows = [{k: r[k] for k in _EVENT_FIELDS if r[k] is not None and r[k] is not False} for r in rows]
    return await _answer(rows, sources, meta)


@router.get("/calendar/prices")
async def calendar_prices(
    request: Request,
    symbols: str = Query(..., max_length=600, description="Up to 25 NSE symbols, comma separated"),
    _user: models.User = Depends(get_current_user),
):
    """Live price and day change (against the previous close) of the stocks on screen."""
    from app.services.calendar_prices import in_session, prices_for

    wanted = [s for s in dict.fromkeys(symbols.upper().split(",")) if _SYMBOL.fullmatch(s)][:25]
    state = request.app.state
    prices, waiting = await prices_for(state.orchestrator, state.data_source, wanted)
    return JSONResponse({
        "market_open": in_session(state.orchestrator, datetime.now(IST)),
        "pending": waiting,         # some prices wait for the broker's next turn: ask again in a few seconds
        "prices": prices,
    })


@router.get("/calendar/holidays")
async def holidays(
    year: int | None = None,
    meta: bool = False,
    _user: models.User = Depends(get_current_user),
):
    """NSE trading holidays, from NSE's holiday-master API."""
    from app.services.market_calendar import get_holidays
    return await _answer(*await get_holidays(year), meta)


@router.post("/calendar/refresh")
async def calendar_refresh(
    calendar: str | None = Query(None, description="stocks | economic | holidays; all when left out"),
    _user: models.User = Depends(get_current_user),
):
    """Ask the sources again now (each at most once a minute). The kept rows stay until
    a newer answer is there."""
    from app.services.market_calendar import refresh
    return {"ok": True, "sources": await refresh(calendar)}
