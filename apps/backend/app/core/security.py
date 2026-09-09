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


def create_access_token(user_id: int, email: str) -> str:
    cfg = get_settings()
    payload = {
        "sub": str(user_id),
        "email": email,
        "type": "access",
        "iat": _now(),
        "exp": _now() + timedelta(minutes=cfg.access_token_minutes),
    }
    return jwt.encode(payload, cfg.jwt_secret, algorithm=cfg.jwt_algorithm)


def create_refresh_token(user_id: int) -> str:
    cfg = get_settings()
    payload = {
        "sub": str(user_id),
        "type": "refresh",
        "iat": _now(),
        "exp": _now() + timedelta(days=cfg.refresh_token_days),
        # A random jti makes each refresh token unique (room for future
        # server-side revocation if needed).
        "jti": secrets.token_hex(8),
    }
    return jwt.encode(payload, cfg.jwt_secret, algorithm=cfg.jwt_algorithm)


def decode_token(token: str, expected_type: str | None = None) -> dict:
    """Decode + validate a JWT. Raises jwt.PyJWTError on any problem."""
    cfg = get_settings()
    payload = jwt.decode(token, cfg.jwt_secret, algorithms=[cfg.jwt_algorithm])
    if expected_type and payload.get("type") != expected_type:
        raise jwt.InvalidTokenError(f"expected {expected_type} token")
    return payload
