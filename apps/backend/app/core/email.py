"""Transactional email via Brevo (SendGrid-family) HTTP API.

If no BREVO_API_KEY is configured, the OTP is logged instead of sent so the
whole flow still works in dev. Never raises into the request path.
"""
from __future__ import annotations

import logging

import httpx

from app.core.config import get_settings, is_production

logger = logging.getLogger(__name__)

BREVO_URL = "https://api.brevo.com/v3/smtp/email"


async def send_otp_email(to_email: str, to_name: str, code: str, purpose: str = "register") -> bool:
    """Email a 6-digit OTP. Returns True if handed off to Brevo (or logged).

    `purpose` selects the copy: "register" (verify email) or "reset"
    (password reset).
    """
    cfg = get_settings()

    if not cfg.brevo_api_key:
        if is_production():
            # Never write a live sign-in code into the production logs.
            logger.error("EMAIL DISABLED (no BREVO_API_KEY): [%s] code for %s NOT sent", purpose, to_email)
            return False
        # Dev fallback: no provider configured -> log it loudly.
        logger.warning("EMAIL DISABLED (no BREVO_API_KEY). [%s] OTP for %s = %s",
                       purpose, to_email, code)
        return True

    if purpose in ("reset", "forget"):
        subject = "Your TradePulsar password reset code"
        heading = "Reset your password"
        lead = "Use this code to reset your TradePulsar password:"
    else:
        subject = "Your TradePulsar verification code"
        heading = "Verify your email"
        lead = "Your TradePulsar verification code is:"

    payload = {
        "sender": {"email": cfg.email_from, "name": cfg.email_from_name},
        "to": [{"email": to_email, "name": to_name or to_email}],
        "subject": subject,
        "htmlContent": (
            f"<div style='font-family:sans-serif'>"
            f"<h2>{heading}</h2>"
            f"<p>{lead}</p>"
            f"<p style='font-size:28px;font-weight:bold;letter-spacing:4px'>{code}</p>"
            f"<p>It expires in {cfg.otp_ttl_minutes} minutes. "
            f"If you didn't request this, ignore this email.</p>"
            f"</div>"
        ),
    }
    return await _send(payload, to_email)


async def send_account_exists_email(to_email: str) -> bool:
    """Sent instead of a sign-up code when the email already has an account.

    The sign-up API answers the same way for new and existing emails (so it
    can't be used to find out who has an account); the real owner learns the
    truth here, in their own inbox.
    """
    cfg = get_settings()
    if not cfg.brevo_api_key:
        logger.warning("EMAIL DISABLED (no BREVO_API_KEY): account-exists notice for %s not sent", to_email)
        return False
    payload = {
        "sender": {"email": cfg.email_from, "name": cfg.email_from_name},
        "to": [{"email": to_email, "name": to_email}],
        "subject": "You already have a TradePulsar account",
        "htmlContent": (
            "<div style='font-family:sans-serif'>"
            "<h2>You already have an account</h2>"
            "<p>Someone tried to sign up for TradePulsar with this email address, "
            "but it already has an account. Sign in, or use \"Forgot password\" "
            "to set a new password.</p>"
            "<p>If this wasn't you, you can ignore this email.</p>"
            "</div>"
        ),
    }
    return await _send(payload, to_email)


async def _send(payload: dict, to_email: str) -> bool:
    cfg = get_settings()
    headers = {"api-key": cfg.brevo_api_key, "content-type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(BREVO_URL, json=payload, headers=headers)
            resp.raise_for_status()
        logger.info("Email sent to %s", to_email)
        return True
    except Exception:
        logger.exception("Brevo send failed for %s", to_email)
        return False
