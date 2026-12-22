"""Tip chat: persisted messages between analysts and sub-brokers."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from app.api.routes.auth import get_current_user
from app.db import models
from app.db.session import get_sessionmaker

router = APIRouter(prefix="/api/chat", tags=["Chat"])


# Trade Sharing rooms live in the same table but are private to their members;
# they are only reachable through /api/trade-sharing, which checks membership.
PRIVATE_ROOM_PREFIX = "ts_"


def _reject_private_room(room_id: str) -> None:
    if room_id.startswith(PRIVATE_ROOM_PREFIX):
        raise HTTPException(403, detail={
            "error": True, "code": "PRIVATE_ROOM",
            "message": "This is a private trade sharing chat"
        })


def _fmt(row: models.ChatMessage) -> dict[str, Any]:
    return {
        "id": row.id,
        "room_id": row.room_id,
        "sender_email": row.sender_email,
        "content": row.content,
        "type": row.type,
        "signal_data": row.signal_data,
        "sent_at": row.sent_at.isoformat() if row.sent_at else None,
    }


class SignalData(BaseModel):
    symbol: str
    signal_type: str
    entry: float
    sl: float
    tp: float


class MessageCreate(BaseModel):
    room_id: str
    content: str
    type: str
    signal_data: SignalData | None = None


@router.get("/messages")
async def list_messages(
    room_id: str = "general",
    limit: int = 50,
    before: str | None = None,
    _user: models.User = Depends(get_current_user),
):
    _reject_private_room(room_id)
    if limit > 200:
        limit = 200
    sm = get_sessionmaker()
    async with sm() as s:
        q = (
            select(models.ChatMessage)
            .where(models.ChatMessage.room_id == room_id)
            .order_by(models.ChatMessage.sent_at.desc())
            .limit(limit)
        )
        if before:
            try:
                before_dt = datetime.fromisoformat(before)
                q = q.where(models.ChatMessage.sent_at < before_dt)
            except ValueError:
                raise HTTPException(400, detail={
                    "error": True, "code": "INVALID_DATE",
                    "message": "before must be ISO 8601"
                })
        rows = (await s.execute(q)).scalars().all()
    return [_fmt(r) for r in rows]


@router.post("/messages", status_code=201)
async def send_message(
    body: MessageCreate,
    user: models.User = Depends(get_current_user),
):
    _reject_private_room(body.room_id)
    if body.type not in ("text", "signal_tip"):
        raise HTTPException(400, detail={
            "error": True, "code": "INVALID_TYPE",
            "message": "type must be 'text' or 'signal_tip'"
        })
    if body.type == "signal_tip" and body.signal_data is None:
        raise HTTPException(400, detail={
            "error": True, "code": "MISSING_SIGNAL_DATA",
            "message": "signal_data is required when type is 'signal_tip'"
        })

    msg = models.ChatMessage(
        room_id=body.room_id,
        sender_email=user.email,
        content=body.content,
        type=body.type,
        signal_data=body.signal_data.model_dump() if body.signal_data else None,
        sent_at=datetime.now(timezone.utc),
    )
    sm = get_sessionmaker()
    async with sm() as s:
        s.add(msg)
        await s.commit()
        await s.refresh(msg)
    return _fmt(msg)
