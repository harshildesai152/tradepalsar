"""Journal module: trades (with legs), notes, setups, stats, screenshot upload,
plus a small per-user JSON store and image upload used by the journal page.

All routes are auth-gated via per-route Depends(get_current_user).
Screenshots are stored as raw bytes in Postgres (no CDN required for MVP) and
served at GET /api/journal/screenshots/{id}; journal images (daily entries and
trades) at GET /api/journal/images/{id}.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date, datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import case, delete, func, select
from sqlalchemy.exc import IntegrityError

from app.api.routes.auth import get_current_user
from app.core.timeframes import IST
from app.db import models
from app.db.session import get_sessionmaker
from app.services import journal_live

router = APIRouter(prefix="/journal", tags=["Journal"])

_NOW = lambda: datetime.now(timezone.utc)  # noqa: E731

DEFAULT_SETUPS = ["Breakout", "Trend following", "Reversal", "Scalping", "Gap & go"]

ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_SCREENSHOT_BYTES = 5 * 1024 * 1024  # 5 MB


# ── Input models ──────────────────────────────────────────────────────────────

class LegIn(BaseModel):
    action: Literal["BUY", "SELL"]
    datetime: datetime
    qty: int = Field(gt=0)
    price: float = Field(ge=0)  # 0 only for an option that expired worthless, see TradeIn
    fee: float = Field(0.0, ge=0)


class TradeIn(BaseModel):
    market: Literal["STOCK", "OPTION", "FUTURES", "COMMODITY", "CURRENCY"]
    symbol: str = Field(min_length=1, max_length=64)
    direction: Literal["LONG", "SHORT"]
    target: float | None = None
    stopLoss: float | None = None
    legs: list[LegIn] = Field(min_length=1)
    tags: list[str] = Field(default_factory=list)
    emotion: str | None = Field(None, max_length=32)
    confidence: int | None = Field(None, ge=0, le=10)
    mistakes: list[str] = Field(default_factory=list)
    notes: str | None = Field(None, max_length=10000)
    screenshots: list[str] = Field(default_factory=list)

    @field_validator("tags", "mistakes")
    @classmethod
    def _check_str_list(cls, v: list[str]) -> list[str]:
        if len(v) > 10:
            raise ValueError("max 10 items")
        for s in v:
            if len(s) > 60:
                raise ValueError("each item max 60 chars")
        return v

    @model_validator(mode="after")
    def _check_zero_price(self):
        entry = "BUY" if self.direction == "LONG" else "SELL"
        if any(l.price == 0 and (self.market != "OPTION" or l.action == entry) for l in self.legs):
            raise ValueError("Price must be above 0 (only an option can be closed at 0)")
        return self


class NoteIn(BaseModel):
    title: str | None = Field(None, max_length=120)
    text: str = Field("", max_length=10000)  # empty allowed: a note can be title-only


class SetupIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)


class ClearBody(BaseModel):
    confirm: bool


class StoreIn(BaseModel):
    value: Any


# Keys the journal page may write; anything else is rejected.
STORE_KEY_RE = re.compile(
    r"^(settings"
    r"|day:\d{4}-\d{2}-\d{2}"
    r"|review:week:\d{4}-\d{2}-\d{2}"
    r"|review:month:\d{4}-\d{2}"
    r"|note:\d{1,12}"
    r"|trade:\d{1,12})$"
)
MAX_STORE_VALUE_BYTES = 256 * 1024
MAX_STORE_KEYS_PER_USER = 20000
_IMAGE_URL_RE = re.compile(r"^/api/journal/images/(\d+)$")


# ── Helpers ───────────────────────────────────────────────────────────────────

def _pnl_status(direction: str, legs: list) -> tuple[float | None, str]:
    """Compute (pnl, status) from a trade's legs. Status: WIN/LOSS/FLAT/OPEN."""
    if not legs:
        return None, "OPEN"

    if direction == "LONG":
        entry = [l for l in legs if l.action == "BUY"]
        exit_ = [l for l in legs if l.action == "SELL"]
    else:
        entry = [l for l in legs if l.action == "SELL"]
        exit_ = [l for l in legs if l.action == "BUY"]

    if not entry or sum(l.qty for l in exit_) < sum(l.qty for l in entry):
        return None, "OPEN"

    if direction == "LONG":
        entry_cost    = sum(l.qty * l.price + l.fee for l in entry)
        exit_proceed  = sum(l.qty * l.price - l.fee for l in exit_)
        pnl = round(exit_proceed - entry_cost, 2)
    else:
        entry_proceed = sum(l.qty * l.price - l.fee for l in entry)
        exit_cost     = sum(l.qty * l.price + l.fee for l in exit_)
        pnl = round(entry_proceed - exit_cost, 2)

    return pnl, "WIN" if pnl > 0 else ("LOSS" if pnl < 0 else "FLAT")


def _trade_out(trade: models.JournalTrade, legs: list) -> dict:
    pnl, status = _pnl_status(trade.direction, legs)
    return {
        "id": trade.id,
        "userId": trade.user_id,
        "market": trade.market,
        "symbol": trade.symbol,
        "direction": trade.direction,
        "target": trade.target,
        "stopLoss": trade.stop_loss,
        "legs": [
            {
                "id": l.id,
                "action": l.action,
                "datetime": l.occurred_at,
                "qty": l.qty,
                "price": l.price,
                "fee": l.fee,
            }
            for l in sorted(legs, key=lambda l: l.occurred_at)
        ],
        "tags": trade.tags or [],
        "emotion": trade.emotion,
        "confidence": trade.confidence,
        "mistakes": trade.mistakes or [],
        "notes": trade.notes,
        "screenshots": trade.screenshots or [],
        "status": status,
        "pnl": pnl,
        "createdAt": trade.created_at,
        "updatedAt": trade.updated_at,
    }


def _note_out(note: models.JournalNote) -> dict:
    return {
        "id": note.id,
        "userId": note.user_id,
        "title": note.title,
        "text": note.text,
        "createdAt": note.created_at,
        "updatedAt": note.updated_at,
    }


async def _get_trade_owned(s, trade_id: int, user_id: int) -> models.JournalTrade:
    trade = (await s.execute(
        select(models.JournalTrade).where(
            models.JournalTrade.id == trade_id,
            models.JournalTrade.user_id == user_id,
        )
    )).scalar_one_or_none()
    if trade is None:
        raise HTTPException(404, detail="Trade not found")
    return trade


async def _legs_for(s, trade_id: int) -> list:
    return list((await s.execute(
        select(models.JournalLeg).where(models.JournalLeg.trade_id == trade_id)
    )).scalars().all())


def _image_ids(urls) -> list[int]:
    """Journal image ids referenced by a trade's screenshot URL list."""
    out = []
    for u in urls or []:
        m = _IMAGE_URL_RE.match(str(u))
        if m:
            out.append(int(m.group(1)))
    return out


async def _delete_trade_rows(s, trade_id: int, user_id: int | None = None, screenshots=None) -> None:
    """Delete a trade and its children (legs, screenshots, journal images it
    references, and its journal_store extras) explicitly."""
    await s.execute(delete(models.JournalLeg).where(models.JournalLeg.trade_id == trade_id))
    await s.execute(delete(models.JournalScreenshot).where(models.JournalScreenshot.trade_id == trade_id))
    if user_id is not None:
        ids = _image_ids(screenshots)
        if ids:
            await s.execute(delete(models.JournalImage).where(
                models.JournalImage.user_id == user_id, models.JournalImage.id.in_(ids)))
        await s.execute(delete(models.JournalStore).where(
            models.JournalStore.user_id == user_id, models.JournalStore.key == f"trade:{trade_id}"))
    await s.execute(delete(models.JournalTrade).where(models.JournalTrade.id == trade_id))


def _insert_legs(s, trade_id: int, legs_in: list[LegIn]) -> list[models.JournalLeg]:
    rows = []
    for leg in legs_in:
        row = models.JournalLeg(
            trade_id=trade_id,
            action=leg.action,
            occurred_at=leg.datetime,
            qty=leg.qty,
            price=leg.price,
            fee=leg.fee,
        )
        s.add(row)
        rows.append(row)
    return rows


# ── Stats helpers ─────────────────────────────────────────────────────────────

def _ist(dt: datetime) -> datetime:
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(IST)


def _booked_at(trade, legs: list) -> datetime:
    """When the trade's P&L was booked (IST): its last exit, or the entry while it is
    open. Never created_at: trades are often logged days after they were taken."""
    entry = "BUY" if trade.direction == "LONG" else "SELL"
    exits = [l.occurred_at for l in legs if l.action != entry]
    if exits:
        return _ist(max(exits))
    return _ist(min((l.occurred_at for l in legs), default=trade.created_at))


def _realised(trade, legs: list) -> tuple[float | None, float | None]:
    """(net P&L, R multiple) of the quantity closed so far, as the journal page counts
    it: a partly closed trade books the part that was closed. (None, None) while open."""
    long = trade.direction == "LONG"
    entry = [l for l in legs if (l.action == "BUY") == long]
    exit_ = [l for l in legs if (l.action == "BUY") != long]
    eq, xq = sum(l.qty for l in entry), sum(l.qty for l in exit_)
    if not eq or not xq:
        return None, None
    entry_avg = sum(l.qty * l.price for l in entry) / eq
    exit_avg = sum(l.qty * l.price for l in exit_) / xq
    pnl = (exit_avg - entry_avg) * xq * (1 if long else -1) - sum(l.fee for l in legs)
    risk = abs(entry_avg - trade.stop_loss) * xq if trade.stop_loss is not None else 0
    return round(pnl, 2), (pnl / risk if risk else None)


def _compute_stats(trades: list, legs_by_trade: dict[int, list]) -> dict:
    """Same definitions as the journal page: win rate and expectancy are per closed
    trade (break-even ones included), days are the IST day a trade was closed."""
    rows = []
    for t in trades:
        legs = legs_by_trade.get(t.id, [])
        pnl, r = _realised(t, legs)
        st = "OPEN" if pnl is None else "WIN" if pnl > 0 else "LOSS" if pnl < 0 else "FLAT"
        rows.append((_booked_at(t, legs), t, pnl, st, r))
    rows.sort(key=lambda x: (x[0], x[1].id))
    computed = [(t, pnl, st) for _, t, pnl, st, _ in rows]

    closed_pnl = [pnl for _, pnl, _ in computed if pnl is not None]
    wins_pnl   = [p for p in closed_pnl if p > 0]
    losses_pnl = [p for p in closed_pnl if p < 0]
    closed     = len(closed_pnl)
    flat_count = closed - len(wins_pnl) - len(losses_pnl)
    total      = len(computed)
    open_count = total - closed

    net_pnl       = round(sum(closed_pnl), 2)
    win_rate      = round(len(wins_pnl) * 100 / closed, 2) if closed else 0
    gross_loss    = abs(sum(losses_pnl))
    profit_factor = round(sum(wins_pnl) / gross_loss, 2) if gross_loss else None
    expectancy    = round(net_pnl / closed, 2) if closed else 0
    rrs           = [r for *_, r in rows if r is not None]
    avg_rr        = round(sum(rrs) / len(rrs), 2) if rrs else None
    clean         = sum(1 for t, pnl, _ in computed if pnl is not None and not t.mistakes)
    discipline    = round(clean * 100 / closed, 2) if closed else None

    best_streak = cur = 0
    for _, _, st in computed:
        if st == "OPEN":
            continue
        cur = cur + 1 if st == "WIN" else 0
        best_streak = max(best_streak, cur)

    # Daily PNL + equity curve
    daily: dict[str, float] = {}
    for booked, _, pnl, _, _ in rows:
        if pnl is None:
            continue
        d = booked.date().isoformat()
        daily[d] = round(daily.get(d, 0.0) + pnl, 2)
    running, equity_curve = 0.0, []
    for d in sorted(daily):
        running = round(running + daily[d], 2)
        equity_curve.append({"date": d, "equity": running})
    daily_pnl = [{"date": d, "pnl": p} for d, p in sorted(daily.items())]

    # Strategy performance (each tag counts independently)
    strat: dict[str, Any] = {}
    for t, pnl, st in computed:
        for tag in (t.tags or ["Unknown"]):
            b = strat.setdefault(tag, {"trades": 0, "closed": 0, "wins": 0, "pnl": 0.0})
            b["trades"] += 1
            if st == "WIN":
                b["wins"] += 1
            if pnl is not None:
                b["closed"] += 1
                b["pnl"] = round(b["pnl"] + pnl, 2)
    strategy_perf = sorted(
        [{"strategy": k, "trades": v["trades"], "wins": v["wins"],
          "winRate": round(v["wins"] * 100 / v["closed"], 2) if v["closed"] else 0, "netPnl": v["pnl"]}
         for k, v in strat.items()],
        key=lambda x: -x["trades"],
    )

    # Emotion performance
    emo: dict[str, Any] = {}
    for t, _, st in computed:
        e = t.emotion or "Unknown"
        b = emo.setdefault(e, {"trades": 0, "closed": 0, "wins": 0})
        b["trades"] += 1
        if st != "OPEN":
            b["closed"] += 1
        if st == "WIN":
            b["wins"] += 1
    emotion_perf = sorted(
        [{"emotion": k, "trades": v["trades"], "wins": v["wins"],
          "winRate": round(v["wins"] * 100 / v["closed"], 2) if v["closed"] else 0}
         for k, v in emo.items()],
        key=lambda x: -x["trades"],
    )

    # Mistake frequency
    mist: dict[str, int] = {}
    for t, _, _ in computed:
        for m in (t.mistakes or []):
            mist[m] = mist.get(m, 0) + 1
    mistake_freq = sorted(
        [{"mistake": k, "count": v} for k, v in mist.items()],
        key=lambda x: -x["count"],
    )

    return {
        "summary": {
            "totalTrades": total,
            "wins": len(wins_pnl),
            "losses": len(losses_pnl),
            "flat": flat_count,
            "openPositions": open_count,
            "netPnl": net_pnl,
            "winRate": win_rate,
            "profitFactor": profit_factor,
            "expectancy": expectancy,
            "avgRR": avg_rr,         # trades with a stop-loss only
            "bestStreak": best_streak,
            "disciplineScore": discipline,  # % of closed trades without a mistake
        },
        "equityCurve": equity_curve,
        "dailyPnl": daily_pnl,
        "strategyPerformance": strategy_perf,
        "emotionPerformance": emotion_perf,
        "mistakeFrequency": mistake_freq,
    }


def _in_range(trades: list, legs_by_trade: dict[int, list], from_: date | None, to: date | None) -> list:
    """Trades whose P&L was booked (open ones: entered) between two IST days, both included."""
    if not from_ and not to:
        return trades
    return [t for t in trades
            if (from_ or date.min) <= _booked_at(t, legs_by_trade.get(t.id, [])).date() <= (to or date.max)]


def _empty_stats() -> dict:
    return {
        "summary": {
            "totalTrades": 0, "wins": 0, "losses": 0, "flat": 0,
            "openPositions": 0, "netPnl": 0, "winRate": 0,
            "profitFactor": None, "expectancy": 0, "avgRR": None,
            "bestStreak": 0, "disciplineScore": None,
        },
        "equityCurve": [], "dailyPnl": [],
        "strategyPerformance": [], "emotionPerformance": [], "mistakeFrequency": [],
    }


# ── Trade endpoints ───────────────────────────────────────────────────────────

@router.get("/trades")
async def list_trades(
    market: str | None = None,
    status: str | None = None,
    symbol: str | None = None,
    from_: date | None = Query(None, alias="from"),
    to: date | None = None,
    page: int = Query(1, ge=1),
    limit: int = Query(100, ge=1, le=500),
    user: models.User = Depends(get_current_user),
):
    sm = get_sessionmaker()
    async with sm() as s:
        q = select(models.JournalTrade).where(models.JournalTrade.user_id == user.id)
        if market:
            q = q.where(models.JournalTrade.market == market.upper())
        if symbol:
            q = q.where(models.JournalTrade.symbol.ilike(f"%{symbol}%"))
        q = q.order_by(models.JournalTrade.created_at.desc(), models.JournalTrade.id.desc())

        trades = list((await s.execute(q)).scalars().all())
        if not trades:
            return {"success": True, "data": {
                "trades": [],
                "pagination": {"page": page, "limit": limit, "total": 0, "totalPages": 0},
            }}

        trade_ids = [t.id for t in trades]
        legs_rows = list((await s.execute(
            select(models.JournalLeg).where(models.JournalLeg.trade_id.in_(trade_ids))
        )).scalars().all())
        legs_by_trade: dict[int, list] = {}
        for l in legs_rows:
            legs_by_trade.setdefault(l.trade_id, []).append(l)

        trades = _in_range(trades, legs_by_trade, from_, to)
        results = [_trade_out(t, legs_by_trade.get(t.id, [])) for t in trades]
        if status:
            results = [r for r in results if r["status"] == status.upper()]

        total = len(results)
        total_pages = max(1, (total + limit - 1) // limit)
        offset = (page - 1) * limit

        return {"success": True, "data": {
            "trades": results[offset: offset + limit],
            "pagination": {"page": page, "limit": limit, "total": total, "totalPages": total_pages},
        }}


@router.post("/trades", status_code=201)
async def create_trade(
    body: TradeIn,
    user: models.User = Depends(get_current_user),
):
    now = _NOW()
    sm = get_sessionmaker()
    async with sm() as s:
        trade = models.JournalTrade(
            user_id=user.id,
            market=body.market,
            symbol=body.symbol.upper(),
            direction=body.direction,
            target=body.target,
            stop_loss=body.stopLoss,
            tags=body.tags,
            emotion=body.emotion,
            confidence=body.confidence,
            mistakes=body.mistakes,
            notes=body.notes,
            screenshots=body.screenshots,
            created_at=now,
            updated_at=now,
        )
        s.add(trade)
        await s.flush()  # populate trade.id

        legs = _insert_legs(s, trade.id, body.legs)
        await s.commit()
        _open_cache.pop(user.id, None)
        await s.refresh(trade)
        for l in legs:
            await s.refresh(l)

        return {"success": True, "data": {"trade": _trade_out(trade, legs)}}


@router.put("/trades/{trade_id}")
async def update_trade(
    trade_id: int,
    body: TradeIn,
    user: models.User = Depends(get_current_user),
):
    sm = get_sessionmaker()
    async with sm() as s:
        trade = await _get_trade_owned(s, trade_id, user.id)

        trade.market      = body.market
        trade.symbol      = body.symbol.upper()
        trade.direction   = body.direction
        trade.target      = body.target
        trade.stop_loss   = body.stopLoss
        trade.tags        = body.tags
        trade.emotion     = body.emotion
        trade.confidence  = body.confidence
        trade.mistakes    = body.mistakes
        trade.notes       = body.notes
        trade.screenshots = body.screenshots
        trade.updated_at  = _NOW()

        await s.execute(delete(models.JournalLeg).where(models.JournalLeg.trade_id == trade_id))
        legs = _insert_legs(s, trade_id, body.legs)
        await s.commit()
        _open_cache.pop(user.id, None)
        await s.refresh(trade)
        for l in legs:
            await s.refresh(l)

        return {"success": True, "data": {"trade": _trade_out(trade, legs)}}


@router.delete("/trades/{trade_id}")
async def delete_trade(
    trade_id: int,
    user: models.User = Depends(get_current_user),
):
    sm = get_sessionmaker()
    async with sm() as s:
        trade = await _get_trade_owned(s, trade_id, user.id)
        await _delete_trade_rows(s, trade_id, user.id, trade.screenshots)
        await s.commit()
        _open_cache.pop(user.id, None)
        return {"success": True, "data": {"deletedId": trade_id}}


@router.delete("/trades")
async def clear_trades(
    body: ClearBody,
    user: models.User = Depends(get_current_user),
):
    if not body.confirm:
        raise HTTPException(400, detail="confirm must be true")
    sm = get_sessionmaker()
    async with sm() as s:
        trade_ids_q = select(models.JournalTrade.id).where(models.JournalTrade.user_id == user.id)
        shots = (await s.execute(
            select(models.JournalTrade.screenshots).where(models.JournalTrade.user_id == user.id)
        )).scalars().all()
        image_ids = [i for urls in shots for i in _image_ids(urls)]
        if image_ids:
            await s.execute(delete(models.JournalImage).where(
                models.JournalImage.user_id == user.id, models.JournalImage.id.in_(image_ids)))
        await s.execute(delete(models.JournalStore).where(
            models.JournalStore.user_id == user.id, models.JournalStore.key.like("trade:%")))
        await s.execute(delete(models.JournalLeg).where(models.JournalLeg.trade_id.in_(trade_ids_q)))
        await s.execute(delete(models.JournalScreenshot).where(models.JournalScreenshot.user_id == user.id))
        result = await s.execute(
            delete(models.JournalTrade).where(models.JournalTrade.user_id == user.id)
        )
        await s.commit()
        _open_cache.pop(user.id, None)
        return {"success": True, "data": {"deletedCount": result.rowcount}}


# ── Screenshot endpoints ──────────────────────────────────────────────────────

@router.post("/trades/{trade_id}/screenshots", status_code=201)
async def upload_screenshot(
    trade_id: int,
    file: UploadFile = File(...),
    user: models.User = Depends(get_current_user),
):
    if file.content_type not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(400, detail="Only jpeg, png, webp allowed")
    data = await file.read()
    if len(data) > MAX_SCREENSHOT_BYTES:
        raise HTTPException(400, detail="File exceeds 5 MB")

    sm = get_sessionmaker()
    async with sm() as s:
        await _get_trade_owned(s, trade_id, user.id)
        sc = models.JournalScreenshot(
            trade_id=trade_id,
            user_id=user.id,
            data=data,
            content_type=file.content_type,
            created_at=_NOW(),
        )
        s.add(sc)
        await s.commit()
        await s.refresh(sc)
        return {"success": True, "data": {
            "screenshotId": sc.id,
            "url": f"/api/journal/screenshots/{sc.id}",
        }}


@router.get("/screenshots/{screenshot_id}")
async def serve_screenshot(
    screenshot_id: int,
    user: models.User = Depends(get_current_user),
):
    sm = get_sessionmaker()
    async with sm() as s:
        sc = (await s.execute(
            select(models.JournalScreenshot).where(
                models.JournalScreenshot.id == screenshot_id,
                models.JournalScreenshot.user_id == user.id,
            )
        )).scalar_one_or_none()
        if sc is None:
            raise HTTPException(404)
        return Response(content=sc.data, media_type=sc.content_type)


@router.delete("/trades/{trade_id}/screenshots/{screenshot_id}")
async def delete_screenshot(
    trade_id: int,
    screenshot_id: int,
    user: models.User = Depends(get_current_user),
):
    sm = get_sessionmaker()
    async with sm() as s:
        sc = (await s.execute(
            select(models.JournalScreenshot).where(
                models.JournalScreenshot.id == screenshot_id,
                models.JournalScreenshot.trade_id == trade_id,
                models.JournalScreenshot.user_id == user.id,
            )
        )).scalar_one_or_none()
        if sc is None:
            raise HTTPException(404)
        await s.delete(sc)
        await s.commit()
        return {"success": True}


# ── Note endpoints ────────────────────────────────────────────────────────────

@router.get("/notes")
async def list_notes(user: models.User = Depends(get_current_user)):
    sm = get_sessionmaker()
    async with sm() as s:
        notes = list((await s.execute(
            select(models.JournalNote)
            .where(models.JournalNote.user_id == user.id)
            .order_by(models.JournalNote.updated_at.desc())
        )).scalars().all())
        return {"success": True, "data": {"notes": [_note_out(n) for n in notes]}}


@router.post("/notes", status_code=201)
async def create_note(body: NoteIn, user: models.User = Depends(get_current_user)):
    now = _NOW()
    sm = get_sessionmaker()
    async with sm() as s:
        note = models.JournalNote(
            user_id=user.id,
            title=body.title,
            text=body.text,
            created_at=now,
            updated_at=now,
        )
        s.add(note)
        await s.commit()
        await s.refresh(note)
        return {"success": True, "data": {"note": _note_out(note)}}


@router.put("/notes/{note_id}")
async def update_note(
    note_id: int,
    body: NoteIn,
    user: models.User = Depends(get_current_user),
):
    sm = get_sessionmaker()
    async with sm() as s:
        note = (await s.execute(
            select(models.JournalNote).where(
                models.JournalNote.id == note_id,
                models.JournalNote.user_id == user.id,
            )
        )).scalar_one_or_none()
        if note is None:
            raise HTTPException(404, detail="Note not found")
        note.title      = body.title
        note.text       = body.text
        note.updated_at = _NOW()
        await s.commit()
        await s.refresh(note)
        return {"success": True, "data": {"note": _note_out(note)}}


@router.delete("/notes/{note_id}")
async def delete_note(note_id: int, user: models.User = Depends(get_current_user)):
    sm = get_sessionmaker()
    async with sm() as s:
        result = await s.execute(
            delete(models.JournalNote).where(
                models.JournalNote.id == note_id,
                models.JournalNote.user_id == user.id,
            )
        )
        if result.rowcount == 0:
            raise HTTPException(404, detail="Note not found")
        await s.execute(delete(models.JournalStore).where(
            models.JournalStore.user_id == user.id, models.JournalStore.key == f"note:{note_id}"))
        await s.commit()
        return {"success": True, "data": {"deletedId": note_id}}


# ── Setup endpoints ───────────────────────────────────────────────────────────

async def _setups_for(s, user_id: int) -> list[str]:
    rows = list((await s.execute(
        select(models.JournalSetup.name)
        .where(models.JournalSetup.user_id == user_id)
        .order_by(models.JournalSetup.id)
    )).scalars().all())
    if not rows:
        # Seed defaults on first access
        for name in DEFAULT_SETUPS:
            s.add(models.JournalSetup(user_id=user_id, name=name))
        try:
            await s.commit()
        except IntegrityError:  # another tab opened at the same moment and added them first
            await s.rollback()
        return list(DEFAULT_SETUPS)
    return rows


@router.get("/setups")
async def list_setups(user: models.User = Depends(get_current_user)):
    sm = get_sessionmaker()
    async with sm() as s:
        setups = await _setups_for(s, user.id)
        return {"success": True, "data": {"setups": setups}}


@router.post("/setups", status_code=201)
async def add_setup(body: SetupIn, user: models.User = Depends(get_current_user)):
    sm = get_sessionmaker()
    async with sm() as s:
        existing = (await s.execute(
            select(models.JournalSetup).where(
                models.JournalSetup.user_id == user.id,
                models.JournalSetup.name == body.name,
            )
        )).scalar_one_or_none()
        if existing:
            raise HTTPException(409, detail="Setup already exists")
        # Ensure defaults exist before adding new one
        await _setups_for(s, user.id)
        s.add(models.JournalSetup(user_id=user.id, name=body.name))
        await s.commit()
        setups = await _setups_for(s, user.id)
        return {"success": True, "data": {"setups": setups}}


@router.delete("/setups/{name:path}")  # a name can hold a slash, e.g. "VWAP/EMA"
async def delete_setup(name: str, user: models.User = Depends(get_current_user)):
    sm = get_sessionmaker()
    async with sm() as s:
        result = await s.execute(
            delete(models.JournalSetup).where(
                models.JournalSetup.user_id == user.id,
                models.JournalSetup.name == name,
            )
        )
        if result.rowcount == 0:
            raise HTTPException(404, detail="Setup not found")
        await s.commit()
        setups = await _setups_for(s, user.id)
        return {"success": True, "data": {"setups": setups}}


# ── Store endpoints (journal page records) ────────────────────────────────────

@router.get("/store")
async def list_store(user: models.User = Depends(get_current_user)):
    sm = get_sessionmaker()
    async with sm() as s:
        rows = (await s.execute(
            select(models.JournalStore.key, models.JournalStore.value)
            .where(models.JournalStore.user_id == user.id)
        )).all()
        return {"success": True, "data": {"items": {k: v for k, v in rows}}}


@router.put("/store/{key}")
async def put_store(key: str, body: StoreIn, user: models.User = Depends(get_current_user)):
    if not STORE_KEY_RE.match(key):
        raise HTTPException(400, detail="Invalid key")
    try:
        size = len(json.dumps(body.value, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError):
        raise HTTPException(400, detail="Value must be JSON")
    if size > MAX_STORE_VALUE_BYTES:
        raise HTTPException(413, detail="Value too large")
    sm = get_sessionmaker()
    async with sm() as s:
        row = (await s.execute(
            select(models.JournalStore).where(
                models.JournalStore.user_id == user.id, models.JournalStore.key == key)
        )).scalar_one_or_none()
        if row is None:
            count = (await s.execute(
                select(func.count()).select_from(models.JournalStore)
                .where(models.JournalStore.user_id == user.id)
            )).scalar_one()
            if count >= MAX_STORE_KEYS_PER_USER:
                raise HTTPException(409, detail="Too many journal records")
            s.add(models.JournalStore(user_id=user.id, key=key, value=body.value, updated_at=_NOW()))
        else:
            row.value = body.value
            row.updated_at = _NOW()
        await s.commit()
        _open_cache.pop(user.id, None)
        return {"success": True, "data": {"key": key}}


@router.delete("/store/{key}")
async def delete_store(key: str, user: models.User = Depends(get_current_user)):
    if not STORE_KEY_RE.match(key):
        raise HTTPException(400, detail="Invalid key")
    sm = get_sessionmaker()
    async with sm() as s:
        await s.execute(delete(models.JournalStore).where(
            models.JournalStore.user_id == user.id, models.JournalStore.key == key))
        await s.commit()
        _open_cache.pop(user.id, None)
        return {"success": True, "data": {"deletedKey": key}}


# ── Journal image endpoints ───────────────────────────────────────────────────

@router.post("/images", status_code=201)
async def upload_image(file: UploadFile = File(...), user: models.User = Depends(get_current_user)):
    if file.content_type not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(400, detail="Only jpeg, png, webp allowed")
    data = await file.read()
    if len(data) > MAX_SCREENSHOT_BYTES:
        raise HTTPException(400, detail="File exceeds 5 MB")
    sm = get_sessionmaker()
    async with sm() as s:
        img = models.JournalImage(user_id=user.id, data=data, content_type=file.content_type, created_at=_NOW())
        s.add(img)
        await s.commit()
        await s.refresh(img)
        return {"success": True, "data": {"imageId": img.id, "url": f"/api/journal/images/{img.id}"}}


@router.get("/images/{image_id}")
async def serve_image(image_id: int, user: models.User = Depends(get_current_user)):
    sm = get_sessionmaker()
    async with sm() as s:
        img = (await s.execute(
            select(models.JournalImage).where(
                models.JournalImage.id == image_id, models.JournalImage.user_id == user.id)
        )).scalar_one_or_none()
        if img is None:
            raise HTTPException(404)
        return Response(content=img.data, media_type=img.content_type,
                        headers={"Cache-Control": "private, max-age=86400"})


@router.delete("/images/{image_id}")
async def delete_image(image_id: int, user: models.User = Depends(get_current_user)):
    sm = get_sessionmaker()
    async with sm() as s:
        await s.execute(delete(models.JournalImage).where(
            models.JournalImage.id == image_id, models.JournalImage.user_id == user.id))
        await s.commit()
        return {"success": True}


# ── Open positions: live price and running P&L ────────────────────────────────

MAX_OPEN_POSITIONS = 100
OPEN_CACHE_SECONDS = 30.0
# user id -> (read at, positions). The page polls every few seconds; the database is
# asked again only after a change (every write below drops the entry) or this long.
_open_cache: dict[int, tuple[float, list[journal_live.Position]]] = {}


async def _open_positions(user_id: int) -> list[journal_live.Position]:
    hit = _open_cache.get(user_id)
    if hit and time.monotonic() - hit[0] < OPEN_CACHE_SECONDS:
        return hit[1]
    asked = time.monotonic()
    T, L = models.JournalTrade, models.JournalLeg
    entry_side = case((T.direction == "LONG", "BUY"), else_="SELL")
    async with get_sessionmaker()() as s:
        ids = list((await s.execute(
            select(T.id).join(L, L.trade_id == T.id).where(T.user_id == user_id).group_by(T.id)
            .having(func.sum(case((L.action == entry_side, L.qty), else_=-L.qty)) > 0)
            .order_by(T.id.desc()).limit(MAX_OPEN_POSITIONS)
        )).scalars().all())
        out: list[journal_live.Position] = []
        if ids:
            trades = list((await s.execute(select(T).where(T.id.in_(ids)))).scalars().all())
            legs: dict[int, list] = {}
            for l in (await s.execute(select(L).where(L.trade_id.in_(ids)))).scalars().all():
                legs.setdefault(l.trade_id, []).append(l)
            extras = dict((await s.execute(
                select(models.JournalStore.key, models.JournalStore.value).where(
                    models.JournalStore.user_id == user_id,
                    models.JournalStore.key.in_([f"trade:{i}" for i in ids]))
            )).all())
            for t in trades:
                side = "BUY" if t.direction == "LONG" else "SELL"
                entry = [l for l in legs.get(t.id, []) if l.action == side]
                bought = sum(l.qty for l in entry)
                extra = extras.get(f"trade:{t.id}")
                expiry = extra.get("expiry") if isinstance(extra, dict) else None
                out.append(journal_live.Position(
                    id=t.id, market=t.market, symbol=t.symbol, side=side,
                    qty=2 * bought - sum(l.qty for l in legs[t.id]),
                    entry=sum(l.qty * l.price for l in entry) / bought,
                    entered=_ist(min(l.occurred_at for l in entry)).date(),
                    stop=t.stop_loss, target=t.target,
                    expiry=expiry if isinstance(expiry, str) and EXPIRY_RE.match(expiry) else None))
    if len(_open_cache) > 1000:
        _open_cache.clear()
    _open_cache[user_id] = (asked, out)
    return out


EXPIRY_RE = re.compile(r"^\d{4}-\d{2}(-\d{2})?$")


@router.get("/live")
async def live(request: Request, user: models.User = Depends(get_current_user)):
    """Live price and running P&L (before charges) of every open position."""
    source = getattr(request.app.state, "data_source", None)
    return {"success": True, "data": await journal_live.live_positions(source, await _open_positions(user.id))}


@router.get("/contract")
async def contract(
    request: Request,
    market: Literal["STOCK", "OPTION", "FUTURES"],
    symbol: str = Query(min_length=1, max_length=64),
    user: models.User = Depends(get_current_user),
):
    """What a symbol typed in the trade form stands for: the expiries that are listed."""
    source = getattr(request.app.state, "data_source", None)
    m = (await journal_live.match(source, [(market, symbol, None, datetime.now(IST).date())]))[0]
    c = m.contract
    return {"success": True, "data": {
        "status": m.status, "expiries": [e.isoformat() for e in m.expiries], "fixed": m.fixed,
        "expiry": c.expiry.isoformat() if c and c.expiry else None, "lot": c.lot if c else None,
    }}


# ── Stats endpoint ────────────────────────────────────────────────────────────

@router.get("/stats")
async def stats(
    from_: date | None = Query(None, alias="from"),
    to: date | None = None,
    user: models.User = Depends(get_current_user),
):
    sm = get_sessionmaker()
    async with sm() as s:
        q = select(models.JournalTrade).where(models.JournalTrade.user_id == user.id)
        trades = list((await s.execute(q)).scalars().all())

        if not trades:
            return {"success": True, "data": _empty_stats()}

        trade_ids = [t.id for t in trades]
        legs_rows = list((await s.execute(
            select(models.JournalLeg).where(models.JournalLeg.trade_id.in_(trade_ids))
        )).scalars().all())
        legs_by_trade: dict[int, list] = {}
        for l in legs_rows:
            legs_by_trade.setdefault(l.trade_id, []).append(l)

        return {"success": True, "data": _compute_stats(_in_range(trades, legs_by_trade, from_, to), legs_by_trade)}
