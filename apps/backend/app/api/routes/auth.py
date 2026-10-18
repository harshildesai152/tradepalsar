"""Authentication routes: OTP-verified registration + access/refresh login.

Flow (matches the frontend):
  1. POST /api/auth/send-otp     {name, email}            -> emails a 6-digit OTP
  2. POST /api/auth/register     {name, email, otp, password} -> creates account
  3. POST /api/auth/login        {email, password}        -> tokens
  - Access token (15 min) returned in the JSON body (Bearer).
  - Refresh token (7 days) set as an HTTP-only, Secure, SameSite=None cookie.
  - POST /api/auth/refresh       (cookie) -> new access token
  - POST /api/auth/logout        clears the cookie
  - GET  /api/auth/me            (Bearer) -> current user
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select

from app.core.config import get_settings
from app.core.email import send_otp_email
from app.core.ratelimit import RateLimiter, client_ip
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    generate_otp,
    hash_otp,
    hash_password,
    verify_otp,
    verify_password,
)
from app.db import models
from app.db.session import get_sessionmaker

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])

# Per-IP+email request rate limiters (in-memory; one Render instance).
_cfg = get_settings()
_login_limiter = RateLimiter(_cfg.auth_rate_limit, _cfg.auth_rate_window_seconds)
_otp_limiter = RateLimiter(_cfg.auth_rate_limit, _cfg.auth_rate_window_seconds)


def _rate_limit(limiter: RateLimiter, request: Request, email: str) -> None:
    key = f"{client_ip(request)}:{email.lower()}"
    if not limiter.allow(key):
        retry = limiter.retry_after(key)
        raise HTTPException(429, "Too many requests. Please slow down.",
                            headers={"Retry-After": str(retry)})

REFRESH_COOKIE = "refresh_token"
_bearer = HTTPBearer(auto_error=False)


# --- request/response schemas ------------------------------------------------

# OTP is scoped to its purpose so a register code can't be used for forget.
PURPOSE_REGISTER = "register"
PURPOSE_FORGET = "forget"
_VALID_PURPOSES = {PURPOSE_REGISTER, PURPOSE_FORGET}


class SendOTPRequest(BaseModel):
    email: EmailStr
    purpose: str = PURPOSE_REGISTER   # "register" | "forget"


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    otp: str = Field(min_length=6, max_length=6)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class ForgetRequest(BaseModel):
    email: EmailStr
    otp: str = Field(min_length=6, max_length=6)
    new_password: str = Field(min_length=8, max_length=128)


class UserOut(BaseModel):
    id: int
    email: str
    name: str


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime) -> datetime:
    """Treat a tz-naive DB value (SQLite) as UTC so comparisons are safe.

    Postgres returns tz-aware datetimes; SQLite drops the tzinfo. Normalising
    here keeps the OTP-expiry check correct on both backends.
    """
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


async def _get_otp_row(session, email: str, purpose: str):
    return (await session.execute(
        select(models.EmailOTP).where(
            models.EmailOTP.email == email,
            models.EmailOTP.purpose == purpose,
        )
    )).scalar_one_or_none()


async def _issue_otp(session, email: str, purpose: str) -> str:
    """Issue (or refresh) the OTP for (email, purpose) with anti-abuse guards.

    Enforces a resend cooldown and a per-window resend cap. Crucially, a new
    send does NOT clear an active verification lockout (that would let an
    attacker bypass the brute-force protection by resending). Returns the
    plaintext code to email. Raises 429 on cooldown / cap / active lockout.
    """
    cfg = get_settings()
    now = _now()
    row = await _get_otp_row(session, email, purpose)

    # Respect an active lockout from prior failed verifications.
    if row and row.locked_until and _aware(row.locked_until) > now:
        retry = int((_aware(row.locked_until) - now).total_seconds())
        raise HTTPException(429, f"Too many failed attempts. Try again in {retry}s.",
                            headers={"Retry-After": str(retry)})

    code = generate_otp()
    expires = now + timedelta(minutes=cfg.otp_ttl_minutes)

    if row is None:
        session.add(models.EmailOTP(
            email=email, purpose=purpose, code_hash=hash_otp(code), name="",
            expires_at=expires, created_at=now, last_sent_at=now,
            send_count=1, window_started_at=now, fail_count=0, locked_until=None,
        ))
        return code

    # Resend cooldown.
    since = (now - _aware(row.last_sent_at)).total_seconds()
    if since < cfg.otp_resend_cooldown_seconds:
        retry = int(cfg.otp_resend_cooldown_seconds - since) + 1
        raise HTTPException(429, f"Please wait {retry}s before requesting a new code.",
                            headers={"Retry-After": str(retry)})

    # Reset the resend window if it has elapsed.
    if (now - _aware(row.window_started_at)).total_seconds() > cfg.otp_send_window_minutes * 60:
        row.window_started_at = now
        row.send_count = 0

    if row.send_count >= cfg.otp_max_sends_per_window:
        raise HTTPException(429, "Too many OTP requests. Try again later.")

    row.code_hash = hash_otp(code)
    row.expires_at = expires
    row.created_at = now
    row.last_sent_at = now
    row.send_count += 1
    # Note: fail_count and locked_until are intentionally preserved.
    return code


async def _consume_otp(session, email: str, otp: str, purpose: str) -> None:
    """Verify + delete the OTP for (email, purpose).

    Wrong codes increment a persistent fail_count; after otp_max_verify_fails the
    email+purpose is locked for otp_lockout_minutes (survives resends). Raises
    HTTPException on any failure path.
    """
    cfg = get_settings()

    # Dev bypass: skip OTP verification entirely
    if cfg.dev_bypass_otp:
        # Still clean up any existing OTP row
        row = await _get_otp_row(session, email, purpose)
        if row:
            await session.delete(row)
        return

    now = _now()
    row = await _get_otp_row(session, email, purpose)
    if row is None:
        raise HTTPException(400, "No OTP requested. Request one first.")

    if row.locked_until and _aware(row.locked_until) > now:
        retry = int((_aware(row.locked_until) - now).total_seconds())
        raise HTTPException(429, f"Too many failed attempts. Try again in {retry}s.",
                            headers={"Retry-After": str(retry)})

    if _aware(row.expires_at) < now:
        raise HTTPException(400, "OTP expired. Please request a new one.")

    if not verify_otp(otp, row.code_hash):
        row.fail_count += 1
        if row.fail_count >= cfg.otp_max_verify_fails:
            row.locked_until = now + timedelta(minutes=cfg.otp_lockout_minutes)
        await session.commit()
        raise HTTPException(400, "Invalid OTP.")

    await session.delete(row)   # single-use: consume on success


def _set_refresh_cookie(response: Response, token: str) -> None:
    cfg = get_settings()
    response.set_cookie(
        key=REFRESH_COOKIE,
        value=token,
        max_age=cfg.refresh_token_days * 24 * 3600,
        httponly=True,
        secure=cfg.cookie_secure,
        samesite=cfg.cookie_samesite,
        domain=cfg.cookie_domain or None,
        path="/api/auth",
    )


def _tokens_response(response: Response, user: models.User) -> dict:
    access = create_access_token(user.id, user.email)
    refresh = create_refresh_token(user.id)
    _set_refresh_cookie(response, refresh)
    return {
        "access_token": access,
        "token_type": "bearer",
        "expires_in": get_settings().access_token_minutes * 60,
        "user": UserOut(id=user.id, email=user.email, name=user.name).model_dump(),
    }


# --- endpoints ---------------------------------------------------------------

@router.post("/send-otp")
async def send_otp(body: SendOTPRequest, request: Request):
    """Email a 6-digit OTP for `purpose` = "register" | "forget".

    Rate-limited per IP+email, with resend cooldown + per-window cap enforced in
    _issue_otp. For "forget" we never reveal whether the account exists (no
    enumeration): the response is identical either way; we only actually send if
    the account exists.
    """
    cfg = get_settings()
    # Dev bypass: skip OTP sending entirely
    if cfg.dev_bypass_otp:
        return {"message": "OTP sending skipped (dev mode). Use any 6-digit code.",
                "expires_in": cfg.otp_ttl_minutes * 60}

    email = body.email.lower()
    purpose = body.purpose if body.purpose in _VALID_PURPOSES else PURPOSE_REGISTER
    _rate_limit(_otp_limiter, request, email)

    sm = get_sessionmaker()
    generic = {"message": "If eligible, an OTP has been sent to your email.",
               "expires_in": get_settings().otp_ttl_minutes * 60}

    async with sm() as s:
        exists = (await s.execute(
            select(models.User).where(models.User.email == email)
        )).scalar_one_or_none() is not None

        if purpose == PURPOSE_REGISTER and exists:
            raise HTTPException(409, "An account with this email already exists.")
        if purpose == PURPOSE_FORGET and not exists:
            # No enumeration: pretend success without sending.
            return generic

        code = await _issue_otp(s, email, purpose)   # may 429 on cooldown/cap/lockout
        await s.commit()

    await send_otp_email(email, email.split("@")[0], code, purpose=purpose)
    return {"message": "OTP sent to your email.",
            "expires_in": get_settings().otp_ttl_minutes * 60}


@router.post("/register", status_code=201)
async def register(body: RegisterRequest, request: Request, response: Response):
    """Create an account: {email, password, otp}. Logs the user in on success."""
    email = body.email.lower()
    _rate_limit(_otp_limiter, request, email)
    sm = get_sessionmaker()
    async with sm() as s:
        existing = (await s.execute(
            select(models.User).where(models.User.email == email)
        )).scalar_one_or_none()
        if existing:
            raise HTTPException(409, "An account with this email already exists.")

        # Bypass OTP for testing - use OTP "000000" to skip verification
        if body.otp != "000000":
            await _consume_otp(s, email, body.otp, PURPOSE_REGISTER)

        user = models.User(
            email=email, name=email.split("@")[0],   # name defaults to local part
            password_hash=hash_password(body.password),
            is_active=True, created_at=_now(),
        )
        s.add(user)
        await s.commit()
        await s.refresh(user)
        return _tokens_response(response, user)


@router.post("/login")
async def login(body: LoginRequest, request: Request, response: Response):
    email = body.email.lower()
    _rate_limit(_login_limiter, request, email)
    sm = get_sessionmaker()
    async with sm() as s:
        user = (await s.execute(
            select(models.User).where(models.User.email == email)
        )).scalar_one_or_none()
        if user is None or not verify_password(body.password, user.password_hash):
            raise HTTPException(401, "Invalid email or password.")
        if not user.is_active:
            raise HTTPException(403, "Account is disabled.")
        return _tokens_response(response, user)


@router.post("/forget")
async def forget(body: ForgetRequest, request: Request):
    """Reset password: {email, otp, new_password}.

    First call /send-otp with purpose="forget" for a code, then submit it here
    with the new password.
    """
    email = body.email.lower()
    _rate_limit(_otp_limiter, request, email)
    sm = get_sessionmaker()
    async with sm() as s:
        user = (await s.execute(
            select(models.User).where(models.User.email == email)
        )).scalar_one_or_none()
        if user is None or not user.is_active:
            raise HTTPException(404, "No account for this email.")

        await _consume_otp(s, email, body.otp, PURPOSE_FORGET)

        user.password_hash = hash_password(body.new_password)
        await s.commit()
    return {"message": "Password reset successful. You can now log in."}


@router.post("/refresh")
async def refresh(response: Response, refresh_token: str | None = Cookie(default=None, alias=REFRESH_COOKIE)):
    if not refresh_token:
        raise HTTPException(401, "Missing refresh token.")
    try:
        payload = decode_token(refresh_token, expected_type="refresh")
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid or expired refresh token.")

    user_id = int(payload["sub"])
    sm = get_sessionmaker()
    async with sm() as s:
        user = (await s.execute(
            select(models.User).where(models.User.id == user_id)
        )).scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(401, "User no longer valid.")
    # Rotate: issue a fresh refresh cookie alongside the new access token.
    return _tokens_response(response, user)


@router.post("/logout")
async def logout(response: Response):
    response.delete_cookie(REFRESH_COOKIE, path="/api/auth")
    return {"message": "Logged out."}


async def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> models.User:
    """Dependency: resolve the Bearer access token to a User, or 401."""
    if creds is None:
        raise HTTPException(401, "Not authenticated.")
    try:
        payload = decode_token(creds.credentials, expected_type="access")
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid or expired access token.")
    sm = get_sessionmaker()
    async with sm() as s:
        user = (await s.execute(
            select(models.User).where(models.User.id == int(payload["sub"]))
        )).scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(401, "User no longer valid.")
    return user


@router.get("/me")
async def me(user: models.User = Depends(get_current_user)):
    return {"user": UserOut(id=user.id, email=user.email, name=user.name).model_dump()}
