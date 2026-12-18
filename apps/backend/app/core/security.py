"""Security primitives: password hashing, JWT access/refresh, OTP codes.

Uses bcrypt directly (not passlib) to avoid passlib/bcrypt version friction.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from app.core.config import get_settings

# --- passwords ---------------------------------------------------------------

def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False


# A real bcrypt hash of a random throwaway value. Login checks an unknown email
# against it so the response takes as long as a real password check and does
# not reveal whether the account exists.
_DUMMY_HASH = bcrypt.hashpw(secrets.token_bytes(16), bcrypt.gensalt()).decode("utf-8")


def burn_password_check(plain: str) -> None:
    """Spend the same time as verify_password for an account that doesn't exist."""
    verify_password(plain, _DUMMY_HASH)


# bcrypt only reads the first 72 bytes (newer versions reject longer input).
MAX_PASSWORD_BYTES = 72


def password_problem(password: str, email: str) -> str | None:
    """Return a user-facing reason the password can't be used, or None."""
    if len(password) < 8:
        return "Password must be at least 8 characters."
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        return "Password is too long (max 72 bytes)."
    if password.strip().lower() == email.strip().lower():
        return "Password must not be the same as your email address."
    return None


# --- OTP ---------------------------------------------------------------------

def generate_otp() -> str:
    """A cryptographically-random 6-digit code (zero-padded)."""
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_otp(code: str) -> str:
    """HMAC the OTP with the JWT secret so the DB never stores it plaintext."""
    secret = get_settings().jwt_secret.encode("utf-8")
    return hmac.new(secret, code.encode("utf-8"), hashlib.sha256).hexdigest()


def verify_otp(code: str, code_hash: str) -> bool:
    return hmac.compare_digest(hash_otp(code), code_hash)


# --- JWT ---------------------------------------------------------------------

def _now() -> datetime:
    return datetime.now(timezone.utc)


def create_access_token(user_id: int, email: str, ver: int = 0) -> str:
    cfg = get_settings()
    payload = {
        "sub": str(user_id),
        "email": email,
        "type": "access",
        # Session generation: bumped on password reset so every older token
        # (access and refresh) stops working at once.
        "ver": int(ver or 0),
        "iat": _now(),
        "exp": _now() + timedelta(minutes=cfg.access_token_minutes),
    }
    return jwt.encode(payload, cfg.jwt_secret, algorithm=cfg.jwt_algorithm)


def create_refresh_token(user_id: int, ver: int = 0) -> str:
    cfg = get_settings()
    payload = {
        "sub": str(user_id),
        "type": "refresh",
        "ver": int(ver or 0),
        "iat": _now(),
        "exp": _now() + timedelta(days=cfg.refresh_token_days),
        # A random jti makes each refresh token unique, so logout can revoke
        # exactly this one (see models.RevokedToken).
        "jti": secrets.token_hex(16),
    }
    return jwt.encode(payload, cfg.jwt_secret, algorithm=cfg.jwt_algorithm)


def decode_token(token: str, expected_type: str | None = None) -> dict:
    """Decode + validate a JWT. Raises jwt.PyJWTError on any problem."""
    cfg = get_settings()
    payload = jwt.decode(
        token, cfg.jwt_secret, algorithms=[cfg.jwt_algorithm],
        options={"require": ["exp", "sub", "type"]},
    )
    if expected_type and payload.get("type") != expected_type:
        raise jwt.InvalidTokenError(f"expected {expected_type} token")
    return payload
