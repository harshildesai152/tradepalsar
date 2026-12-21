"""Account routes: profile, subscription plan, password, system settings.

Everything this module reports about a user is read from the `users` row --
nothing is faked client-side. The plan catalogue itself lives in
`app.core.plans`.

Scope note: `/account/settings` is the "Update All Expiries" switch, which is
a SYSTEM-WIDE ingestion setting (app_settings), not a per-user preference.
Writes are therefore admin-only -- previously any logged-in user could change
Angel One ingestion behaviour for every other user.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.routes.auth import _tokens_response, get_current_user
from app.core.app_settings import (
    is_update_all_expiries_enabled,
    set_update_all_expiries_enabled,
)
from app.core.plans import plan_catalogue, resolve_plan_state
from app.core.ratelimit import RateLimiter
from app.core.security import hash_password, password_problem, verify_password
from app.db import models
from app.db.session import get_sessionmaker

router = APIRouter(prefix="/account", tags=["Account"])

# Limits guessing the current password with a stolen access token.
_change_pw_limiter = RateLimiter(limit=5, window_seconds=900)


# --- schemas -----------------------------------------------------------------

class AccountSettingsResponse(BaseModel):
    update_all_expiries: bool
    can_edit: bool = False


class UpdateAccountSettingsRequest(BaseModel):
    update_all_expiries: bool


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=256)


# --- profile -----------------------------------------------------------------

@router.get("/profile")
async def get_profile(user: models.User = Depends(get_current_user)) -> dict:
    """The signed-in user's real account record plus resolved plan state."""
    created_at = user.created_at
    if created_at is not None and created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)

    return {
        "user": {
            "id": user.id,
            "name": user.name,
            "email": user.email,
            "is_active": bool(user.is_active),
            "is_admin": bool(user.is_admin),
            "created_at": created_at.isoformat() if created_at else None,
        },
        "plan": resolve_plan_state(
            getattr(user, "plan", None),
            getattr(user, "plan_started_at", None),
            getattr(user, "plan_expires_at", None),
        ),
        "server_time": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/plans")
async def get_plans(user: models.User = Depends(get_current_user)) -> dict:
    """The plan catalogue, for the Free vs Premium comparison."""
    return {"plans": plan_catalogue()}


@router.post("/change-password")
async def change_password(
    body: ChangePasswordRequest,
    response: Response,
    user: models.User = Depends(get_current_user),
) -> dict:
    """Change the signed-in user's password after verifying the current one.

    Ends every other session (token_version bump) and hands this browser a
    fresh access token and refresh cookie so it stays signed in.
    """
    key = f"user:{user.id}"
    if not _change_pw_limiter.allow(key):
        retry = _change_pw_limiter.retry_after(key)
        raise HTTPException(429, "Too many attempts. Please try again later.",
                            headers={"Retry-After": str(retry)})
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Current password is incorrect.")
    if body.current_password == body.new_password:
        raise HTTPException(400, "New password must be different from the current one.")
    problem = password_problem(body.new_password, user.email)
    if problem:
        raise HTTPException(400, problem)

    sm = get_sessionmaker()
    async with sm() as s:
        row = (
            await s.execute(select(models.User).where(models.User.id == user.id))
        ).scalar_one_or_none()
        if row is None:
            raise HTTPException(404, "Account not found.")
        row.password_hash = hash_password(body.new_password)
        row.token_version = (row.token_version or 0) + 1   # sign out other sessions
        row.failed_logins = 0
        row.locked_until = None
        await s.commit()
        await s.refresh(row)
    _change_pw_limiter._hits.pop(key, None)
    return {"message": "Password updated.", **_tokens_response(response, row)}


# --- system settings (admin) --------------------------------------------------

@router.get("/settings", response_model=AccountSettingsResponse)
async def get_account_settings(
    user: models.User = Depends(get_current_user),
) -> AccountSettingsResponse:
    """Return the system ingestion settings (read-only for non-admins)."""
    return AccountSettingsResponse(
        update_all_expiries=is_update_all_expiries_enabled(),
        can_edit=bool(user.is_admin),
    )


@router.post("/settings", response_model=AccountSettingsResponse)
@router.put("/settings", response_model=AccountSettingsResponse)
@router.patch("/settings", response_model=AccountSettingsResponse)
async def update_account_settings(
    body: UpdateAccountSettingsRequest,
    user: models.User = Depends(get_current_user),
) -> AccountSettingsResponse:
    """Update the 'Update All Expiries (Last 2 Months)' switch. Admin only.

    This changes Angel One ingestion for the whole deployment, so a normal
    account must not be able to flip it.
    """
    if not user.is_admin:
        raise HTTPException(403, "Only an administrator can change ingestion settings.")
    new_val = await set_update_all_expiries_enabled(body.update_all_expiries)
    return AccountSettingsResponse(update_all_expiries=new_val, can_edit=True)
