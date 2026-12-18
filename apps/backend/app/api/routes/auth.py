"""Authentication routes: OTP-verified registration + access/refresh login.

Flow (matches the frontend):
  1. POST /api/auth/send-otp     {email, purpose}         -> emails a 6-digit OTP
  2. POST /api/auth/register     {email, otp, password}   -> creates account
  3. POST /api/auth/login        {email, password}        -> tokens
  - Access token (15 min) returned in the JSON body (Bearer).
  - Refresh token (7 days) set as an HTTP-only, Secure, SameSite=None cookie.
  - POST /api/auth/refresh       (cookie) -> new access token
  - POST /api/auth/logout        revokes the refresh token + clears the cookie
  - POST /api/auth/forget        {email, otp, new_password} -> resets password,
                                 ends every existing session
  - GET  /api/auth/me            (Bearer) -> current user
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Literal

import jwt
from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import delete, or_, select
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.core.email import send_account_exists_email, send_otp_email
from app.core.ratelimit import RateLimiter, client_ip
from app.core.security import (
    burn_password_check,
    create_access_token,
    create_refresh_token,
    decode_token,
    generate_otp,
    hash_otp,
    hash_password,
    password_problem,
    verify_otp,
    verify_password,
)
from app.db import models
from app.db.session import get_sessionmaker

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])

# In-memory limiters (one Render instance). Keys:
#   per IP+email  -> slows guessing against one account from one place
#   per IP        -> stops rotating emails (password spraying, inbox bombing)
# The per-account lockout below is stored in the DB and does not depend on IP.
_cfg = get_settings()
_login_limiter = RateLimiter(_cfg.auth_rate_limit, _cfg.auth_rate_window_seconds)
_otp_limiter = RateLimiter(_cfg.auth_rate_limit, _cfg.auth_rate_window_seconds)
_ip_auth_limiter = RateLimiter(_cfg.auth_ip_rate_limit, _cfg.auth_ip_rate_window_seconds)
_ip_otp_limiter = RateLimiter(_cfg.otp_ip_send_limit, _cfg.otp_ip_send_window_seconds)

# One message per failure kind, whatever the reason, so responses never reveal
# whether an email has an account.
GENERIC_OTP_ERROR = "Invalid or expired code."
GENERIC_LOGIN_ERROR = "Invalid email or password."
LOCKED_ERROR = "Too many failed attempts. Please try again later."
OTP_SENT_MESSAGE = "Check your email for a 6-digit code."


def _rate_limit(limiter: RateLimiter, key: str) -> None:
    if not limiter.allow(key):
        retry = limiter.retry_after(key)
        raise HTTPException(429, "Too many requests. Please slow down.",
                            headers={"Retry-After": str(retry)})


def _limit_auth(request: Request, limiter: RateLimiter, email: str) -> None:
    ip = client_ip(request)
    _rate_limit(_ip_auth_limiter, f"ip:{ip}")
    _rate_limit(limiter, f"{ip}:{email}")


REFRESH_COOKIE = "refresh_token"
_bearer = HTTPBearer(auto_error=False)


# --- request/response schemas ------------------------------------------------

# OTP is scoped to its purpose so a register code can't be used for forget.
PURPOSE_REGISTER = "register"
PURPOSE_FORGET = "forget"

_OTP_FIELD = Field(pattern=r"^[0-9]{6}$")


class SendOTPRequest(BaseModel):
    email: EmailStr = Field(max_length=254)
    purpose: Literal["register", "forget"] = PURPOSE_REGISTER


class RegisterRequest(BaseModel):
    email: EmailStr = Field(max_length=254)
    password: str = Field(min_length=8, max_length=128)
    otp: str = _OTP_FIELD


class LoginRequest(BaseModel):
    email: EmailStr = Field(max_length=254)
    password: str = Field(min_length=1, max_length=256)


class ForgetRequest(BaseModel):
    email: EmailStr = Field(max_length=254)
    otp: str = _OTP_FIELD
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
    email+purpose is locked for otp_lockout_minutes (survives resends). Every
    non-lockout failure gives the same message, so the reply never says
    whether a code was ever requested (or whether the account exists).
    """
    cfg = get_settings()

    # Dev bypass (local only: get_settings() forces it off in production).
    if cfg.dev_bypass_otp:
        row = await _get_otp_row(session, email, purpose)
        if row:
            await session.delete(row)
        return

    now = _now()
    row = await _get_otp_row(session, email, purpose)
    if row is None:
        raise HTTPException(400, GENERIC_OTP_ERROR)

    if row.locked_until and _aware(row.locked_until) > now:
        retry = int((_aware(row.locked_until) - now).total_seconds())
        raise HTTPException(429, f"Too many failed attempts. Try again in {retry}s.",
                            headers={"Retry-After": str(retry)})

    if _aware(row.expires_at) < now:
        raise HTTPException(400, GENERIC_OTP_ERROR)

    if not verify_otp(otp, row.code_hash):
        row.fail_count += 1
        if row.fail_count >= cfg.otp_max_verify_fails:
            row.locked_until = now + timedelta(minutes=cfg.otp_lockout_minutes)
        await session.commit()
        raise HTTPException(400, GENERIC_OTP_ERROR)

    await session.delete(row)   # single-use: consume on success


async def _purge_stale(session) -> None:
    """Drop long-expired OTP rows and revoked tokens past their expiry."""
    now = _now()
    await session.execute(delete(models.EmailOTP).where(
        models.EmailOTP.expires_at < now - timedelta(days=1),
        or_(models.EmailOTP.locked_until.is_(None), models.EmailOTP.locked_until < now),
    ))
    await session.execute(delete(models.RevokedToken).where(models.RevokedToken.expires_at < now))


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
    ver = user.token_version or 0
    access = create_access_token(user.id, user.email, ver)
    refresh = create_refresh_token(user.id, ver)
    _set_refresh_cookie(response, refresh)
    return {
        "access_token": access,
        "token_type": "bearer",
        "expires_in": get_settings().access_token_minutes * 60,
        "user": UserOut(id=user.id, email=user.email, name=user.name).model_dump(),
    }


# --- wrong-password lockout for emails with no account ------------------------
# Real accounts keep their lockout on the user row. Emails with no account get
# the same behaviour from this in-memory table, so a lockout reply can't be
# used to tell real accounts apart.
_unknown_fails: dict[str, tuple[int, datetime | None]] = {}


def _unknown_locked(email: str, now: datetime) -> bool:
    _count, until = _unknown_fails.get(email, (0, None))
    return until is not None and until > now


def _unknown_failed(email: str, now: datetime) -> None:
    cfg = get_settings()
    if len(_unknown_fails) > 10_000:
        _unknown_fails.clear()
    count, until = _unknown_fails.get(email, (0, None))
    if until is not None and until <= now:
        count, until = 0, None
    count += 1
    if count >= cfg.login_max_failures:
        _unknown_fails[email] = (0, now + timedelta(minutes=cfg.login_lockout_minutes))
    else:
        _unknown_fails[email] = (count, until)


def _locked_response() -> HTTPException:
    retry = get_settings().login_lockout_minutes * 60
    return HTTPException(429, LOCKED_ERROR, headers={"Retry-After": str(retry)})


# --- endpoints ---------------------------------------------------------------

@router.post("/send-otp")
async def send_otp(body: SendOTPRequest, request: Request, background: BackgroundTasks):
    """Email a 6-digit code for `purpose` = "register" | "forget".

    The reply, the cooldowns and the timing are the same whether or not the
    email has an account (emails go out in the background). Only the inbox
    owner sees the difference:
      register + new email      -> the sign-up code
      register + existing email -> "you already have an account" notice
      forget   + existing email -> the reset code
      forget   + unknown email  -> nothing
    """
    cfg = get_settings()
    if cfg.dev_bypass_otp:
        return {"message": "OTP sending skipped (dev mode). Use any 6-digit code.",
                "expires_in": cfg.otp_ttl_minutes * 60}

    email = body.email.lower()
    purpose = body.purpose
    ip = client_ip(request)
    _rate_limit(_ip_otp_limiter, f"ip:{ip}")
    _rate_limit(_otp_limiter, f"{ip}:{email}")

    sm = get_sessionmaker()
    async with sm() as s:
        await _purge_stale(s)
        user = (await s.execute(
            select(models.User).where(models.User.email == email)
        )).scalar_one_or_none()
        # Same cooldown / resend cap / lockout for every email.
        code = await _issue_otp(s, email, purpose)
        await s.commit()

    if purpose == PURPOSE_REGISTER:
        if user is None:
            background.add_task(send_otp_email, email, email.split("@")[0], code, purpose=purpose)
        elif user.is_active:
            background.add_task(send_account_exists_email, email)
    elif user is not None and user.is_active:
        background.add_task(send_otp_email, email, email.split("@")[0], code, purpose=purpose)

    return {"message": OTP_SENT_MESSAGE, "expires_in": cfg.otp_ttl_minutes * 60}


@router.post("/register", status_code=201)
async def register(body: RegisterRequest, request: Request, response: Response):
    """Create an account: {email, password, otp}. Logs the user in on success."""
    email = body.email.lower()
    _limit_auth(request, _otp_limiter, email)
    problem = password_problem(body.password, email)
    if problem:
        raise HTTPException(400, problem)

    sm = get_sessionmaker()
    async with sm() as s:
        existing = (await s.execute(
            select(models.User).where(models.User.email == email)
        )).scalar_one_or_none()

        # Always verify the emailed code (no master code). An existing email
        # never received a sign-up code, so it fails here like any wrong code.
        await _consume_otp(s, email, body.otp, PURPOSE_REGISTER)
        if existing is not None:
            raise HTTPException(400, GENERIC_OTP_ERROR)

        user = models.User(
            email=email, name=email.split("@")[0],   # name defaults to local part
            password_hash=hash_password(body.password),
            is_active=True, created_at=_now(), token_version=0, failed_logins=0,
        )
        s.add(user)
        try:
            await s.commit()
        except IntegrityError:
            await s.rollback()
            raise HTTPException(400, GENERIC_OTP_ERROR)
        await s.refresh(user)
        return _tokens_response(response, user)


@router.post("/login")
async def login(body: LoginRequest, request: Request, response: Response):
    cfg = get_settings()
    email = body.email.lower()
    _limit_auth(request, _login_limiter, email)
    now = _now()

    sm = get_sessionmaker()
    async with sm() as s:
        user = (await s.execute(
            select(models.User).where(models.User.email == email)
        )).scalar_one_or_none()

        if user is None:
            if _unknown_locked(email, now):
                raise _locked_response()
            burn_password_check(body.password)   # same time as a real check
            _unknown_failed(email, now)
            raise HTTPException(401, GENERIC_LOGIN_ERROR)

        if user.locked_until and _aware(user.locked_until) > now:
            raise _locked_response()

        # A password equal to the email (old seeded test accounts) is a guessable
        # guest credential: never accept it.
        ok = (verify_password(body.password, user.password_hash)
              and body.password.strip().lower() != email)
        if not ok:
            fails = (user.failed_logins or 0) + 1
            if fails >= cfg.login_max_failures:
                user.locked_until = now + timedelta(minutes=cfg.login_lockout_minutes)
                fails = 0
            user.failed_logins = fails
            await s.commit()
            raise HTTPException(401, GENERIC_LOGIN_ERROR)

        if not user.is_active:
            raise HTTPException(403, "Account is disabled.")

        if user.failed_logins or user.locked_until:
            user.failed_logins = 0
            user.locked_until = None
            await s.commit()
        return _tokens_response(response, user)


@router.post("/forget")
async def forget(body: ForgetRequest, request: Request):
    """Reset password: {email, otp, new_password}.

    First call /send-otp with purpose="forget" for a code, then submit it here
    with the new password. A successful reset signs out every existing session.
    """
    email = body.email.lower()
    _limit_auth(request, _otp_limiter, email)
    problem = password_problem(body.new_password, email)
    if problem:
        raise HTTPException(400, problem)

    sm = get_sessionmaker()
    async with sm() as s:
        user = (await s.execute(
            select(models.User).where(models.User.email == email)
        )).scalar_one_or_none()

        await _consume_otp(s, email, body.otp, PURPOSE_FORGET)
        if user is None or not user.is_active:
            raise HTTPException(400, GENERIC_OTP_ERROR)

        user.password_hash = hash_password(body.new_password)
        user.token_version = (user.token_version or 0) + 1   # end all sessions
        user.failed_logins = 0
        user.locked_until = None
        await s.commit()
    return {"message": "Password reset successful. You can now log in."}


async def _is_revoked(session, jti: str | None) -> bool:
    if not jti:
        return False
    return (await session.get(models.RevokedToken, jti)) is not None


@router.post("/refresh")
async def refresh(response: Response, refresh_token: str | None = Cookie(default=None, alias=REFRESH_COOKIE)):
    if not refresh_token:
        raise HTTPException(401, "Missing refresh token.")
    try:
        payload = decode_token(refresh_token, expected_type="refresh")
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, TypeError, ValueError):
        raise HTTPException(401, "Invalid or expired refresh token.")

    sm = get_sessionmaker()
    async with sm() as s:
        user = await s.get(models.User, user_id)
        revoked = await _is_revoked(s, payload.get("jti"))
    if (user is None or not user.is_active or revoked
            or int(payload.get("ver", 0)) != (user.token_version or 0)):
        raise HTTPException(401, "Invalid or expired refresh token.")
    # Rotate: issue a fresh refresh cookie alongside the new access token.
    return _tokens_response(response, user)


@router.post("/logout")
async def logout(response: Response, refresh_token: str | None = Cookie(default=None, alias=REFRESH_COOKIE)):
    """Revoke this session's refresh token server-side and clear the cookie."""
    if refresh_token:
        try:
            payload = decode_token(refresh_token, expected_type="refresh")
            jti = payload.get("jti")
            if jti:
                exp = datetime.fromtimestamp(int(payload["exp"]), tz=timezone.utc)
                sm = get_sessionmaker()
                async with sm() as s:
                    if not await _is_revoked(s, jti):
                        s.add(models.RevokedToken(jti=jti, expires_at=exp))
                    await _purge_stale(s)
                    await s.commit()
        except (jwt.PyJWTError, KeyError, TypeError, ValueError):
            pass   # expired / invalid token: nothing to revoke
        except Exception:
            logger.exception("logout: could not record revoked token")
    cfg = get_settings()
    response.delete_cookie(
        REFRESH_COOKIE, path="/api/auth", domain=cfg.cookie_domain or None,
        secure=cfg.cookie_secure, httponly=True, samesite=cfg.cookie_samesite,
    )
    return {"message": "Logged out."}


async def user_from_access_token(token: str | None) -> models.User | None:
    """Resolve an access token to an active User whose sessions are still valid."""
    if not token:
        return None
    try:
        payload = decode_token(token, expected_type="access")
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, TypeError, ValueError):
        return None
    sm = get_sessionmaker()
    async with sm() as s:
        user = await s.get(models.User, user_id)
    if user is None or not user.is_active:
        return None
    if int(payload.get("ver", 0)) != (user.token_version or 0):
        return None
    return user


async def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> models.User:
    """Dependency: resolve the Bearer access token to a User, or 401."""
    if creds is None:
        raise HTTPException(401, "Not authenticated.")
    user = await user_from_access_token(creds.credentials)
    if user is None:
        raise HTTPException(401, "Invalid or expired access token.")
    return user


async def require_admin(user: models.User = Depends(get_current_user)) -> models.User:
    """Dependency: signed-in user with is_admin set in the database, else 403."""
    if not getattr(user, "is_admin", False):
        raise HTTPException(403, "Admin role required.")
    return user


@router.get("/me")
async def me(user: models.User = Depends(get_current_user)):
    return {"user": UserOut(id=user.id, email=user.email, name=user.name).model_dump()}
