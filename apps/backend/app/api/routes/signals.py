"""Trade signals: analyst recommendations broadcast to sub-brokers."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from app.api.routes.auth import get_current_user
from app.db import models
from app.db.session import get_sessionmaker

router = APIRouter(prefix="/api", tags=["Signals"])


async def _require_admin(user: models.User = Depends(get_current_user)) -> models.User:
    if not getattr(user, "is_admin", False):
        raise HTTPException(403, detail={
            "error": True, "code": "FORBIDDEN", "message": "Admin role required"
        })
    return user


class SignalCreate(BaseModel):
    symbol: str
    signal_type: str
    entry: float
    sl: float
    tp: float
    timeframe: str
    notes: str | None = None
    expires_at: str | None = None


def _fmt_signal(row: models.Signal) -> dict[str, Any]:
    return {
        "id": row.id,
        "symbol": row.symbol,
        "signal_type": row.signal_type,
        "entry": row.entry,
        "sl": row.sl,
        "tp": row.tp,
        "timeframe": row.timeframe,
        "notes": row.notes,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "expires_at": row.expires_at.isoformat() if row.expires_at else None,
        "status": row.status,
    }


@router.get("/signals")
async def list_signals(
    status: str = "active",
    page: int = 1,
    _user: models.User = Depends(get_current_user),
):
    sm = get_sessionmaker()
    async with sm() as s:
        q = select(models.Signal)
        if status != "all":
            q = q.where(models.Signal.status == status)
        q = q.order_by(models.Signal.created_at.desc())
        page_size = 50
        q = q.offset((page - 1) * page_size).limit(page_size)
        rows = (await s.execute(q)).scalars().all()
    return {"count": len(rows), "page": page, "signals": [_fmt_signal(r) for r in rows]}


@router.post("/signals", status_code=201)
async def create_signal(
    body: SignalCreate,
    user: models.User = Depends(_require_admin),
):
    if body.signal_type not in ("BUY", "SELL"):
        raise HTTPException(400, detail={
            "error": True, "code": "INVALID_SIGNAL_TYPE",
            "message": "signal_type must be BUY or SELL"
        })

    expires_at = None
    if body.expires_at:
        try:
            expires_at = datetime.fromisoformat(body.expires_at)
        except ValueError:
            raise HTTPException(400, detail={
                "error": True, "code": "INVALID_DATE",
                "message": "expires_at must be ISO 8601"
            })

    sig = models.Signal(
        id=str(uuid.uuid4()),
        symbol=body.symbol.upper(),
        signal_type=body.signal_type,
        entry=body.entry,
        sl=body.sl,
        tp=body.tp,
        timeframe=body.timeframe,
        notes=body.notes,
        created_at=datetime.now(timezone.utc),
        expires_at=expires_at,
        status="active",
        created_by=user.email,
    )
    sm = get_sessionmaker()
    async with sm() as s:
        s.add(sig)
        await s.commit()

    return {"id": sig.id, "created_at": sig.created_at.isoformat()}


@router.delete("/signals/{signal_id}", status_code=204)
async def delete_signal(
    signal_id: str,
    _user: models.User = Depends(_require_admin),
):
    sm = get_sessionmaker()
    async with sm() as s:
        row = (await s.execute(
            select(models.Signal).where(models.Signal.id == signal_id)
        )).scalar_one_or_none()
        if row is None:
            raise HTTPException(404, detail={
                "error": True, "code": "NOT_FOUND", "message": "Signal not found"
            })
        await s.delete(row)
        await s.commit()


@router.get("/subbrokers")
async def list_subbrokers(current_user: models.User = Depends(get_current_user)):
    sm = get_sessionmaker()
    async with sm() as s:
        rows = (await s.execute(
            select(models.User).where(
                models.User.is_active == True,  # noqa: E712
                models.User.id != current_user.id,
            )
        )).scalars().all()

    result = []
    for u in rows:
        # Derive initials from name; fallback to email prefix
        display = u.name or u.email.split("@")[0].replace(".", " ").title()
        parts = display.split()
        initials = (parts[0][0] + (parts[-1][0] if len(parts) > 1 else parts[0][1])).upper()
        result.append({
            "id": str(u.id),
            "name": display,
            "email": u.email,
            "avatar_initials": initials,
            "status": "offline",
        })
    return result
