"""REST routes serving the engine's cached state.

Endpoints mirror the docs' API surface across all four parts:
  Part 1: GET /market-direction, /sectors/ranking, /sector/{sector}/stocks
  Part 2: GET /sp/sector/{sector}, /sp/overall, /sp/overall/{tab}
  Part 3: GET /breakout-filter
  Part 4: GET /cz, /cz/sector/{sector}, /cz/{symbol}
Plus an admin trigger to run any pipeline step on demand (useful for replay).
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select

from app.api.payloads import (
    build_cz_payload,
    cz_status,
    build_oi_payload,
    build_sp_structure_payload,
    build_stocks_payload,
    sector_id,
)
from app.core.jsonresponse import ISTJSONResponse
from app.core.sector_map import UNASSIGNED, load_sector_map
from app.core.timeframes import (
    OI_ALLOWED_INTERVALS,
    OI_BUCKET_MINUTES,
    floor_to_bucket,
    is_trading_day,
    session_day,
    to_ist,
)
from app.data.angel_one import OPT_UNDERLYING
from app.db.models import BreakoutEvent, CZEventRow, IndexOISummary5m, SectorScopeSnapshot
from app.db.session import get_sessionmaker
from app.models.domain import StockCategory
from app.services import scz_groups

_IST = ZoneInfo("Asia/Kolkata")
_TIMESTEPS = (
    "09:15", "09:45", "10:15", "10:45", "11:15", "11:45",
    "12:15", "12:45", "13:15", "13:45", "14:15", "14:45", "15:15",
)


# Auth-gated data router: mounted with a get_current_user dependency in main.py,
# so EVERY route here requires a valid access token.
router = APIRouter()


def _orch(request: Request):
    return request.app.state.orchestrator


@router.get("/stocks", tags=["Stocks"])
async def all_stocks(request: Request, sector: str | None = None):
    """All tracked F&O stocks with live data, SP values, and frontend fields.

    Each row includes: symbol, name, sector, sector_id, is_nifty, is_liquid,
    category, last_price, pct_change, ltp, chg, sp, sector_rank,
    breakout_time, breakdown_time, m5, m10, m15, m30, m60, and for the Sector
    Scope board: live_price, day_change_pct (against the previous close),
    one_hour_high / low / range_pct, one_hour_sp, sp_panel_eligible.
    ``board`` says how fresh and how complete the board is (payloads.board_status).
    """
    orch = _orch(request)
    payload = await build_stocks_payload(orch, sector=sector)
    if payload["sector"] and not payload["stocks"]:
        raise HTTPException(404, f"No stocks for sector '{sector}'")
    return JSONResponse(payload)        # plain types: skips the generic encoder


@router.get("/indices", tags=["Market"])
async def indices(request: Request):
    """Live index prices: NIFTY 50, BANK NIFTY, FIN NIFTY + sector indices.

    Each: { name, ltp, pct_change, sector }  (sector is null for broad indices).
    """
    orch = _orch(request)
    from datetime import datetime as _dt
    from app.core.timeframes import IST as _IST

    fetched = orch.indices_updated_at
    age = (_dt.now(_IST) - fetched).total_seconds() if fetched else None
    # Indices are fetched every 15s; >45s (3 missed cycles) means the fetch is
    # failing (throttle storm) and the board below is frozen -- flag it so the
    # frontend can dim it instead of showing stale prices as live.
    return {
        "count": len(orch.indices),
        "updated_at": orch.state.updated_at,
        "indices_updated_at": fetched,
        "indices_age_seconds": round(age, 1) if age is not None else None,
        "indices_stale": age is not None and age > 45,
        "indices": [{"name": name, **d} for name, d in orch.indices.items()],
    }


@router.get("/sectors", tags=["Market"])
async def list_sectors(request: Request):
    """The distinct sectors and how many F&O stocks each contains.

    Lets the frontend build sector tabs/menus without fetching all stocks first.
    """
    orch = _orch(request)
    counts: dict[str, int] = {}
    for inst in orch.instruments:
        if inst.sector == UNASSIGNED:
            continue
        counts[inst.sector] = counts.get(inst.sector, 0) + 1
    sectors = [{"sector": k, "stock_count": v} for k, v in sorted(counts.items())]
    return {"count": len(sectors), "sectors": sectors}


@router.get("/fno-stocks", tags=["Market"])
async def list_fno_stocks(request: Request):
    """Today's F&O stocks with company name and sector (search boxes)."""
    rows = load_sector_map()
    return {"stocks": [
        {"symbol": i.symbol, "name": rows.get(i.symbol, {}).get("company") or i.symbol, "sector": i.sector}
        for i in sorted(_orch(request).instruments, key=lambda i: i.symbol)
    ]}


@router.get("/dashboard", tags=["Market"])
async def dashboard_snapshot(request: Request):
    """One-shot snapshot of the whole dashboard.

    Convenience for the frontend: returns market direction, sector ranking,
    SP overall + tabs, breakout filter, and CZ in a single call so the screen
    can be painted without fanning out to five endpoints. All fields mirror the
    individual endpoints' shapes.
    """
    orch = _orch(request)
    _VISIBLE = {"ACTIVE", "BREAKOUT", "BREAKDOWN"}
    cz_rows = [
        e.model_dump()
        for events in orch.state.cz_events.values()
        for e in events
        if e.status.upper() in _VISIBLE
    ]
    cz_rows.sort(
        key=lambda e: (e["breakout_time"] is None, e.get("breakout_time") or e["formation_time"])
    )
    return {
        "updated_at": orch.state.updated_at,
        "market_direction": orch.state.market_direction.value,
        "indices": [
            {"name": name, "ltp": d.get("ltp") or 0.0, "pct_change": d.get("pct_change") or 0.0}
            for name, d in orch.indices.items()
        ],
        "sectors": [
            {"sector": s.sector, "strength": s.strength, "rank": s.rank}
            for s in orch.state.sector_strength
        ],
        "sp_finalized": orch.state.sp_finalized,
        "breakout_count": sum(
            1 for e in orch.state.breakout_filter if e.direction == "BREAKOUT"
        ),
        "breakdown_count": sum(
            1 for e in orch.state.breakout_filter if e.direction == "BREAKDOWN"
        ),
        "cz": cz_rows,
    }


@router.get("/market-direction", tags=["Market"])
async def market_direction(request: Request):
    orch = _orch(request)
    return {
        "direction": orch.state.market_direction.value,
        "indices": orch.index_pct,
        "updated_at": orch.state.updated_at,
    }


@router.get("/sectors/ranking", tags=["Market"])
async def sectors_ranking(request: Request):
    orch = _orch(request)
    return {
        "direction": orch.state.market_direction.value,
        "sectors": [s.model_dump() for s in orch.state.sector_strength],
    }


@router.get("/sector/{sector}/stocks", tags=["Market"])
async def sector_stocks(sector: str, request: Request):
    orch = _orch(request)
    stocks = orch.state.sector_stocks.get(sector)
    if stocks is None:
        raise HTTPException(404, f"No data for sector '{sector}'")
    return {"sector": sector, "stocks": [s.model_dump() for s in stocks]}


@router.get("/sp/sector/{sector}", tags=["SP"])
async def sp_sector(sector: str, request: Request):
    orch = _orch(request)
    sectors = orch.state.sp_view.get("sectors", {})
    ranked = sectors.get(sector)
    if ranked is None:
        raise HTTPException(404, f"No SP data for sector '{sector}'")
    return {
        "sector": sector,
        "finalized": orch.state.sp_finalized,
        "active_timeframe": orch.state.sp_view.get("active_timeframe"),
        "stocks": [s.model_dump() for s in ranked],
    }


@router.get("/sp/overall", tags=["SP"])
async def sp_overall(request: Request):
    orch = _orch(request)
    view = orch.state.sp_view
    return {
        "finalized": orch.state.sp_finalized,
        "active_timeframe": view.get("active_timeframe"),
        "top30": [s.model_dump() for s in view.get("overall_top30", [])],
    }


@router.get("/sp/overall/{tab}", tags=["SP"])
async def sp_overall_tab(tab: str, request: Request):
    orch = _orch(request)
    try:
        category = StockCategory(tab.upper().replace("-", "_"))
    except ValueError:
        raise HTTPException(400, "tab must be NIFTY, NON_NIFTY, or NON_NIFTY_LIQUID")
    tabs = orch.state.sp_view.get("tabs", {})
    return {
        "tab": category.value,
        "stocks": [s.model_dump() for s in tabs.get(category.value, [])],
    }


@router.get("/sp/sectors", tags=["SP"])
async def sp_sectors(request: Request):
    """Every sector's SP ranking in one call (avoids N per-sector round-trips).

    Powers the all-sectors master table. `sectors` maps each sector to its
    ranked StockSP list; `sector_strength` carries each sector's directional
    strength for group ordering/headers. Defined before /sp/{symbol} so that
    catch-all never captures "sectors" as a symbol.
    """
    orch = _orch(request)
    view = orch.state.sp_view
    return {
        "finalized": orch.state.sp_finalized,
        "active_timeframe": view.get("active_timeframe"),
        "sectors": {
            sector: [s.model_dump() for s in ranked]
            for sector, ranked in view.get("sectors", {}).items()
        },
        "sector_strength": [
            {"sector": s.sector, "strength": round(s.strength, 2)}
            for s in orch.state.sector_strength
        ],
    }


@router.get("/sp/structure", tags=["SP"])
async def sp_structure(request: Request):
    """SP Structure board: every F&O stock's SP per timeframe, its fixed bias,
    and the first hour's twelve 5M candles with the SP of each, in one call.
    Defined before /sp/{symbol} so the catch-all never captures "structure".

    Built and serialised in a worker thread: every stock x 12 candles is enough
    work on Render's small CPU to hold up /api/health if it ran on the loop.
    """
    orch = _orch(request)
    return await asyncio.to_thread(
        lambda: ISTJSONResponse(build_sp_structure_payload(orch))
    )


@router.get("/sp/{symbol}", tags=["SP"])
async def sp_symbol(symbol: str, request: Request):
    """Full SP detail for a single stock symbol.

    Returns all timeframe SP values (5M / 10M / 15M / 30M / 1H), bias, sector
    rank, live price, and session context in one call.
    """
    symbol = symbol.upper()
    orch = _orch(request)

    # Walk all sector lists to find the stock's StockSP entry.
    stock_sp = None
    for ranked in orch.state.sp_view.get("sectors", {}).values():
        for s in ranked:
            if s.symbol == symbol:
                stock_sp = s
                break
        if stock_sp is not None:
            break

    if stock_sp is None:
        # Symbol tracked but SP not yet computed (pre-09:20), return skeleton.
        inst = next((i for i in orch.instruments if i.symbol == symbol), None)
        if inst is None:
            raise HTTPException(404, f"Symbol '{symbol}' not found")
        return {
            "symbol": symbol,
            "name": inst.name,
            "sector": inst.sector,
            "sector_id": sector_id(inst.sector),
            "category": "NIFTY"
            if inst.is_nifty
            else ("NON_NIFTY_LIQUID" if inst.is_liquid else "NON_NIFTY"),
            "sp": {},
            "bias": None,
            "rank": None,
            "last_price": orch.last_prices.get(symbol, 0.0),
            "pct_change": round(orch.pct_changes.get(symbol, 0.0), 2),
            "finalized": orch.state.sp_finalized,
            "active_timeframe": orch.state.sp_view.get("active_timeframe"),
            "updated_at": orch.state.updated_at,
        }

    inst = next((i for i in orch.instruments if i.symbol == symbol), None)
    return {
        "symbol": symbol,
        "name": inst.name if inst else symbol,
        "sector": stock_sp.sector,
        "sector_id": sector_id(stock_sp.sector),
        "category": stock_sp.category.value,
        "sp": stock_sp.sp,  # {"5M": 97.0, "10M": 88.0, "15M": 82.0, "30M": 75.0, "1H": 71.0}
        "bias": stock_sp.bias,  # "bullish" | "bearish"
        "rank": stock_sp.rank,
        "last_price": orch.last_prices.get(symbol, stock_sp.last_price),
        "pct_change": round(orch.pct_changes.get(symbol, stock_sp.pct_change), 2),
        "finalized": orch.state.sp_finalized,
        "active_timeframe": orch.state.sp_view.get("active_timeframe"),
        "updated_at": orch.state.updated_at,
    }


@router.get("/breakout-filter", tags=["Breakout"])
async def breakout_filter(request: Request):
    orch = _orch(request)
    return {"breakouts": [e.model_dump() for e in orch.state.breakout_filter]}


@router.get("/cz", tags=["CZ"])
async def cz_overall(
    request: Request,
    sector: str | None = None,
    cz: str | None = None,
    status: str | None = None,
    category: str | None = None,
):
    """All CZ events with optional filters (all combinable):

    * `sector`   — comma-separated sectors, e.g. `?sector=METAL` or `?sector=IT,METAL`
                   (case-insensitive)
    * `cz`       — comma-separated CZ numbers, e.g. `?cz=1` or `?cz=1,2`
    * `status`   — comma-separated statuses: FORMING, ACTIVE, BREAKOUT, BREAKDOWN, EXPIRED
                   e.g. `?status=BREAKOUT,BREAKDOWN` (the BO/BD buttons)
    * `category` — NIFTY, NON_NIFTY (all outside NIFTY, the liquid ones too), or NON_NIFTY_LIQUID
    """
    orch = _orch(request)

    want_sector = {s.strip().upper() for s in sector.split(",") if s.strip()} if sector else None
    want_cz = {int(n.strip()) for n in cz.split(",") if n.strip().isdigit()} if cz else None
    want_status = {s.strip().upper() for s in status.split(",") if s.strip()} if status else None
    want_cat = category.upper().replace("-", "_") if category else None

    out = []
    for row in await build_cz_payload(orch):
        if want_sector and row["sector"].upper() not in want_sector:
            continue
        if want_cz and row["cz_number"] not in want_cz:
            continue
        if want_status and row["status"].upper() not in want_status:
            continue
        if want_cat and row["category"] != want_cat and not (
                want_cat == "NON_NIFTY" and row["category"] == "NON_NIFTY_LIQUID"):
            continue
        out.append(row)

    return {
        "filters": {
            "sector": sorted(want_sector) if want_sector else None,
            "cz": sorted(want_cz) if want_cz else None,
            "status": sorted(want_status) if want_status else None,
            "category": want_cat,
        },
        "count": len(out),
        # The engine state these rows are from, and how live it is: the page shows
        # the newer of this answer and the last pushed frame.
        "updated_at": orch.state.updated_at,
        "status": cz_status(orch, datetime.now(_IST)),
        "cz": out,
    }


@router.get("/cz/counts", tags=["CZ"])
async def cz_counts(request: Request):
    """Badge counts for all CZ filter dimensions — one call to paint all pills.

    Returns:
      * `by_cz`      — {1: N, 2: N, 3: N, ...} counts per CZ number
      * `by_status`  — {BREAKOUT: N, BREAKDOWN: N, ACTIVE: N, FORMING: N, ...}
      * `by_sector`  — {METAL: N, IT: N, ...} counts per sector
      * `by_category`— {NIFTY: N, NON_NIFTY: N, NON_NIFTY_LIQUID: N}
      * `total`      — total CZ event count
    """
    orch = _orch(request)

    sym_cat = scz_groups.categories(orch)

    by_cz: dict[int, int] = {}
    by_status: dict[str, int] = {}
    by_sector: dict[str, int] = {}
    by_category: dict[str, int] = {}
    total = 0

    for events in orch.state.cz_events.values():
        for e in events:
            total += 1
            by_cz[e.cz_number] = by_cz.get(e.cz_number, 0) + 1
            by_status[e.status] = by_status.get(e.status, 0) + 1
            by_sector[e.sector] = by_sector.get(e.sector, 0) + 1
            cat = sym_cat.get(e.symbol, "NON_NIFTY")
            by_category[cat] = by_category.get(cat, 0) + 1
            if cat == "NON_NIFTY_LIQUID":       # they are NON NIFTY stocks too
                by_category["NON_NIFTY"] = by_category.get("NON_NIFTY", 0) + 1

    return {
        "total": total,
        "by_cz": by_cz,
        "by_status": by_status,
        "by_sector": by_sector,
        "by_category": by_category,
        "updated_at": orch.state.updated_at,
    }


@router.get("/cz/sector/{sector}", tags=["CZ"])
async def cz_sector(sector: str, request: Request):
    orch = _orch(request)
    out = []
    for events in orch.state.cz_events.values():
        out.extend(e.model_dump() for e in events if e.sector == sector)
    return {"sector": sector, "cz": out}


@router.get("/cz/{symbol}", tags=["CZ"])
async def cz_symbol(symbol: str, request: Request):
    orch = _orch(request)
    events = orch.state.cz_events.get(symbol.upper())
    if events is None:
        raise HTTPException(404, f"No CZ data for {symbol}")
    return {"symbol": symbol.upper(), "cz": [e.model_dump() for e in events]}


@router.get("/sector-strength", tags=["Market"])
async def weighted_sector_strength(
    request: Request,
    start_time: str = "09:50",
    end_time: str | None = None,
    date: str | None = None,
):
    """Weighted sector strength over a configurable intraday window.

    Uses free-float market-cap weights (static) so large-caps dominate the
    sector score the way they do in real NSE sectoral indices.

    Query params:
      * start_time -- IST HH:MM, default 09:50
      * end_time   -- IST HH:MM, default current time
      * date       -- YYYY-MM-DD, default today

    Each sector row: { sector, strength, rank, up_count, down_count,
                       neutral_count, stock_count, stocks: [...] }
    Each stock row:  { symbol, pct_change, weight_pct, start_price, end_price }
    """
    from collections import defaultdict
    from datetime import date as _date
    from datetime import datetime
    from datetime import time as _time

    from app.core.sector_weights import DEFAULT_MCAP, MARKET_CAP
    from app.core.timeframes import IST
    from app.db.repository import load_candle_price_range

    now_ist = datetime.now(IST)

    trade_date: _date
    if date:
        try:
            trade_date = _date.fromisoformat(date)
        except ValueError:
            raise HTTPException(400, f"Invalid date '{date}', expected YYYY-MM-DD")
    else:
        trade_date = now_ist.date()

    def _parse_time(val: str, label: str) -> _time:
        try:
            return _time.fromisoformat(val)
        except ValueError:
            raise HTTPException(400, f"Invalid {label} '{val}', expected HH:MM")

    t_start = _parse_time(start_time, "start_time")
    t_end = _parse_time(end_time, "end_time") if end_time else now_ist.time()

    if t_start >= t_end:
        raise HTTPException(400, "start_time must be before end_time")

    from_dt = to_ist(datetime.combine(trade_date, t_start))
    to_dt = to_ist(datetime.combine(trade_date, t_end))

    prices = await load_candle_price_range(trade_date, from_dt, to_dt)
    if not prices:
        raise HTTPException(404, "No candle data found for the specified range")

    pct_by_symbol: dict[str, float] = {
        sym: (end - start) / start * 100 for sym, (start, end) in prices.items() if start > 0
    }

    orch = _orch(request)
    sector_symbols: dict[str, list[str]] = defaultdict(list)
    for inst in orch.instruments:
        if inst.sector != UNASSIGNED:
            sector_symbols[inst.sector].append(inst.symbol)

    sectors = []
    for sector, symbols in sector_symbols.items():
        active = [s for s in symbols if s in pct_by_symbol]
        if not active:
            continue

        total_mcap = sum(MARKET_CAP.get(s, DEFAULT_MCAP) for s in active)
        strength = 0.0
        up = down = neutral = 0
        stock_rows = []

        for sym in active:
            mcap = MARKET_CAP.get(sym, DEFAULT_MCAP)
            w = mcap / total_mcap
            pct = pct_by_symbol[sym]
            strength += w * pct
            if pct > 0:
                up += 1
            elif pct < 0:
                down += 1
            else:
                neutral += 1
            start_p, end_p = prices[sym]
            stock_rows.append(
                {
                    "symbol": sym,
                    "pct_change": round(pct, 2),
                    "weight_pct": round(w * 100, 2),
                    "start_price": round(start_p, 2),
                    "end_price": round(end_p, 2),
                }
            )

        stock_rows.sort(key=lambda x: x["pct_change"], reverse=True)
        sectors.append(
            {
                "sector": sector,
                "strength": round(strength, 2),
                "up_count": up,
                "down_count": down,
                "neutral_count": neutral,
                "stock_count": len(active),
                "stocks": stock_rows,
            }
        )

    sectors.sort(key=lambda x: x["strength"], reverse=True)
    for i, s in enumerate(sectors):
        s["rank"] = i + 1

    return {
        "trade_date": trade_date.isoformat(),
        "start_time": start_time,
        "end_time": end_time or now_ist.strftime("%H:%M"),
        "sector_count": len(sectors),
        "sectors": sectors,
    }


@router.get("/sector-performance", tags=["Market"])
async def sector_performance(
    request: Request,
    date: str | None = None,
    interval: str | None = "30m",
):
    """Intraday sector % change (strength) at 30-min intervals.

    Returns 13 timesteps from 09:15 to 15:15, one value per sector per slot.
    Values are the sector strength score (0-100 float) from sector_scope_snapshot.
    """
    from datetime import date as _date_t

    today = datetime.now(_IST).date()
    if date:
        try:
            trade_date = _date_t.fromisoformat(date)
        except ValueError:
            raise HTTPException(
                400,
                detail={
                    "error": True,
                    "code": "INVALID_DATE",
                    "message": "date must be YYYY-MM-DD",
                },
            )
    else:
        trade_date = today

    sm = get_sessionmaker()
    async with sm() as db:
        snap_rows = (
            (
                await db.execute(
                    select(SectorScopeSnapshot)
                    .where(SectorScopeSnapshot.trade_date == trade_date)
                    .order_by(SectorScopeSnapshot.captured_at)
                )
            )
            .scalars()
            .all()
        )

    timesteps = _TIMESTEPS  # 13 slots defined near the OI analytics section

    # Group rows by sector, then assign each to a 30-min slot.
    # Slot index: floor((minutes_since_0915) / 30), clamped 0..12.
    def _slot(dt: datetime) -> int:
        t = dt.astimezone(_IST)
        mins = (t.hour * 60 + t.minute) - (9 * 60 + 15)
        return max(0, min(12, mins // 30))

    # sector → {slot_index: last_strength_value}
    from collections import defaultdict

    sector_slots: dict[str, dict[int, float]] = defaultdict(dict)
    sector_meta: dict[str, tuple[float, int]] = {}  # sector -> (latest_strength, latest_rank)

    for row in snap_rows:
        si = _slot(row.captured_at)
        sector_slots[row.sector][si] = float(row.strength)
        sector_meta[row.sector] = (float(row.strength), int(row.rank))

    # Forward-fill slots with last known value.
    def _fill(slot_map: dict[int, float]) -> list[float]:
        filled: list[float] = []
        last = 0.0
        for i in range(13):
            if i in slot_map:
                last = slot_map[i]
            filled.append(round(last, 2))
        return filled

    orch = _orch(request)
    # Collect known sectors from instruments as a fallback ordering.
    known_sectors = dict.fromkeys(i.sector for i in orch.instruments if i.sector != UNASSIGNED)

    result_sectors = []
    for sector in sector_slots.keys() or known_sectors.keys():
        latest_strength, latest_rank = sector_meta.get(sector, (0.0, 0))
        result_sectors.append(
            {
                "id": sector_id(sector),
                "name": sector.title(),
                "strength": int(latest_strength),
                "values": _fill(sector_slots.get(sector, {})),
            }
        )

    result_sectors.sort(key=lambda s: s["strength"], reverse=True)

    return {
        "date": trade_date.isoformat(),
        "timesteps": list(timesteps),
        "sectors": result_sectors,
    }


# Sector Flux in-process state (one server process on Render):
#   _SF_RESP      finished responses, already JSON-encoded and gzipped: every open page
#                 polls, and encoding ~60k numbers per request blocked the event loop
#   _SF_GRID      the session on screen as compact minute arrays. Read from the DB once,
#                 then topped up from the candle books in RAM; re-read every
#                 _SF_FULL_SECONDS to pick up candles repaired in the DB
#   _SF_LAST      the base and newest reading of every stock, for /sector-flux/live
#   _SF_DAY       per trade_date: closes of the session before, average volumes and the
#                 usual volume curve -- they do not change during the day
#   _SF_OFFICIAL  per trade_date: the exchange's previous closes, seen on live quotes and
#                 kept in system_settings, so the numbers do not shift to another base
#                 when quotes stop after the close or the server restarts
_SF_RESP: dict[str, dict] = {}
_SF_GRID: dict[str, object] = {}
_SF_LAST: dict[str, object] = {}
_SF_DAY: dict[object, tuple] = {}
_SF_OFFICIAL: dict[object, dict[str, float]] = {}
_SF_OFFICIAL_SAVED: dict[object, dict[str, float]] = {}
_SF_CLOSE: dict[object, dict[str, float]] = {}   # per trade_date: the official closing prices
_SF_CLOSE_LOGGED: set = set()
_SF_PREV_DAY: dict[object, dict] = {}              # per trade_date: the sectors at the close before
_SF_LOCK = None         # asyncio.Lock, created on first use (inside the running loop)
_SF_REFRESH = None      # the running background refresh, if any
_SF_FULL_SECONDS = 600.0
_SF_STALE_OK = 90.0     # an expired answer this fresh is served while a new one is built


@router.get("/sector-flux", tags=["Market"])
async def sector_flux(request: Request, date: str | None = None):
    """The whole session on a 5-minute grid, per sector and per stock (Sector Flux page).

    Query: ``date`` YYYY-MM-DD. Without it: today, or the most recent session that
    has candles (e.g. Friday's on a weekend), so the page is never blank off-hours.

    Response::

        { trade_date, times: ["09:15", ... "15:30"], latest_slot, market_closed, phase,
          updated_at, rev, benchmark: {name, d1} | null,
          sectors: [{name, series, advancing, declining}],          # % vs previous close
          stocks:  {sector: [{symbol, name, prev_close, ltp[], change[], volume[],
                              avg_volume?, volume_ratio?[]}]} }

    Every array runs from 09:15 to ``latest_slot``. See ``app/engine/sector_flux.py``.
    ``rev`` changes only when the content does; it is also the ETag, so an unchanged
    answer is a 304.
    """
    from datetime import date as _date_t

    from fastapi import Response

    if date is not None:
        try:
            _date_t.fromisoformat(date)
        except ValueError:
            raise HTTPException(400, f"Invalid date '{date}', expected YYYY-MM-DD")
    entry = await _sector_flux_entry(request, date)
    headers = {"ETag": entry["etag"], "Cache-Control": "private, no-cache", "Vary": "Accept-Encoding"}
    if entry["etag"] in request.headers.get("if-none-match", ""):
        return Response(status_code=304, headers=headers)
    if "gzip" in request.headers.get("accept-encoding", ""):
        return Response(entry["gz"], media_type="application/json",
                        headers={**headers, "Content-Encoding": "gzip"})
    import gzip
    return Response(gzip.decompress(entry["gz"]), media_type="application/json", headers=headers)


async def _sector_flux_entry(request: Request, date: str | None) -> dict:
    """The cached answer for ``date``; builds it when there is none. A recently expired
    one is returned at once while its replacement is built in the background."""
    import asyncio
    import time as _mono

    global _SF_LOCK, _SF_REFRESH
    if _SF_LOCK is None:
        _SF_LOCK = asyncio.Lock()
    key = date or "latest"
    hit = _SF_RESP.get(key)
    now = _mono.monotonic()
    if hit and hit["expires"] > now:
        return hit

    async def build() -> dict:
        async with _SF_LOCK:
            cur = _SF_RESP.get(key)               # another request may have just built it
            if cur and cur["expires"] > _mono.monotonic():
                return cur
            entry = await _sector_flux_build(request, date)
            _SF_RESP[key] = entry
            if len(_SF_RESP) > 4:                 # a few explicit dates at most
                for k in sorted(_SF_RESP, key=lambda k: _SF_RESP[k]["expires"])[:-4]:
                    if k != "latest":
                        _SF_RESP.pop(k, None)
            return entry

    today = datetime.now(_IST).date().isoformat()
    if hit and hit["trade_date"] == today and now - hit["expires"] <= _SF_STALE_OK:
        if _SF_REFRESH is None or _SF_REFRESH.done():
            async def refresh():
                try:
                    await build()
                except Exception:
                    logging.getLogger(__name__).exception("sector-flux: refresh failed")
            _SF_REFRESH = asyncio.create_task(refresh())
        return hit
    return await build()


async def _sf_load_grid(db, trade_date, symbols):
    """The session's 1-minute candles from the DB, a few stocks at a time (a whole day
    in one result is ~78k rows, tens of MB on a 512 MB server)."""
    import asyncio

    from app.db.models import Candle1m
    from app.engine.sector_flux import DayGrid

    grid = DayGrid()
    symbols = sorted(symbols)
    for i in range(0, len(symbols), 40):
        rows = (
            await db.execute(
                select(Candle1m.symbol, Candle1m.start, Candle1m.open, Candle1m.close, Candle1m.volume)
                .where(Candle1m.trade_date == trade_date, Candle1m.symbol.in_(symbols[i:i + 40]))
            )
        ).all()
        await asyncio.to_thread(grid.add_rows, rows)
    return grid


def _sf_top_up(orch, grid, trade_date) -> None:
    """Add the newest minutes from the candle books (RAM), which are ahead of the DB."""
    from app.engine.sector_flux import OPEN_MIN

    back = max(0, OPEN_MIN + grid.newest - 15)      # 15 minutes back: late pieces and repairs
    since = time(back // 60, back % 60) if grid.newest >= 15 else time(9, 14)
    for symbol, book in list(orch.books.items()):
        if book.trading_date == trade_date:
            grid.add_rows((symbol, c.start, c.open, c.close, c.volume) for c in book.minutes_after(since))


async def _sf_day(db, trade_date) -> tuple:
    """(stored closes of the session before, average full-day volumes, volume curve, the last
    prices of the session before in continuous trading)."""
    from sqlalchemy import func

    from app.db.models import Candle1m
    from app.db.repository import traded_only
    from app.engine.sector_flux import closing_prices, last_trades, volume_curve

    day = _SF_DAY.get(trade_date)
    if day is not None:
        return day
    closes: dict[str, float] = {}
    avg_volume: dict[str, float] = {}
    curve = None
    trades: dict[str, float] = {}
    prev_date = (
        await db.execute(select(func.max(Candle1m.trade_date)).where(
            Candle1m.trade_date < trade_date, traded_only(Candle1m.trade_date)))
    ).scalar_one_or_none()
    if prev_date is not None:
        late = to_ist(datetime.combine(prev_date, time(14, 0)))      # the afternoon is enough
        rows = (
            await db.execute(
                select(Candle1m.symbol, Candle1m.start, Candle1m.close)
                .where(Candle1m.trade_date == prev_date, Candle1m.start >= late)
            )
        ).all()
        closes, trades = closing_prices(rows), last_trades(rows)
        per_sym: dict[str, dict] = {}                    # {symbol: {session: shares}}
        for sym, d, vol in (
            await db.execute(
                select(Candle1m.symbol, Candle1m.trade_date, func.sum(Candle1m.volume))
                .where(Candle1m.trade_date < trade_date)
                .group_by(Candle1m.symbol, Candle1m.trade_date)
            )
        ).all():
            if vol:
                per_sym.setdefault(sym, {})[d] = float(vol)
        on_file = {d.isoformat(): d for days in per_sym.values() for d in days}
        for sym, days in (await _sf_volumes(trade_date)).items():     # stocks new in F&O
            for iso, vol in days.items():
                if vol and iso in on_file:
                    per_sym.setdefault(sym, {}).setdefault(on_file[iso], float(vol))
        avg_volume = {s: sum(v.values()) / len(v) for s, v in per_sym.items()}
        # traded value per minute over all stocks: ~385 rows per earlier session
        curve = volume_curve((
            await db.execute(
                select(Candle1m.start, func.sum(Candle1m.volume * Candle1m.close))
                .where(Candle1m.trade_date < trade_date)
                .group_by(Candle1m.start)
            )
        ).all())
        from app.engine.sector_flux import MAX_CLOSE_GAP

        for sym, px in (await _sf_close(prev_date)).items():
            if sym in closes and abs(px / closes[sym] - 1) <= MAX_CLOSE_GAP:
                closes[sym] = px
    _SF_DAY[trade_date] = (closes, avg_volume, curve, trades)
    for k in sorted(_SF_DAY)[:-3]:     # keep the last few sessions only
        _SF_DAY.pop(k, None)
    return _SF_DAY[trade_date]


async def _sf_volumes(trade_date) -> dict[str, dict[str, float]]:
    """Earlier volumes of the stocks that had no candles of ours yet (from the broker)."""
    from app.services import day_volumes

    try:
        return await day_volumes.load(trade_date)
    except Exception:
        logging.getLogger(__name__).exception("sector-flux: earlier volumes unreadable")
        return {}


async def _sf_close(trade_date) -> dict[str, float]:
    """The official closing prices of a finished session; {} when they are not known (yet)."""
    from app.services import day_close

    closes = _SF_CLOSE.get(trade_date)
    if closes is None:
        try:
            closes = await day_close.load(trade_date)
        except Exception:
            logging.getLogger(__name__).exception("sector-flux: official closes unreadable")
            closes = {}
        if closes:                                 # none yet: looked up again on the next build
            _sf_keep_close(trade_date, closes)
    return closes


def _sf_keep_close(trade_date, closes: dict[str, float]) -> None:
    _SF_CLOSE[trade_date] = closes
    for k in sorted(_SF_CLOSE)[:-3]:
        _SF_CLOSE.pop(k, None)


async def _sf_prev_day(trade_date, sector_of: dict[str, str], official: dict[str, float]) -> dict | None:
    """How the sectors closed on the session before: {"date", "change": {sector: %}}; None when unknown.

    From saved exchange prices: that day's official closes (else today's previous closes,
    which are the same prices) against the previous closes of that day."""
    import json

    from app.core.timeframes import last_trading_day
    from app.db import repository
    from app.engine.sector_flux import closing_change

    hit = _SF_PREV_DAY.get(trade_date)
    if hit is not None:
        return hit
    log = logging.getLogger(__name__)
    prev = last_trading_day(trade_date - timedelta(days=1))
    try:
        bases = json.loads(await repository.get_system_setting(f"sfprev:{prev.isoformat()}", "") or "{}")
        change = closing_change(await _sf_close(prev) or official, bases, sector_of)
    except Exception:
        log.exception("sector-flux: the close of %s is unreadable", prev)
        return None
    if not change:                                 # not cached: looked up again on the next build
        return None
    out = _SF_PREV_DAY[trade_date] = {"date": prev.isoformat(), "change": change}
    for k in sorted(_SF_PREV_DAY)[:-3]:
        _SF_PREV_DAY.pop(k, None)
    log.info("sector-flux: sectors at the close of %s: %s", prev, ", ".join(
        f"{s} {v:+.2f}" for s, v in sorted(change.items(), key=lambda x: -x[1])))
    return out


async def show_day_volumes(app, trade_date) -> None:
    """New stocks' earlier volumes are in: rebuild the page's answer with them."""
    from types import SimpleNamespace

    _SF_DAY.pop(trade_date, None)
    _SF_RESP.pop("latest", None)
    await _sector_flux_entry(SimpleNamespace(app=app), None)


async def show_day_close(app, trade_date, closes: dict[str, float]) -> None:
    """The closing auction's prices are in: rebuild the page's answer with them."""
    from types import SimpleNamespace

    _sf_keep_close(trade_date, closes)
    _SF_RESP.pop("latest", None)
    await _sector_flux_entry(SimpleNamespace(app=app), None)


def _sf_log_close(trade_date, before: dict, after: dict) -> None:
    """One line per session: what the official close changed against our last candle."""
    def last(out):
        return {st["symbol"]: st["ltp"][-1] for lst in out["stocks"].values() for st in lst}

    old, new = last(before), last(after)
    was = {s["name"]: s["series"][-1] for s in before["sectors"]}
    moved = sorted((s for s in new if old.get(s) and new[s] != old[s]), key=lambda s: -abs(new[s] / old[s] - 1))
    logging.getLogger(__name__).info(
        "sector-flux: official close %s changed %d of %d stocks | sector %% before > after: %s | most moved: %s"
        " | strength: %s",
        trade_date, len(moved), len(new),
        ", ".join(f"{s['name']} {was.get(s['name'], 0):+.2f} > {s['series'][-1]:+.2f}" for s in after["sectors"]),
        ", ".join(f"{s} {old[s]} > {new[s]}" for s in moved[:8]) or "none",
        ", ".join(f"{s['name']} {s['strength'][-1]:+d}" for s in after["sectors"]))


def _sf_quotes(request: Request) -> dict:
    """Fresh live quotes from RAM; {} when there are none."""
    reader = getattr(request.app.state.data_source, "live_stock_quotes", None)
    try:
        return reader() if reader else {}
    except Exception:
        logging.getLogger(__name__).exception("sector-flux: live quotes unavailable")
        return {}


async def _sf_official(request: Request, trade_date, now: datetime, symbols) -> dict[str, float]:
    """{symbol: the exchange's previous close} for ``trade_date``: saved ones, plus what the
    live quotes carry today. Taken from quotes only before 15:30: once the auction has set
    today's close, the same field may already hold that instead."""
    import json

    from app.db import repository

    log = logging.getLogger(__name__)
    key = f"sfprev:{trade_date.isoformat()}"
    official = _SF_OFFICIAL.get(trade_date)
    if official is None:
        try:
            saved = json.loads(await repository.get_system_setting(key, "") or "{}")
            official = {s: float(v) for s, v in saved.items() if v and float(v) > 0}
        except Exception:
            log.exception("sector-flux: saved previous closes unreadable")
            return {}                              # not cached: tried again on the next build
        _SF_OFFICIAL[trade_date] = official
        _SF_OFFICIAL_SAVED[trade_date] = dict(official)
        for k in sorted(_SF_OFFICIAL)[:-3]:
            _SF_OFFICIAL.pop(k, None)
            _SF_OFFICIAL_SAVED.pop(k, None)
    if trade_date == now.date() and time(9, 15) <= now.time() < time(15, 30):
        for sym, q in _sf_quotes(request).items():
            if sym in symbols and (q.get("close") or 0.0) > 0:
                official[sym] = round(float(q["close"]), 2)
        # nearly every stock has ticked: save (once a day in practice)
        if official != _SF_OFFICIAL_SAVED.get(trade_date) and len(official) >= 0.8 * len(symbols):
            try:
                await repository.set_system_setting(key, json.dumps(official))
                await repository.prune_system_settings("sfprev:", days=8)
                first = not _SF_OFFICIAL_SAVED.get(trade_date)
                _SF_OFFICIAL_SAVED[trade_date] = dict(official)
                if first:
                    await _sf_check_close(trade_date, official)
            except Exception:
                log.exception("sector-flux: previous closes not saved")
    return official


async def _sf_check_close(trade_date, official: dict[str, float]) -> None:
    """The exchange's previous close is the final word on the closes we took last evening."""
    from app.core.timeframes import last_trading_day

    prev = last_trading_day(trade_date - timedelta(days=1))
    ours = await _sf_close(prev)
    both = [s for s in ours if s in official]
    off = [s for s in both if abs(ours[s] / official[s] - 1) > 0.0005]
    if both:
        logging.getLogger(__name__).info(
            "sector-flux: our close of %s equals the exchange's on %d of %d stocks%s", prev, len(both) - len(off),
            len(both), "".join(f"; {s} {ours[s]} vs {official[s]}" for s in off[:5]))


def _sf_benchmark(orch) -> dict | None:
    d1 = orch.index_pct.get("NIFTY 50")
    if d1 is None or abs(float(d1)) >= 15:           # an index day move beyond 15% is bad data
        return None
    return {"name": "NIFTY 50", "d1": round(float(d1), 2)}


async def _sector_flux_build(request: Request, date: str | None) -> dict:
    import asyncio
    import gzip
    import hashlib
    import json
    import time as _mono
    from datetime import date as _date_t

    from sqlalchemy import func

    from app.db.models import Candle1m
    from app.db.repository import traded_only
    from app.engine.sector_flux import build_sector_flux, session_phase

    now = datetime.now(_IST)
    today, shown = now.date(), session_day(now)
    orch = _orch(request)
    if not orch.instruments:                          # the server has just started
        raise HTTPException(503, "The server is starting up, please wait a moment.",
                            headers={"Retry-After": "5"})
    sector_of = {inst.symbol: inst.sector for inst in orch.instruments}
    names = {inst.symbol: inst.name for inst in orch.instruments}

    sm = get_sessionmaker()
    async with sm() as db:
        if date is not None:
            trade_date = _date_t.fromisoformat(date)
        elif any(book.trading_date == today for book in list(orch.books.values())):
            trade_date = today
        else:
            # the latest session on file (weekend / before the open)
            trade_date = (
                await db.execute(select(func.max(Candle1m.trade_date)).where(
                    Candle1m.trade_date <= shown, traded_only(Candle1m.trade_date)))
            ).scalar_one_or_none() or shown

        keep = _SF_GRID if _SF_GRID.get("trade_date") == trade_date else {}
        grid = keep.get("grid")
        if grid is None or _mono.monotonic() - keep["full_at"] > _SF_FULL_SECONDS:
            try:
                grid = await _sf_load_grid(db, trade_date, sector_of)
            except Exception:
                if grid is None:
                    raise
                logging.getLogger(__name__).exception("sector-flux: re-read failed, keeping the last candles")
            if date is None:
                _SF_GRID.update({"trade_date": trade_date, "grid": grid, "full_at": _mono.monotonic()})
        prev_close, avg_volume, curve, last_trade = await _sf_day(db, trade_date)
    official = await _sf_official(request, trade_date, now, sector_of)
    over = trade_date < today or session_phase(now) == "closed"
    day_close = await _sf_close(trade_date) if over else {}
    prev_day = await _sf_prev_day(trade_date, sector_of, official)

    phase = session_phase(now) if trade_date == today else "closed"
    benchmark = _sf_benchmark(orch) if trade_date == shown else None
    updated = orch.state.updated_at

    def fold() -> tuple[dict, dict]:
        # pure CPU: kept off the event loop, JSON and gzip included
        if trade_date == today:
            _sf_top_up(orch, grid, trade_date)
        out = build_sector_flux(grid, prev_close, sector_of, names, avg_volume, official, curve, day_close, last_trade)
        if day_close and trade_date not in _SF_CLOSE_LOGGED:
            _SF_CLOSE_LOGGED.add(trade_date)
            _sf_log_close(trade_date, build_sector_flux(grid, prev_close, sector_of, official=official), out)
        body = {
            "trade_date": trade_date.isoformat(),
            "market_closed": phase == "closed",
            "phase": phase,
            "benchmark": benchmark,
            "prev_day": prev_day,
            **out,
        }
        rev = hashlib.sha1(json.dumps(body, separators=(",", ":")).encode()).hexdigest()[:16]
        body["rev"] = rev
        body["updated_at"] = to_ist(updated).isoformat() if updated else None
        gz = gzip.compress(json.dumps(body, separators=(",", ":")).encode(), 5)
        if trade_date == today:
            stocks = [st for lst in out["stocks"].values() for st in lst]
            _SF_LAST.update({
                "trade_date": trade_date,
                "bases": {st["symbol"]: st["prev_close"] for st in stocks},
                "last": {st["symbol"]: (st["ltp"][-1], st["change"][-1])
                         for st in stocks if st["change"][-1] is not None},
                "opening": {
                    "stocks": {st["symbol"]: st["change"][0] for st in stocks},
                    "sectors": {s["name"]: s["series"][0] for s in out["sectors"]},
                    "volume": {st["symbol"]: (st.get("volume_ratio") or [None])[-1] for st in stocks},
                },
            })
        return {"trade_date": body["trade_date"], "latest_slot": out["latest_slot"],
                "etag": f'W/"{rev}"', "gz": gz}

    entry = await asyncio.to_thread(fold)
    # live: 20 s; today after the last prints (15:45): 2 min; an earlier session: 30 min,
    # but on a trading day only until the first candles of the new one are due
    ttl = 20.0 if now.time() < time(15, 45) else 120.0
    if trade_date < today:
        to_open = (datetime.combine(today, time(9, 16)) - now.replace(tzinfo=None)).total_seconds()
        ttl = max(20.0, min(1800.0, to_open)) if is_trading_day(today) else 1800.0
    entry["expires"] = _mono.monotonic() + ttl
    return entry


@router.get("/sector-flux/live", tags=["Market"])
async def sector_flux_live(request: Request):
    """Every stock and sector right now, for the Sector Flux page's live point.

    Cheap: the newest prices from the Angel WS quotes in RAM (or the newest 1-minute
    closes if the WS has nothing fresh), against the same previous closes the
    /api/sector-flux history uses. The page polls it every few seconds and puts it on
    the newest 5-minute slot. Runs to 15:40, so the closing auction's price is shown.

    Response: { live, trade_date, slot, phase, as_of, delay_s, source: "ws" | "minute",
                benchmark: {name, d1} | null,
                stocks: {symbol: {ltp, change}},
                sectors: {name: {change, advancing, declining, count}} }
    ``live`` is false outside market hours or when the newest session is not today.
    ``as_of`` is the exchange time of the newest price; ``delay_s`` how far behind the
    clock that is (null when unknown).
    """
    from app.engine.sector_flux import SLOTS, live_snapshot, session_phase, slot_of

    entry = await _sector_flux_entry(request, None)     # cached; also refreshes the bases
    now = datetime.now(_IST)
    out = {"live": False, "trade_date": entry["trade_date"], "slot": entry["latest_slot"],
           "phase": session_phase(now) if entry["trade_date"] == now.date().isoformat() else "closed",
           "as_of": None, "delay_s": None, "source": None, "benchmark": None, "stocks": {}, "sectors": {}}
    if entry["trade_date"] != now.date().isoformat() or not (time(9, 15) <= now.time() <= time(15, 40)):
        return out

    orch = _orch(request)
    source = request.app.state.data_source
    sector_of = {inst.symbol: inst.sector for inst in orch.instruments}
    quotes = _sf_quotes(request)
    if quotes:
        prices = {s: q["ltp"] for s, q in quotes.items()}
        as_of, src = max(q["as_of"] for q in quotes.values()), "ws"
        # quotes are stamped when processed; a busy server processes them late
        try:
            lag = source.ws_health().get("stock_tick_lag_s")
        except Exception:
            lag = None
        if lag and lag > 0:
            as_of -= timedelta(seconds=float(lag))
    else:
        prices = {s: p for s, p in orch.last_prices.items() if p and p > 0}
        as_of, src = orch.last_candle_at, "minute"
    if not prices:
        return out

    last = _SF_LAST if _SF_LAST.get("trade_date") == now.date() else {}
    slot = slot_of(now)
    # in the first five minutes nothing has moved since 09:15 yet: no strength to work out
    snap = live_snapshot(prices, last.get("bases", {}), sector_of, last.get("last"),
                         last.get("opening") if slot else None)
    return {
        **out,
        "live": True,
        "slot": min(SLOTS - 1, slot if slot is not None else 0),
        "as_of": as_of.isoformat() if as_of else None,
        "delay_s": max(0, round((now - as_of).total_seconds())) if as_of else None,
        "source": src,
        "benchmark": _sf_benchmark(orch),
        **snap,
    }


@router.get("/feed-status", tags=["Market"])
async def feed_status(request: Request):
    """Live data-feed health: which source is active, when the last candle
    arrived, and whether the REST fallback is engaged.

    `source` is "websocket" normally, or "rest_fallback" when the watchdog has
    switched to REST polling because the WS stalled.
    """
    from app.core.timeframes import is_market_open

    orch = _orch(request)
    health = orch.feed_health()
    age = health["seconds_since_last_candle"]

    market_open = is_market_open()
    health["market_status"] = "open" if market_open else "closed"

    # A stale feed is only a PROBLEM during market hours. Outside hours there are
    # no ticks by design, so "healthy" reflects "closed, as expected" instead of
    # a false alarm the frontend would read as a failure.
    fresh = age is not None and age <= 120
    health["healthy"] = fresh if market_open else True
    return health




async def _fetch_nse_market_status() -> str | None:
    """Fetch live market status from NSE. Returns 'OPEN', 'CLOSED', 'PRE_OPEN', or None."""
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept": "application/json",
            }
            # NSE market status endpoint (unofficial)
            resp = await client.get(
                "https://www.nseindia.com/api/marketStatus",
                headers=headers
            )
            if resp.status_code == 200:
                data = resp.json()
                # NSE returns: [{"market": "Capital Market", "marketStatus": "Open", ...}, ...]
                for market in data:
                    if market.get("market") in ["Capital Market", "Equity", "F&O"]:
                        status = market.get("marketStatus", "").upper()
                        if status in ["OPEN", "CLOSED", "PRE_OPEN", "PRE-OPEN"]:
                            return "PRE_OPEN" if "PRE" in status else status
    except Exception:
        pass
    return None


# --- admin / replay control --------------------------------------------------


@router.post("/admin/run/{step}", tags=["Admin"])
async def admin_run(step: str, request: Request):
    """Manually run a pipeline step (handy in replay/testing)."""
    orch = _orch(request)
    steps = {
        "sector_scope": orch.run_sector_scope,
        "sp_initial": lambda: orch.run_sp(finalized=False),
        "sp_final": lambda: orch.run_sp(finalized=True),
        "breakout": orch.run_breakout_filter,
        "cz": orch.run_cz,
        "mpi": orch.run_mpi,
        "dmpe": orch.run_dmpe,
    }
    fn = steps.get(step)
    if fn is None:
        raise HTTPException(400, f"Unknown step '{step}'. One of {list(steps)}")
    fn()
    return {"ran": step, "updated_at": orch.state.updated_at}


@router.post("/admin/backfill", tags=["Admin"])
async def admin_backfill(request: Request, from_time: str = "09:15", to_time: str | None = None):
    """Backfill real 1-minute OHLC via getCandleData and replay into the engine.

    Recovers candles missed during a WS outage (or to seed today's session).
    `from_time`/`to_time` are IST "HH:MM" for today; to_time defaults to now.
    Then re-runs the pipeline so SP/breakout/CZ reflect the recovered data.
    """
    from datetime import datetime

    from app.core.timeframes import IST

    source = request.app.state.data_source
    if not hasattr(source, "fetch_historical_candles"):
        raise HTTPException(400, "Backfill only available in live mode.")

    orch = _orch(request)
    now = datetime.now(IST)

    def _at(hhmm: str) -> datetime:
        h, m = map(int, hhmm.split(":"))
        return now.replace(hour=h, minute=m, second=0, microsecond=0)

    frm = _at(from_time)
    to = _at(to_time) if to_time else now

    # Memory-safe: ingest each stock's candles via the callback (no big list).
    def _ingest(candles):
        for c in candles:
            orch.ingest_minute(c, source="backfill")

    total = await source.fetch_historical_candles(frm, to, on_candles=_ingest)

    # Re-run the pipeline so the recovered candles take effect immediately.
    # SP is "finalized" (1H rank) once the first hour has closed (>= 10:15 IST).
    from app.core.timeframes import SP_SNAPSHOTS, Timeframe

    finalized = now.time() >= SP_SNAPSHOTS[Timeframe.H1]
    orch.run_sector_scope()
    orch.run_sp(finalized=finalized)
    orch.run_breakout_filter()
    orch.run_cz()

    return {
        "backfilled_candles": total,
        "from": frm.isoformat(),
        "to": to.isoformat(),
        "updated_at": orch.state.updated_at,
    }


_CHART_TIMEFRAMES: dict[str, int] = {
    "1m": 1,
    "3m": 3,
    "5m": 5,
    "15m": 15,
    "30m": 30,
    "1h": 60,
}


@router.get("/candles/{symbol}", tags=["Charts"])
async def stock_candles(
    symbol: str,
    request: Request,
    tf: str = Query("5m", description="Chart timeframe"),
    date: str | None = Query(None, description="YYYY-MM-DD; defaults to today (IST)"),
):
    """OHLCV candles for one symbol, aggregated from stored 1-minute data.

    Higher timeframes (3m/5m/15m/30m/1h) are computed on the fly from the
    candle_1m table using MARKET_OPEN-anchored buckets. `prev_day` high/low (for
    the previous session's markers) and the day's `opening_range` are included so
    the chart needs only one request. Today only -- no historical persistence.
    """
    minutes = _CHART_TIMEFRAMES.get((tf or "").lower())
    if minutes is None:
        raise HTTPException(
            400,
            detail={
                "error": True,
                "code": "INVALID_TIMEFRAME",
                "message": f"tf must be one of: {', '.join(_CHART_TIMEFRAMES)}",
            },
        )

    symbol = symbol.upper().strip()
    if not symbol:
        raise HTTPException(
            400, detail={"error": True, "code": "EMPTY_SYMBOL", "message": "symbol is required"}
        )

    from datetime import date as _date

    from app.db.repository import (
        load_prev_day_high_low,
        load_symbol_day_candles,
        load_symbol_latest_candles,
    )
    from app.engine.aggregator import aggregate_timeframe
    from app.models.domain import Candle

    if date:
        try:
            trade_date = _date.fromisoformat(date)
        except ValueError:
            raise HTTPException(
                400,
                detail={
                    "error": True,
                    "code": "INVALID_DATE",
                    "message": "date must be YYYY-MM-DD",
                },
            )
    else:
        trade_date = session_day()      # the last session until the next one opens

    requested_date = trade_date if date else datetime.now(_IST).date()
    candles = await load_symbol_day_candles(symbol, trade_date)
    is_previous_session = trade_date != requested_date
    # Only the default "today" view falls back; an explicit ?date= stays strict.
    if not candles and not date:
        session_date, candles = await load_symbol_latest_candles(symbol, trade_date)
        if candles and session_date is not None:
            trade_date = session_date
            is_previous_session = session_date != requested_date
    if not candles:
        raise HTTPException(404, f"No candle data for {symbol} on {requested_date.isoformat()}")

    def _to_payload(c: Candle) -> dict:
        return {
            "time": int(c.start.timestamp()),
            "open": round(c.open, 2),
            "high": round(c.high, 2),
            "low": round(c.low, 2),
            "close": round(c.close, 2),
            "volume": round(c.volume, 0),
        }

    agg = aggregate_timeframe(candles, minutes)
    payload = [_to_payload(c) for c in agg]
    prev = await load_prev_day_high_low(symbol, trade_date)

    return {
        "symbol": symbol,
        "tf": (tf or "5m").lower(),
        "trade_date": trade_date.isoformat(),
        "requested_date": requested_date.isoformat(),
        "is_previous_session": is_previous_session,
        "prev_day": {"high": round(prev[0], 2), "low": round(prev[1], 2)} if prev else None,
        "opening_range": payload[0] if payload else None,
        "candles": payload,
    }


@router.get("/ops/angel")
async def angel_ops(request: Request) -> dict:
    """Angel data-collection health in one view: REST router load per account
    and endpoint, today's bucket ledger (complete / partial / missed), data
    freshness per dataset, the recovery queue and the WebSocket feed. Never
    includes credentials (client ids masked)."""
    from datetime import datetime as _dt, timedelta as _td

    from app.core.config import get_settings
    from app.core.timeframes import IST
    from app.db import ops_repo

    source = request.app.state.data_source
    out: dict = {"router": None, "websocket": None, "buckets": None,
                 "freshness_s": None, "recovery_queue": None, "calls_last_hour": None}
    if hasattr(source, "rest_snapshot"):
        out["router"] = source.rest_snapshot()
    if hasattr(source, "ws_health"):
        out["websocket"] = source.ws_health()
    if get_settings().persistence_enabled:
        now = _dt.now(IST)
        for key, coro in (
            ("buckets", ops_repo.bucket_summary(now.date())),
            ("freshness_s", ops_repo.freshness(now)),
            ("recovery_queue", ops_repo.failed_fetch_counts()),
            ("calls_last_hour", ops_repo.request_log_summary(now - _td(hours=1))),
        ):
            try:
                out[key] = await coro
            except Exception as e:  # noqa: BLE001 -- one failing table must not hide the rest
                out[key] = {"error": repr(e)[:200]}
    return out
