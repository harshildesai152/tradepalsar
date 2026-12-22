"""Trade Sharing: private groups and one-to-one chats for sharing trades.

Access rule: every room route loads the caller's `chat_room_members` row first.
No row means 404, so an outsider cannot even tell that a room exists.

Roles in a group:
  owner   everything, including roles, renaming and closing the group
  admin   invite / add / remove members and viewers, remove any shared trade
  member  read, share trades and send messages
  viewer  read only

The page updates by short polling (no WebSocket): the database row is the source
of truth, `GET /rooms/{id}/messages?after_id=` returns only what is new and
`GET /overview` carries the unread counts.

All trade maths (average entry, risk:reward, move since entry) happens here.
"""
from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError

from app.api.routes.auth import get_current_user
from app.api.routes.chat import PRIVATE_ROOM_PREFIX
from app.api.routes.journal import _get_trade_owned, _legs_for, _pnl_status
from app.core.config import get_settings
from app.core.email import send_group_invite_email
from app.core.ratelimit import RateLimiter
from app.core.timeframes import is_market_open
from app.data.angel_one import OPT_UNDERLYING
from app.db import models
from app.db.session import get_sessionmaker

router = APIRouter(prefix="/api/trade-sharing", tags=["Trade Sharing"])

Room, Member, Invite, Msg, User = (
    models.ChatRoom, models.ChatRoomMember, models.ChatRoomInvite,
    models.ChatMessage, models.User,
)

INVITE_DAYS = 7
MAX_MEMBERS = 200
MAX_OWNED_GROUPS = 50
LIVE_WINDOW = 50          # newest shared trades that get a live price
MANAGERS = ("owner", "admin")
TRADE, TEXT, REMOVED = "trade_share", "text", "removed"

_post_limiter = RateLimiter(30, 60)        # messages + trades per user
_invite_limiter = RateLimiter(20, 3600)    # invitation emails per user
_join_limiter = RateLimiter(10, 60)        # code guesses per user

GrantableRole = Literal["admin", "member", "viewer"]


# --- schemas -----------------------------------------------------------------

def _clean(v: str) -> str:
    v = " ".join(v.split())
    if not v:
        raise ValueError("must not be empty")
    return v


class GroupIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    member_ids: list[int] = Field(default_factory=list, max_length=MAX_MEMBERS - 1)

    _name = field_validator("name")(_clean)


class RenameIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)

    _name = field_validator("name")(_clean)


class DirectIn(BaseModel):
    user_id: int


class MemberIn(BaseModel):
    user_id: int
    role: GrantableRole = "member"


class RoleIn(BaseModel):
    role: GrantableRole


class InviteIn(BaseModel):
    email: EmailStr
    role: GrantableRole = "member"


class CodeIn(BaseModel):
    code: str = Field(min_length=8, max_length=100)


class TextIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)

    @field_validator("text")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be empty")
        return v


class ReadIn(BaseModel):
    last_id: int = Field(ge=0)


class TradeIn(BaseModel):
    """`manual` uses the price fields; `journal` / `signal` only need source_id."""
    source: Literal["manual", "journal", "signal"] = "manual"
    source_id: str | None = Field(None, max_length=36)
    include_position: bool = False   # journal only: also share quantity and P&L
    instrument: Literal["EQUITY", "FUTURES", "OPTION"] = "EQUITY"
    symbol: str | None = Field(None, max_length=32)
    contract: str | None = Field(None, max_length=40)
    side: Literal["BUY", "SELL"] | None = None
    entry: float | None = Field(None, gt=0, lt=1e8, allow_inf_nan=False)
    stop_loss: float | None = Field(None, gt=0, lt=1e8, allow_inf_nan=False)
    target: float | None = Field(None, gt=0, lt=1e8, allow_inf_nan=False)
    timeframe: Literal["Intraday", "BTST", "Swing", "Positional"] | None = None
    note: str | None = Field(None, max_length=500)


# --- helpers -----------------------------------------------------------------

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime | None) -> datetime | None:
    """SQLite drops the tzinfo; stored values are always UTC."""
    if dt is None or dt.tzinfo is not None:
        return dt
    return dt.replace(tzinfo=timezone.utc)


def _hash(code: str) -> str:
    return hashlib.sha256(code.strip().encode()).hexdigest()


def _limit(limiter: RateLimiter, user: models.User, message: str) -> None:
    key = str(user.id)
    if not limiter.allow(key):
        raise HTTPException(429, message, headers={"Retry-After": str(limiter.retry_after(key))})


def _permissions(kind: str | None, role: str) -> dict[str, bool]:
    group = kind == "group"
    return {
        "can_share": role != "viewer",
        "can_manage": group and role in MANAGERS,
        "can_set_admin": group and role == "owner",
        "can_close": group and role == "owner",
        "can_leave": group and role != "owner",
    }


async def _room(s, room_id: str, user: models.User) -> tuple[models.ChatRoom, models.ChatRoomMember]:
    """The room plus the caller's membership, or 404."""
    row = (await s.execute(
        select(Room, Member)
        .join(Member, Member.room_id == Room.id)
        .where(Room.id == room_id, Member.user_id == user.id, Room.closed_at.is_(None))
    )).first()
    if row is None:
        raise HTTPException(404, "This chat is not available to you.")
    return row[0], row[1]


async def _managed_group(s, room_id: str, user: models.User):
    room, me = await _room(s, room_id, user)
    if not _permissions(room.kind, me.role)["can_manage"]:
        raise HTTPException(403, "Only the group owner or an admin can do this.")
    return room, me


def _check_grant(me: models.ChatRoomMember, role: str) -> None:
    if role == "admin" and me.role != "owner":
        raise HTTPException(403, "Only the group owner can make someone an admin.")


async def _active_user(s, user_id: int) -> models.User:
    u = (await s.execute(
        select(User).where(User.id == user_id, User.is_active.is_(True))
    )).scalar_one_or_none()
    if u is None:
        raise HTTPException(404, "User not found.")
    return u


async def _ensure_space(s, room_id: str) -> None:
    n = (await s.execute(
        select(func.count()).select_from(Member).where(Member.room_id == room_id)
    )).scalar_one()
    if n >= MAX_MEMBERS:
        raise HTTPException(400, f"A group can have at most {MAX_MEMBERS} members.")


async def _latest_id(s, room_id: str) -> int:
    return (await s.execute(
        select(func.max(Msg.id)).where(Msg.room_id == room_id)
    )).scalar_one() or 0


async def _add_member(s, room_id: str, user_id: int, role: str) -> None:
    """Add a member. Earlier messages are readable but do not count as unread."""
    s.add(Member(room_id=room_id, user_id=user_id, role=role,
                 last_read_id=await _latest_id(s, room_id), joined_at=_now()))


def _message_out(m: models.ChatMessage, name: str | None, me: models.User, can_moderate: bool) -> dict:
    mine = m.sender_email == me.email
    return {
        "id": m.id,
        "type": m.type,
        "text": m.content if m.type == TEXT else None,
        "trade": m.signal_data if m.type == TRADE else None,
        "sender": name or m.sender_email.split("@")[0],
        "mine": mine,
        "can_remove": mine or can_moderate,
        "sent_at": _aware(m.sent_at),
    }


def _preview(m: models.ChatMessage) -> str:
    if m.type == TRADE:
        d = m.signal_data or {}
        return f"{d.get('side', '')} {d.get('symbol', '')}".strip()
    return "Removed" if m.type == REMOVED else m.content[:80]


async def _post(room_id: str, user: models.User, type_: str, content: str, data: dict | None = None) -> dict:
    """Store one message. Membership is re-checked in the same transaction."""
    _limit(_post_limiter, user, "You are sending too fast. Please wait a moment.")
    sm = get_sessionmaker()
    async with sm() as s:
        room, me = await _room(s, room_id, user)
        perms = _permissions(room.kind, me.role)
        if not perms["can_share"]:
            raise HTTPException(403, "You have view-only access in this group.")
        msg = Msg(room_id=room_id, sender_email=user.email, content=content,
                  type=type_, signal_data=data, sent_at=_now())
        s.add(msg)
        await s.commit()
        await s.refresh(msg)
        return _message_out(msg, user.name, user, perms["can_manage"])


# --- trade building (all calculations stay here) -------------------------------

def _risk_reward(entry: float, sl: float | None, target: float | None) -> float | None:
    if sl is None or target is None or entry == sl:
        return None
    return round(abs(target - entry) / abs(entry - sl), 2)


def _check_levels(side: str, entry: float, sl: float | None, target: float | None) -> None:
    up = side == "BUY"
    if sl is not None and (sl >= entry if up else sl <= entry):
        raise HTTPException(400, f"For a {side}, stop loss must be {'below' if up else 'above'} the entry price.")
    if target is not None and (target <= entry if up else target >= entry):
        raise HTTPException(400, f"For a {side}, target must be {'above' if up else 'below'} the entry price.")


def _quote(orch, symbol: str) -> dict[str, float] | None:
    """Latest price of a tracked stock or index, or None. Never invented."""
    price = orch.last_prices.get(symbol) or 0
    if price > 0:
        return {"cmp": round(price, 2), "change_pct": round(orch.pct_changes.get(symbol, 0.0), 2)}
    idx = orch.indices.get(symbol) or {}
    price = idx.get("ltp") or 0
    if price > 0:
        return {"cmp": round(price, 2), "change_pct": round(idx.get("pct_change") or 0.0, 2)}
    return None


def _live(orch, trade: dict) -> dict | None:
    """Current price of a shared trade, with the move since entry for equity.

    A futures/option entry is the contract's own price, which this feed does not
    carry, so for those only the underlying's price is returned.
    """
    q = _quote(orch, trade.get("symbol") or "")
    if q is None:
        return None
    out: dict[str, Any] = {**q, "underlying": trade.get("instrument") != "EQUITY"}
    if out["underlying"] or trade.get("status") != "OPEN":
        return out
    entry, sl, target = trade["entry"], trade.get("stop_loss"), trade.get("target")
    sign = 1 if trade["side"] == "BUY" else -1
    out["move_pct"] = round((q["cmp"] - entry) / entry * 100 * sign, 2)
    if target is not None and (q["cmp"] - target) * sign >= 0:
        out["zone"] = "At or beyond target"
    elif sl is not None and (q["cmp"] - sl) * sign <= 0:
        out["zone"] = "At or beyond stop loss"
    if sl is not None and target is not None and target != sl:
        out["progress_pct"] = round(min(100.0, max(0.0, (q["cmp"] - sl) / (target - sl) * 100)), 1)
    return out


def _known_symbols(orch) -> dict[str, tuple[str, bool]]:
    """symbol -> (name, is_index) for everything the platform tracks."""
    known = {i.symbol: (i.name, False) for i in orch.instruments}
    known.update({name: (name, True) for name in OPT_UNDERLYING})
    return known


def _manual_trade(orch, body: TradeIn) -> dict:
    symbol = (body.symbol or "").strip().upper()
    info = _known_symbols(orch).get(symbol)
    if info is None:
        raise HTTPException(400, "Pick a stock or index from the list.")
    if info[1] and body.instrument == "EQUITY":
        raise HTTPException(400, "An index can only be shared as a futures or option trade.")
    if body.side is None or body.entry is None:
        raise HTTPException(400, "Buy/Sell and entry price are required.")
    contract = " ".join((body.contract or "").split()) or None
    if body.instrument == "OPTION" and not contract:
        raise HTTPException(400, "Enter the option contract, for example 24000 CE 29 Dec.")
    _check_levels(body.side, body.entry, body.stop_loss, body.target)
    return {
        "symbol": symbol, "instrument": body.instrument,
        "contract": contract if body.instrument != "EQUITY" else None,
        "side": body.side, "entry": body.entry, "stop_loss": body.stop_loss,
        "target": body.target, "timeframe": body.timeframe, "status": "OPEN",
    }


_MARKET = {"STOCK": "EQUITY", "OPTION": "OPTION", "FUTURES": "FUTURES"}


async def _journal_trade(s, body: TradeIn, user: models.User) -> dict:
    """Snapshot of one of the caller's OWN journal trades."""
    if not (body.source_id or "").isdigit():
        raise HTTPException(400, "Choose a journal trade.")
    t = await _get_trade_owned(s, int(body.source_id), user.id)
    legs = await _legs_for(s, t.id)
    side = "BUY" if t.direction == "LONG" else "SELL"

    def avg(rows):
        qty = sum(r.qty for r in rows)
        return (round(sum(r.qty * r.price for r in rows) / qty, 2), qty) if qty else (None, 0)

    entry, qty = avg([x for x in legs if x.action == side])
    exit_, _ = avg([x for x in legs if x.action != side])
    if entry is None:
        raise HTTPException(400, "This journal trade has no entry price yet.")
    pnl, status = _pnl_status(t.direction, legs)
    out = {
        "symbol": t.symbol.strip().upper(), "instrument": _MARKET.get(t.market, t.market),
        "contract": None, "side": side, "entry": entry, "stop_loss": t.stop_loss,
        "target": t.target, "timeframe": None,
        "status": "OPEN" if status == "OPEN" else "CLOSED",
        "exit": exit_ if status != "OPEN" else None,
    }
    # Position size and P&L are private unless the user ticks the box.
    if body.include_position:
        out.update(quantity=qty, pnl=pnl)
    return out


async def _signal_trade(s, body: TradeIn) -> dict:
    sig = (await s.execute(
        select(models.Signal).where(
            models.Signal.id == (body.source_id or ""), models.Signal.status == "active")
    )).scalar_one_or_none()
    if sig is None:
        raise HTTPException(404, "Signal not found or no longer active.")
    return {
        "symbol": sig.symbol, "instrument": "EQUITY", "contract": None,
        "side": sig.signal_type, "entry": sig.entry, "stop_loss": sig.sl,
        "target": sig.tp, "timeframe": sig.timeframe, "status": "OPEN",
    }


# --- overview ------------------------------------------------------------------

@router.get("/overview")
async def overview(user: models.User = Depends(get_current_user)):
    """The caller's chats with unread counts, plus invitations waiting for them."""
    sm = get_sessionmaker()
    async with sm() as s:
        rows = (await s.execute(
            select(Room, Member).join(Member, Member.room_id == Room.id)
            .where(Member.user_id == user.id, Room.closed_at.is_(None))
        )).all()
        ids = [r.id for r, _ in rows]
        unread: dict[str, int] = {}
        counts: dict[str, int] = {}
        last: dict[str, models.ChatMessage] = {}
        peers: dict[str, models.User] = {}
        if ids:
            unread = dict((await s.execute(
                select(Msg.room_id, func.count())
                .join(Member, and_(Member.room_id == Msg.room_id, Member.user_id == user.id))
                .where(Msg.room_id.in_(ids), Msg.id > Member.last_read_id,
                       Msg.sender_email != user.email, Msg.type != REMOVED)
                .group_by(Msg.room_id)
            )).all())
            counts = dict((await s.execute(
                select(Member.room_id, func.count()).where(Member.room_id.in_(ids))
                .group_by(Member.room_id)
            )).all())
            newest = select(func.max(Msg.id)).where(Msg.room_id.in_(ids)).group_by(Msg.room_id)
            last = {m.room_id: m for m in (await s.execute(
                select(Msg).where(Msg.id.in_(newest)))).scalars()}
            direct = [r.id for r, _ in rows if r.kind == "direct"]
            if direct:
                peers = {rid: u for rid, u in (await s.execute(
                    select(Member.room_id, User).join(User, User.id == Member.user_id)
                    .where(Member.room_id.in_(direct), Member.user_id != user.id)
                )).all()}
        invites = (await s.execute(
            select(Invite, Room.name, User.name)
            .join(Room, Room.id == Invite.room_id).join(User, User.id == Invite.invited_by)
            .where(Invite.email == user.email, Invite.status == "pending",
                   Invite.expires_at > _now(), Room.closed_at.is_(None))
            .order_by(Invite.id.desc())
        )).all()

    out = []
    for room, me in rows:
        m, peer = last.get(room.id), peers.get(room.id)
        out.append({
            "id": room.id,
            "kind": room.kind,
            "name": room.name if room.kind == "group" else (peer.name if peer else "Deleted user"),
            "peer_id": peer.id if peer else None,
            "role": me.role,
            "permissions": _permissions(room.kind, me.role),
            "member_count": counts.get(room.id, 0),
            "unread": unread.get(room.id, 0),
            "last_preview": _preview(m) if m else None,
            "last_at": _aware(m.sent_at if m else room.created_at),
        })
    out.sort(key=lambda r: r["last_at"], reverse=True)
    return {
        "rooms": out,
        "unread_total": sum(r["unread"] for r in out),
        "invites": [
            {"id": i.id, "group": group, "invited_by": by, "role": i.role,
             "expires_at": _aware(i.expires_at)}
            for i, group, by in invites if _invite_open_to(i, user)
        ],
    }


@router.get("/symbols")
async def symbols(
    request: Request,
    q: str = Query("", max_length=32),
    _user: models.User = Depends(get_current_user),
):
    """Tracked stocks / indices matching `q`, with the latest price if known."""
    orch = request.app.state.orchestrator
    term = q.strip().upper()
    hits = [
        (sym, name, is_index) for sym, (name, is_index) in _known_symbols(orch).items()
        if term in sym or term in (name or "").upper()
    ]
    hits.sort(key=lambda h: (not h[0].startswith(term), h[0]))
    return {"symbols": [
        {"symbol": sym, "name": name, "is_index": is_index, **(_quote(orch, sym) or {})}
        for sym, name, is_index in hits[:12]
    ]}


# --- rooms ---------------------------------------------------------------------

@router.post("/groups", status_code=201)
async def create_group(body: GroupIn, user: models.User = Depends(get_current_user)):
    wanted = set(body.member_ids) - {user.id}
    sm = get_sessionmaker()
    async with sm() as s:
        owned = (await s.execute(
            select(func.count()).select_from(Room)
            .where(Room.owner_id == user.id, Room.kind == "group", Room.closed_at.is_(None))
        )).scalar_one()
        if owned >= MAX_OWNED_GROUPS:
            raise HTTPException(400, f"You can own at most {MAX_OWNED_GROUPS} groups.")
        found = set((await s.execute(
            select(User.id).where(User.id.in_(wanted), User.is_active.is_(True))
        )).scalars()) if wanted else set()
        if found != wanted:
            raise HTTPException(400, "One of the selected people is no longer available.")
        now = _now()
        room = Room(id=f"{PRIVATE_ROOM_PREFIX}{uuid.uuid4().hex}", name=body.name,
                    kind="group", owner_id=user.id, created_at=now)
        s.add(room)
        await s.flush()
        s.add(Member(room_id=room.id, user_id=user.id, role="owner", last_read_id=0, joined_at=now))
        s.add_all([Member(room_id=room.id, user_id=uid, role="member", last_read_id=0, joined_at=now)
                   for uid in found])
        await s.commit()
    return {"id": room.id}


@router.post("/direct")
async def open_direct(body: DirectIn, user: models.User = Depends(get_current_user)):
    """Open (or create) the private chat between the caller and one person."""
    if body.user_id == user.id:
        raise HTTPException(400, "You cannot start a chat with yourself.")
    low, high = sorted((user.id, body.user_id))
    key = f"{low}:{high}"
    by_key = select(Room.id).where(Room.direct_key == key)
    sm = get_sessionmaker()
    async with sm() as s:
        await _active_user(s, body.user_id)
        existing = (await s.execute(by_key)).scalar_one_or_none()
        if existing:
            return {"id": existing}
        now = _now()
        room_id = f"{PRIVATE_ROOM_PREFIX}{uuid.uuid4().hex}"
        try:
            s.add(Room(id=room_id, name="Private chat", kind="direct", direct_key=key, created_at=now))
            await s.flush()
            s.add_all([Member(room_id=room_id, user_id=uid, role="member", last_read_id=0, joined_at=now)
                       for uid in (low, high)])
            await s.commit()
        except IntegrityError:   # both people opened it at the same moment
            await s.rollback()
            room_id = (await s.execute(by_key)).scalar_one()
    return {"id": room_id}


@router.patch("/rooms/{room_id}")
async def rename_group(room_id: str, body: RenameIn, user: models.User = Depends(get_current_user)):
    sm = get_sessionmaker()
    async with sm() as s:
        room, _ = await _managed_group(s, room_id, user)
        room.name = body.name
        await s.commit()
    return {"id": room_id, "name": body.name}


@router.delete("/rooms/{room_id}")
async def close_group(room_id: str, user: models.User = Depends(get_current_user)):
    """Close a group for everyone. Rows are kept; access ends immediately."""
    sm = get_sessionmaker()
    async with sm() as s:
        room, me = await _room(s, room_id, user)
        if not _permissions(room.kind, me.role)["can_close"]:
            raise HTTPException(403, "Only the group owner can close the group.")
        room.closed_at = _now()
        await s.execute(update(Invite).where(Invite.room_id == room_id, Invite.status == "pending")
                        .values(status="revoked"))
        await s.commit()
    return {"closed": True}


# --- members -------------------------------------------------------------------

@router.get("/rooms/{room_id}/members")
async def list_members(room_id: str, user: models.User = Depends(get_current_user)):
    sm = get_sessionmaker()
    async with sm() as s:
        room, me = await _room(s, room_id, user)
        manage = _permissions(room.kind, me.role)["can_manage"]
        rows = (await s.execute(
            select(Member, User).join(User, User.id == Member.user_id)
            .where(Member.room_id == room_id).order_by(User.name)
        )).all()
        invites = (await s.execute(
            select(Invite).where(Invite.room_id == room_id, Invite.status == "pending",
                                 Invite.expires_at > _now()).order_by(Invite.id.desc())
        )).scalars().all() if manage else []
    order = {"owner": 0, "admin": 1, "member": 2, "viewer": 3}
    members = [{
        "user_id": u.id,
        "name": u.name,
        "email": u.email if manage or u.id == user.id else None,
        "role": m.role,
        "is_me": u.id == user.id,
        "can_edit": u.id != user.id and _can_edit(me.role, m.role) and room.kind == "group",
    } for m, u in rows]
    members.sort(key=lambda x: order.get(x["role"], 9))
    return {
        "members": members,
        "invites": [{"id": i.id, "email": i.email, "role": i.role,
                     "expires_at": _aware(i.expires_at)} for i in invites],
    }


def _can_edit(my_role: str, their_role: str) -> bool:
    """Owner edits everyone but the owner; an admin only members and viewers."""
    return (my_role == "owner" and their_role != "owner") or (
        my_role == "admin" and their_role in ("member", "viewer"))


async def _target(s, room_id: str, user_id: int) -> models.ChatRoomMember:
    m = (await s.execute(
        select(Member).where(Member.room_id == room_id, Member.user_id == user_id)
    )).scalar_one_or_none()
    if m is None:
        raise HTTPException(404, "This person is not in the group.")
    return m


async def _revoke_invites_by(s, room_id: str, user_id: int) -> None:
    """Invitations stop working once their sender may no longer invite."""
    await s.execute(update(Invite).where(
        Invite.room_id == room_id, Invite.invited_by == user_id, Invite.status == "pending"
    ).values(status="revoked"))


@router.post("/rooms/{room_id}/members", status_code=201)
async def add_member(room_id: str, body: MemberIn, user: models.User = Depends(get_current_user)):
    sm = get_sessionmaker()
    async with sm() as s:
        _, me = await _managed_group(s, room_id, user)
        _check_grant(me, body.role)
        person = await _active_user(s, body.user_id)
        await _ensure_space(s, room_id)
        try:
            await _add_member(s, room_id, person.id, body.role)
            await s.execute(update(Invite).where(
                Invite.room_id == room_id, Invite.email == person.email, Invite.status == "pending"
            ).values(status="accepted"))
            await s.commit()
        except IntegrityError:
            raise HTTPException(409, "This person is already in the group.") from None
    return {"user_id": body.user_id, "role": body.role}


@router.patch("/rooms/{room_id}/members/{user_id}")
async def change_role(room_id: str, user_id: int, body: RoleIn,
                      user: models.User = Depends(get_current_user)):
    sm = get_sessionmaker()
    async with sm() as s:
        _, me = await _managed_group(s, room_id, user)
        _check_grant(me, body.role)
        target = await _target(s, room_id, user_id)
        if user_id == user.id or not _can_edit(me.role, target.role):
            raise HTTPException(403, "You cannot change this person's role.")
        if target.role == "admin" and body.role != "admin":
            await _revoke_invites_by(s, room_id, user_id)
        target.role = body.role
        await s.commit()
    return {"user_id": user_id, "role": body.role}


@router.delete("/rooms/{room_id}/members/{user_id}")
async def remove_member(room_id: str, user_id: int, user: models.User = Depends(get_current_user)):
    """Remove someone, or leave the group when `user_id` is the caller."""
    sm = get_sessionmaker()
    async with sm() as s:
        room, me = await _room(s, room_id, user)
        if user_id == user.id:
            if not _permissions(room.kind, me.role)["can_leave"]:
                raise HTTPException(400, "The owner cannot leave. Close the group instead.")
        else:
            await _managed_group(s, room_id, user)
            if not _can_edit(me.role, (await _target(s, room_id, user_id)).role):
                raise HTTPException(403, "You cannot remove this person.")
        await _revoke_invites_by(s, room_id, user_id)
        await s.execute(delete(Member).where(Member.room_id == room_id, Member.user_id == user_id))
        await s.commit()
    return {"removed": True}


# --- invitations ---------------------------------------------------------------

def _invite_open_to(inv: models.ChatRoomInvite, user: models.User) -> bool:
    """May this account answer the invitation without entering the code?

    Yes if the account already existed when the invitation was sent. An account
    registered afterwards must use the emailed code, which proves the person can
    read that mailbox and did not just register someone else's address.
    """
    return _aware(user.created_at) <= _aware(inv.created_at)


@router.post("/rooms/{room_id}/invites", status_code=201)
async def send_invite(room_id: str, body: InviteIn, user: models.User = Depends(get_current_user)):
    email = body.email.lower()
    sm = get_sessionmaker()
    async with sm() as s:
        room, me = await _managed_group(s, room_id, user)
        _check_grant(me, body.role)
        already = (await s.execute(
            select(Member.user_id).join(User, User.id == Member.user_id)
            .where(Member.room_id == room_id, User.email == email)
        )).scalar_one_or_none()
        if already is not None:
            raise HTTPException(409, "This person is already in the group.")
        await _ensure_space(s, room_id)
        _limit(_invite_limiter, user, "Too many invitations sent. Please try again later.")

        code, now = secrets.token_urlsafe(18), _now()
        values = dict(role=body.role, code_hash=_hash(code), invited_by=user.id, status="pending",
                      created_at=now, expires_at=now + timedelta(days=INVITE_DAYS))
        inv = (await s.execute(
            select(Invite).where(Invite.room_id == room_id, Invite.email == email)
        )).scalar_one_or_none()
        if inv is None:
            inv = Invite(room_id=room_id, email=email, **values)
            s.add(inv)
        else:   # re-invite: the old code stops working
            for k, v in values.items():
                setattr(inv, k, v)
        try:
            await s.commit()
        except IntegrityError:
            raise HTTPException(409, "This person was just invited.") from None
        invite_id, group = inv.id, room.name

    # The code sits after '#', so it is never sent to a server or written to logs.
    base = get_settings().app_public_url.rstrip("/")
    link = f"{base}/oianalytics?tab=Tip%20Chat#invite={code}"
    sent = await send_group_invite_email(email, user.name, group, link, code, INVITE_DAYS)
    return {"id": invite_id, "email": email, "email_sent": sent, "link": link, "code": code}


@router.delete("/rooms/{room_id}/invites/{invite_id}")
async def cancel_invite(room_id: str, invite_id: int, user: models.User = Depends(get_current_user)):
    sm = get_sessionmaker()
    async with sm() as s:
        await _managed_group(s, room_id, user)
        res = await s.execute(update(Invite).where(
            Invite.id == invite_id, Invite.room_id == room_id, Invite.status == "pending"
        ).values(status="revoked"))
        await s.commit()
        if not res.rowcount:
            raise HTTPException(404, "Invitation not found.")
    return {"cancelled": True}


async def _accept(s, inv: models.ChatRoomInvite | None, user: models.User) -> dict:
    """Join the group behind a valid, unexpired invitation addressed to `user`."""
    if inv is None or inv.email != user.email or inv.status != "pending" \
            or _aware(inv.expires_at) <= _now():
        raise HTTPException(404, "This invitation is not valid for your account or has expired.")
    room = (await s.execute(
        select(Room).where(Room.id == inv.room_id, Room.closed_at.is_(None))
    )).scalar_one_or_none()
    if room is None:
        raise HTTPException(404, "This group is no longer available.")
    room_id = room.id
    await _ensure_space(s, room_id)
    inv.status = "accepted"
    await _add_member(s, room_id, user.id, inv.role)
    try:
        await s.commit()
    except IntegrityError:   # already a member (double click)
        await s.rollback()
    return {"room_id": room_id}


async def _my_invite(s, invite_id: int, user: models.User) -> models.ChatRoomInvite:
    inv = (await s.execute(select(Invite).where(Invite.id == invite_id))).scalar_one_or_none()
    if inv is None or inv.email != user.email or not _invite_open_to(inv, user):
        raise HTTPException(404, "Invitation not found.")
    return inv


@router.post("/invites/{invite_id}/accept")
async def accept_invite(invite_id: int, user: models.User = Depends(get_current_user)):
    sm = get_sessionmaker()
    async with sm() as s:
        return await _accept(s, await _my_invite(s, invite_id, user), user)


@router.post("/invites/{invite_id}/decline")
async def decline_invite(invite_id: int, user: models.User = Depends(get_current_user)):
    sm = get_sessionmaker()
    async with sm() as s:
        inv = await _my_invite(s, invite_id, user)
        if inv.status == "pending":
            inv.status = "declined"
            await s.commit()
    return {"declined": True}


@router.post("/join")
async def join_with_code(body: CodeIn, user: models.User = Depends(get_current_user)):
    _limit(_join_limiter, user, "Too many attempts. Please wait a minute.")
    sm = get_sessionmaker()
    async with sm() as s:
        inv = (await s.execute(
            select(Invite).where(Invite.code_hash == _hash(body.code))
        )).scalar_one_or_none()
        return await _accept(s, inv, user)


# --- messages and trades ---------------------------------------------------------

@router.get("/rooms/{room_id}/messages")
async def list_messages(
    room_id: str,
    after_id: int | None = Query(None, ge=0),
    before_id: int | None = Query(None, ge=1),
    limit: int = Query(50, ge=1, le=100),
    user: models.User = Depends(get_current_user),
):
    """Newest page, an older page (`before_id`) or only what is new (`after_id`)."""
    sm = get_sessionmaker()
    async with sm() as s:
        room, me = await _room(s, room_id, user)
        q = (select(Msg, User.name).outerjoin(User, User.email == Msg.sender_email)
             .where(Msg.room_id == room_id, Msg.type != REMOVED))
        if after_id is not None:
            # Two people posting together can commit out of id order. Re-reading the
            # last few seconds means a poll never skips one; the page merges by id.
            q = q.where(or_(Msg.id > after_id, Msg.sent_at > _now() - timedelta(seconds=15)))
            limit = 200
        elif before_id is not None:
            q = q.where(Msg.id < before_id)
        rows = (await s.execute(q.order_by(Msg.id.desc()).limit(limit + 1))).all()
        removed = (await s.execute(
            select(Msg.id).where(Msg.room_id == room_id, Msg.type == REMOVED)
            .order_by(Msg.id.desc()).limit(200)
        )).scalars().all() if after_id is not None else []
    perms = _permissions(room.kind, me.role)
    page = rows[:limit]
    return {
        "messages": [_message_out(m, name, user, perms["can_manage"]) for m, name in reversed(page)],
        "removed_ids": removed,
        "has_more": len(rows) > limit,
        "role": me.role,
        "permissions": perms,
    }


@router.post("/rooms/{room_id}/messages", status_code=201)
async def send_text(room_id: str, body: TextIn, user: models.User = Depends(get_current_user)):
    return await _post(room_id, user, TEXT, body.text)


@router.post("/rooms/{room_id}/trades", status_code=201)
async def share_trade(room_id: str, body: TradeIn, request: Request,
                      user: models.User = Depends(get_current_user)):
    orch = request.app.state.orchestrator
    if body.source == "manual":
        trade = _manual_trade(orch, body)
    else:
        sm = get_sessionmaker()
        async with sm() as s:
            trade = (await _journal_trade(s, body, user) if body.source == "journal"
                     else await _signal_trade(s, body))
    trade["source"] = body.source
    trade["note"] = (body.note or "").strip() or None
    trade["risk_reward"] = _risk_reward(trade["entry"], trade["stop_loss"], trade["target"])
    return await _post(room_id, user, TRADE, f"{trade['side']} {trade['symbol']}", trade)


@router.delete("/rooms/{room_id}/messages/{message_id}")
async def remove_message(room_id: str, message_id: int, user: models.User = Depends(get_current_user)):
    """Take back a message or trade: its sender, or a group owner/admin."""
    sm = get_sessionmaker()
    async with sm() as s:
        room, me = await _room(s, room_id, user)
        msg = (await s.execute(
            select(Msg).where(Msg.id == message_id, Msg.room_id == room_id)
        )).scalar_one_or_none()
        if msg is None or msg.type == REMOVED:
            raise HTTPException(404, "Message not found.")
        if msg.sender_email != user.email and not _permissions(room.kind, me.role)["can_manage"]:
            raise HTTPException(403, "You can only remove what you shared.")
        msg.type, msg.content, msg.signal_data = REMOVED, "", None
        await s.commit()
    return {"removed": True}


@router.post("/rooms/{room_id}/read")
async def mark_read(room_id: str, body: ReadIn, user: models.User = Depends(get_current_user)):
    sm = get_sessionmaker()
    async with sm() as s:
        await _room(s, room_id, user)
        upto = min(body.last_id, await _latest_id(s, room_id))
        await s.execute(update(Member).where(
            Member.room_id == room_id, Member.user_id == user.id, Member.last_read_id < upto
        ).values(last_read_id=upto))
        await s.commit()
    return {"last_read_id": upto}


@router.get("/rooms/{room_id}/live")
async def live_prices(room_id: str, request: Request, user: models.User = Depends(get_current_user)):
    """Current price / move for the newest shared trades, keyed by message id."""
    orch = request.app.state.orchestrator
    sm = get_sessionmaker()
    async with sm() as s:
        await _room(s, room_id, user)
        rows = (await s.execute(
            select(Msg.id, Msg.signal_data).where(Msg.room_id == room_id, Msg.type == TRADE)
            .order_by(Msg.id.desc()).limit(LIVE_WINDOW)
        )).all()
    quotes = {str(mid): _live(orch, trade) for mid, trade in rows if trade}
    return {"market_open": is_market_open(), "trades": {k: v for k, v in quotes.items() if v}}
