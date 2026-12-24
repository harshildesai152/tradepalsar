"""TradingView-style multi-watchlist API.

Endpoints
---------
GET    /api/watchlists                          list all watchlists + their symbols
POST   /api/watchlists                          create a new watchlist
PATCH  /api/watchlists/{id}                     rename or set as default
DELETE /api/watchlists/{id}                     delete (guards: can't delete last one)

POST   /api/watchlists/{id}/symbols             add symbol to watchlist
DELETE /api/watchlists/{id}/symbols/{symbol}    remove symbol
PATCH  /api/watchlists/{id}/reorder            bulk-update sort_order (drag-drop)

GET    /api/watchlists/star/{symbol}            membership across all watchlists (star dropdown)
POST   /api/watchlists/star/{symbol}            toggle in default (or ?watchlist_id=N) watchlist
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.routes.auth import get_current_user
from app.core.sector_map import stock_sectors
from app.db import models
from app.db.session import get_sessionmaker

router = APIRouter(prefix="/api", tags=["Watchlist"])


# ── formatters ─────────────────────────────────────────────────────────────

def _fmt_entry(e: models.WatchlistEntry) -> dict[str, Any]:
    return {
        "symbol":     e.symbol,
        "sector":     stock_sectors().get(e.symbol, e.sector),  # the saved one may be an old name
        "sort_order": e.sort_order,
        "added_at":   e.added_at.isoformat() if e.added_at else None,
    }


def _fmt_list(wl: models.Watchlist, entries: list[models.WatchlistEntry]) -> dict[str, Any]:
    return {
        "id":         wl.id,
        "name":       wl.name,
        "is_default": wl.is_default,
        "sort_order": wl.sort_order,
        "created_at": wl.created_at.isoformat(),
        "count":      len(entries),
        "symbols":    [_fmt_entry(e) for e in sorted(entries, key=lambda x: (x.sort_order, x.added_at or datetime.min))],
    }


# ── shared helpers ─────────────────────────────────────────────────────────

async def _get_or_create_default(s, user_email: str) -> models.Watchlist:
    wl = (await s.execute(
        select(models.Watchlist).where(
            models.Watchlist.user_email == user_email,
            models.Watchlist.is_default.is_(True),
        )
    )).scalar_one_or_none()
    if wl is None:
        wl = models.Watchlist(
            user_email=user_email,
            name="My Watchlist",
            is_default=True,
            sort_order=0,
            created_at=datetime.now(timezone.utc),
        )
        s.add(wl)
        await s.flush()
    return wl


async def _require_watchlist(s, watchlist_id: int, user_email: str) -> models.Watchlist:
    wl = (await s.execute(
        select(models.Watchlist).where(
            models.Watchlist.id == watchlist_id,
            models.Watchlist.user_email == user_email,
        )
    )).scalar_one_or_none()
    if wl is None:
        raise HTTPException(404, detail={"error": True, "code": "WATCHLIST_NOT_FOUND",
                                         "message": "Watchlist not found"})
    return wl


# ── request bodies ─────────────────────────────────────────────────────────

class WatchlistCreate(BaseModel):
    name: str

class WatchlistUpdate(BaseModel):
    name: str | None = None
    is_default: bool | None = None

class SymbolAdd(BaseModel):
    symbol: str
    sort_order: int = 0

class ReorderItem(BaseModel):
    symbol: str
    sort_order: int


# ── Star routes MUST be defined before /{watchlist_id} to avoid shadowing ──

@router.get("/watchlists/star/{symbol}")
async def star_membership(
    symbol: str,
    user: models.User = Depends(get_current_user),
):
    """Return every watchlist with has_symbol flag — drives the star button dropdown."""
    symbol = symbol.upper()
    sm = get_sessionmaker()
    async with sm() as s:
        wls = (await s.execute(
            select(models.Watchlist)
            .where(models.Watchlist.user_email == user.email)
            .order_by(models.Watchlist.sort_order, models.Watchlist.created_at)
        )).scalars().all()
        if not wls:
            wl = await _get_or_create_default(s, user.email)
            await s.commit()
            wls = [wl]
        entries = (await s.execute(
            select(models.WatchlistEntry).where(
                models.WatchlistEntry.user_email == user.email,
                models.WatchlistEntry.symbol == symbol,
            )
        )).scalars().all()
        in_lists = {e.watchlist_id for e in entries}
    return [
        {
            "id":         wl.id,
            "name":       wl.name,
            "is_default": wl.is_default,
            "has_symbol": wl.id in in_lists,
        }
        for wl in wls
    ]


@router.post("/watchlists/star/{symbol}")
async def toggle_star(
    symbol: str,
    watchlist_id: int | None = Query(None),
    user: models.User = Depends(get_current_user),
):
    """Toggle symbol in the default watchlist (or ?watchlist_id=N for a specific one).
    Returns {in_watchlist, watchlist_id, watchlist_name} so the star icon updates instantly.
    """
    symbol = symbol.upper()
    sm = get_sessionmaker()
    async with sm() as s:
        wl = (
            await _require_watchlist(s, watchlist_id, user.email)
            if watchlist_id is not None
            else await _get_or_create_default(s, user.email)
        )
        await s.flush()

        existing = (await s.execute(
            select(models.WatchlistEntry).where(
                models.WatchlistEntry.watchlist_id == wl.id,
                models.WatchlistEntry.symbol == symbol,
            )
        )).scalar_one_or_none()

        if existing:
            await s.delete(existing)
            await s.commit()
            return {"in_watchlist": False, "watchlist_id": wl.id, "watchlist_name": wl.name}

        inst = (await s.execute(
            select(models.Instrument).where(models.Instrument.symbol == symbol)
        )).scalar_one_or_none()
        if inst is None or not inst.is_fo:
            raise HTTPException(404, detail={"error": True, "code": "SYMBOL_NOT_FOUND",
                                             "message": f"'{symbol}' not in F&O universe"})
        s.add(models.WatchlistEntry(
            user_email=user.email,
            watchlist_id=wl.id,
            symbol=symbol,
            sector=inst.sector,
            sort_order=0,
            added_at=datetime.now(timezone.utc),
        ))
        await s.commit()
        return {"in_watchlist": True, "watchlist_id": wl.id, "watchlist_name": wl.name}


# ── Watchlist CRUD ─────────────────────────────────────────────────────────

@router.get("/watchlists")
async def list_watchlists(
    request: Request,
    user: models.User = Depends(get_current_user),
):
    """All watchlists with their symbols + live SP/price for each stock."""
    sm = get_sessionmaker()
    async with sm() as s:
        wls = (await s.execute(
            select(models.Watchlist)
            .where(models.Watchlist.user_email == user.email)
            .order_by(models.Watchlist.sort_order, models.Watchlist.created_at)
        )).scalars().all()

        if not wls:
            wl = await _get_or_create_default(s, user.email)
            await s.commit()
            return [_fmt_list(wl, [])]

        entries = (await s.execute(
            select(models.WatchlistEntry)
            .where(models.WatchlistEntry.user_email == user.email)
        )).scalars().all()

        by_list: dict[int, list] = {wl.id: [] for wl in wls}
        for e in entries:
            if e.watchlist_id in by_list:
                by_list[e.watchlist_id].append(e)

        # WatchlistEntry.sector is a snapshot taken when the symbol was added and
        # defaults to "": today's sector list goes first (see _fmt_entry), and a
        # symbol in neither falls back to the instrument master. One extra query,
        # scoped to the symbols actually on screen.
        wl_symbols = {e.symbol for e in entries}
        sector_map: dict[str, str] = {}
        if wl_symbols:
            rows = (await s.execute(
                select(models.Instrument.symbol, models.Instrument.sector)
                .where(models.Instrument.symbol.in_(wl_symbols))
            )).all()
            sector_map = {sym: sec for sym, sec in rows if sec}

    # Build SP + price lookup from orchestrator (best-effort; empty if not ready)
    sp_map: dict[str, Any] = {}
    dmpe_map: dict[str, Any] = {}
    last_prices: dict[str, float] = {}
    pct_changes: dict[str, float] = {}
    try:
        orch = request.app.state.orchestrator
        for ranked in orch.state.sp_view.get("sectors", {}).values():
            for s in ranked:
                sp_map[s.symbol] = s
        for r in orch.state.dmpe_rankings:
            dmpe_map[r.symbol] = r
        last_prices = orch.last_prices
        pct_changes = orch.pct_changes
    except Exception:
        pass

    def _enrich(entries: list) -> list[dict]:
        out = []
        for e in sorted(entries, key=lambda x: (x.sort_order, x.added_at or datetime.min)):
            stock_sp = sp_map.get(e.symbol)
            dmpe = dmpe_map.get(e.symbol)
            out.append({
                **_fmt_entry(e),
                "sector":         stock_sectors().get(e.symbol) or e.sector or sector_map.get(e.symbol, ""),
                "sp":             stock_sp.sp if stock_sp else {},
                "bias":           stock_sp.bias if stock_sp else None,
                "rank":           stock_sp.rank if stock_sp else None,
                "last_price":     last_prices.get(e.symbol, 0.0),
                "pct_change":     round(pct_changes.get(e.symbol, 0.0), 2),
                "dmpe_score":     round(dmpe.dmpe_score, 1) if dmpe else None,
                "dmpe_direction": dmpe.direction if dmpe else None,
                "buying_active":  bool(dmpe and dmpe.direction == "BUY" and dmpe.dmpe_score >= 70),
            })
        return out

    return [
        {**_fmt_list(wl, by_list[wl.id]), "symbols": _enrich(by_list[wl.id])}
        for wl in wls
    ]


@router.post("/watchlists", status_code=201)
async def create_watchlist(
    body: WatchlistCreate,
    user: models.User = Depends(get_current_user),
):
    name = body.name.strip()
    if not name:
        raise HTTPException(400, detail={"error": True, "code": "INVALID_NAME",
                                         "message": "Name cannot be empty"})
    sm = get_sessionmaker()
    async with sm() as s:
        count = (await s.execute(
            select(models.Watchlist).where(models.Watchlist.user_email == user.email)
        )).scalars().all()
        wl = models.Watchlist(
            user_email=user.email,
            name=name,
            is_default=False,
            sort_order=len(count),
            created_at=datetime.now(timezone.utc),
        )
        s.add(wl)
        try:
            await s.commit()
        except IntegrityError:
            await s.rollback()
            raise HTTPException(409, detail={"error": True, "code": "NAME_TAKEN",
                                             "message": f"A watchlist named '{name}' already exists"})
    return _fmt_list(wl, [])


@router.patch("/watchlists/{watchlist_id}")
async def update_watchlist(
    watchlist_id: int,
    body: WatchlistUpdate,
    user: models.User = Depends(get_current_user),
):
    sm = get_sessionmaker()
    async with sm() as s:
        wl = await _require_watchlist(s, watchlist_id, user.email)
        if body.name is not None:
            new_name = body.name.strip()
            # POST /watchlists rejects an empty name but PATCH did not, so a
            # rename to "" (or to spaces) left the tab with a blank label and
            # no way to tell the lists apart.
            if not new_name:
                raise HTTPException(400, detail={"error": True, "code": "INVALID_NAME",
                                                 "message": "Name cannot be empty"})
            wl.name = new_name
        if body.is_default is True and not wl.is_default:
            prev = (await s.execute(
                select(models.Watchlist).where(
                    models.Watchlist.user_email == user.email,
                    models.Watchlist.is_default.is_(True),
                )
            )).scalar_one_or_none()
            if prev:
                prev.is_default = False
            wl.is_default = True
        try:
            await s.commit()
        except IntegrityError:
            await s.rollback()
            raise HTTPException(409, detail={"error": True, "code": "NAME_TAKEN",
                                             "message": "A watchlist with that name already exists"})
        entries = (await s.execute(
            select(models.WatchlistEntry).where(models.WatchlistEntry.watchlist_id == wl.id)
        )).scalars().all()
    return _fmt_list(wl, entries)


@router.delete("/watchlists/{watchlist_id}", status_code=204)
async def delete_watchlist(
    watchlist_id: int,
    user: models.User = Depends(get_current_user),
):
    sm = get_sessionmaker()
    async with sm() as s:
        wl = await _require_watchlist(s, watchlist_id, user.email)
        all_lists = (await s.execute(
            select(models.Watchlist).where(models.Watchlist.user_email == user.email)
        )).scalars().all()
        if len(all_lists) <= 1:
            raise HTTPException(400, detail={"error": True, "code": "LAST_WATCHLIST",
                                             "message": "Cannot delete your only watchlist"})
        was_default = wl.is_default
        await s.delete(wl)
        if was_default:
            remaining = next(
                (w for w in sorted(all_lists, key=lambda x: (x.sort_order, x.id)) if w.id != watchlist_id),
                None,
            )
            if remaining:
                remaining.is_default = True
        await s.commit()


# ── Symbol management ──────────────────────────────────────────────────────

@router.post("/watchlists/{watchlist_id}/symbols", status_code=201)
async def add_symbol(
    watchlist_id: int,
    body: SymbolAdd,
    user: models.User = Depends(get_current_user),
):
    symbol = body.symbol.upper().strip()
    sm = get_sessionmaker()
    async with sm() as s:
        wl = await _require_watchlist(s, watchlist_id, user.email)
        inst = (await s.execute(
            select(models.Instrument).where(models.Instrument.symbol == symbol)
        )).scalar_one_or_none()
        if inst is None or not inst.is_fo:
            raise HTTPException(404, detail={"error": True, "code": "SYMBOL_NOT_FOUND",
                                             "message": f"'{symbol}' not in F&O universe"})
        entry = models.WatchlistEntry(
            user_email=user.email,
            watchlist_id=wl.id,
            symbol=symbol,
            sector=inst.sector,
            sort_order=body.sort_order,
            added_at=datetime.now(timezone.utc),
        )
        s.add(entry)
        try:
            await s.commit()
        except IntegrityError:
            await s.rollback()
            raise HTTPException(409, detail={"error": True, "code": "ALREADY_IN_WATCHLIST",
                                             "message": f"'{symbol}' is already in this watchlist"})
    return _fmt_entry(entry)


@router.delete("/watchlists/{watchlist_id}/symbols/{symbol}", status_code=204)
async def remove_symbol(
    watchlist_id: int,
    symbol: str,
    user: models.User = Depends(get_current_user),
):
    symbol = symbol.upper()
    sm = get_sessionmaker()
    async with sm() as s:
        await _require_watchlist(s, watchlist_id, user.email)
        row = (await s.execute(
            select(models.WatchlistEntry).where(
                models.WatchlistEntry.watchlist_id == watchlist_id,
                models.WatchlistEntry.symbol == symbol,
            )
        )).scalar_one_or_none()
        if row is None:
            raise HTTPException(404, detail={"error": True, "code": "NOT_IN_WATCHLIST",
                                             "message": f"'{symbol}' is not in this watchlist"})
        await s.delete(row)
        await s.commit()


@router.patch("/watchlists/{watchlist_id}/reorder")
async def reorder_symbols(
    watchlist_id: int,
    body: list[ReorderItem],
    user: models.User = Depends(get_current_user),
):
    """Bulk-update sort_order for drag-and-drop reordering."""
    sm = get_sessionmaker()
    async with sm() as s:
        await _require_watchlist(s, watchlist_id, user.email)
        order_map = {item.symbol.upper(): item.sort_order for item in body}
        entries = (await s.execute(
            select(models.WatchlistEntry).where(
                models.WatchlistEntry.watchlist_id == watchlist_id,
            )
        )).scalars().all()
        for e in entries:
            if e.symbol in order_map:
                e.sort_order = order_map[e.symbol]
        await s.commit()
    return [_fmt_entry(e) for e in sorted(entries, key=lambda x: x.sort_order)]
