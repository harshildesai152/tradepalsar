"""Loads one sector's day for the Stock OI Overview (maths: engine/sector_day.py).

Prices are the stored 1-minute candles of the sector's stocks, topped up from the candle
books in RAM, as Sector Flux does. Previous closes are the exchange's, from the same
snapshots that give the selected stock its own, so all lines of the chart share one base.
"""
from __future__ import annotations

import asyncio
import time as _mono
from datetime import date, datetime, time

from sqlalchemy import select

from app.core.sector_map import UNASSIGNED, stock_sectors
from app.core.timeframes import IST, to_ist
from app.db.models import Candle1m, StockOptionOI
from app.db.session import get_sessionmaker
from app.engine.sector_day import sector_day
from app.engine.sector_flux import AUCTION_END, OPEN_MIN, DayGrid
from app.engine.stock_oi_calc import previous_close
from app.services import day_close

FRESH_SECONDS = 20.0     # the page asks once a minute; stocks of one sector share the answer
FULL_SECONDS = 600.0     # today's stored candles are read again this often (repairs)
KEEP = 24                # sector-days in memory, about 0.2 MB each

_DAYS: dict[tuple[date, str], dict] = {}
_LOCKS: dict[tuple[date, str], asyncio.Lock] = {}


def sector_of(symbol: str) -> str | None:
    name = stock_sectors().get(symbol)
    return None if name == UNASSIGNED else name


async def _candles(members: list[str], day: date) -> list:
    async with get_sessionmaker()() as db:
        return (await db.execute(
            select(Candle1m.symbol, Candle1m.start, Candle1m.open, Candle1m.close, Candle1m.volume)
            .where(Candle1m.trade_date == day, Candle1m.symbol.in_(members))
        )).all()


async def _stored_bases(members: list[str], day: date) -> dict[str, float]:
    async with get_sessionmaker()() as db:
        rows = (await db.execute(
            select(StockOptionOI.symbol, StockOptionOI.bucket, StockOptionOI.spot_prev,
                   StockOptionOI.call_val, StockOptionOI.put_val)
            .where(StockOptionOI.trade_date == day, StockOptionOI.symbol.in_(members),
                   StockOptionOI.spot_prev > 0)
        )).all()
    per: dict[str, list[dict]] = {}
    for r in rows:
        per.setdefault(r.symbol, []).append(
            {"bucket": to_ist(r.bucket), "spot_prev": r.spot_prev, "call_val": r.call_val, "put_val": r.put_val})
    found = {s: previous_close(v, "spot_prev") for s, v in per.items()}
    return {s: v for s, v in found.items() if v}


def _live_bases(source, members: list[str]) -> dict[str, float]:
    """Previous closes on the live quotes, for stocks the OI sweep has not reached yet."""
    reader = getattr(source, "live_stock_quotes", None)
    quotes = (reader() if reader else None) or {}
    return {s: float(quotes[s]["close"]) for s in members if (quotes.get(s) or {}).get("close")}


def _top_up(books: dict, grid: DayGrid, members: list[str], day: date) -> None:
    back = max(0, OPEN_MIN + grid.newest - 15)
    since = time(back // 60, back % 60) if grid.newest >= 15 else time(9, 14)
    for s in members:
        book = books.get(s)
        if book is not None and book.trading_date == day:
            grid.add_rows((s, c.start, c.open, c.close, c.volume) for c in book.minutes_after(since))


async def load(app, symbol: str, day: date) -> dict | None:
    """{"name"} and what `sector_day` returns, for the sector `symbol` belongs to."""
    sector = sector_of(symbol)
    if sector is None:
        return None
    key, now = (day, sector), datetime.now(IST)
    today = day == now.date()
    over = not today or now.hour * 60 + now.minute >= AUCTION_END
    async with _LOCKS.setdefault(key, asyncio.Lock()):
        kept, t = _DAYS.get(key), _mono.monotonic()
        if kept and t - kept["at"] < (FULL_SECONDS if kept["final"] else FRESH_SECONDS):
            return kept["out"]
        members = sorted(s for s, name in stock_sectors().items() if name == sector)
        grid, read_at = (kept["grid"], kept["read_at"]) if kept else (None, 0.0)
        if grid is None or t - read_at > FULL_SECONDS:
            grid, read_at = DayGrid(), t
            grid.add_rows(await _candles(members, day))
        bases = dict(kept["bases"]) if kept else {}
        if len(bases) < len(members):
            bases.update(await _stored_bases(members, day))
        extra: dict[str, float] = {}
        if today:
            _top_up(getattr(app.state.orchestrator, "books", {}), grid, members, day)
            if len(bases) < len(members) and time(9, 15) <= now.time() < time(15, 30):
                extra = _live_bases(getattr(app.state, "data_source", None), members)
        ends = await day_close.load(day) if over else {}
        out = sector_day(grid, {**extra, **bases}, ends)
        out = {"name": sector, **out} if out else None
        _DAYS[key] = {"at": t, "read_at": read_at, "grid": grid, "bases": bases, "out": out, "final": bool(ends) or not today}
        for old in sorted(_DAYS, key=lambda k: _DAYS[k]["at"])[:-KEEP]:
            _DAYS.pop(old, None)
            _LOCKS.pop(old, None)
        return out
