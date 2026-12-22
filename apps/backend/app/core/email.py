"""Transactional email via Brevo (SendGrid-family) HTTP API.

If no BREVO_API_KEY is configured, the OTP is logged instead of sent so the
whole flow still works in dev. Never raises into the request path.
"""
from __future__ import annotations

import html
import logging

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)

BREVO_URL = "https://api.brevo.com/v3/smtp/email"


async def send_otp_email(to_email: str, to_name: str, code: str, purpose: str = "register") -> bool:
    """Email a 6-digit OTP. Returns True if handed off to Brevo (or logged).

    `purpose` selects the copy: "register" (verify email) or "reset"
    (password reset).
    """
    cfg = get_settings()

    if not cfg.brevo_api_key:
        # Dev fallback: no provider configured -> log it loudly.
        logger.warning("EMAIL DISABLED (no BREVO_API_KEY). [%s] OTP for %s = %s",
                       purpose, to_email, code)
        return True

    if purpose == "reset":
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
    headers = {"api-key": cfg.brevo_api_key, "content-type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(BREVO_URL, json=payload, headers=headers)
            resp.raise_for_status()
        logger.info("OTP email sent to %s", to_email)
        return True
    except Exception:
        logger.exception("Brevo send failed for %s", to_email)
        return False


async def send_group_invite_email(
    to_email: str, inviter: str, group: str, link: str, code: str, days: int
) -> bool:
    """Email a Trade Sharing group invitation. Returns True only if Brevo took it."""
    cfg = get_settings()
    if not cfg.brevo_api_key:
        logger.warning("EMAIL DISABLED (no BREVO_API_KEY). Group invite not emailed.")
        return False

    who, grp = html.escape(inviter), html.escape(group)
    payload = {
        "sender": {"email": cfg.email_from, "name": cfg.email_from_name},
        "to": [{"email": to_email, "name": to_email}],
        "subject": " ".join(f"{inviter} invited you to {group} on TradePulsar".split()),
        "htmlContent": (
            f"<div style='font-family:sans-serif'>"
            f"<h2>Join {grp}</h2>"
            f"<p>{who} invited you to a private trade sharing group on TradePulsar.</p>"
            f"<p><a href='{html.escape(link)}'>Open the invitation</a></p>"
            f"<p>Sign in or register with this email address first. If the group does not "
            f"open after signing in, click the link again, or go to Trade Chat &gt; Trade "
            f"Sharing &gt; Join with code and enter:</p>"
            f"<p style='font-size:18px;font-weight:bold'>{html.escape(code)}</p>"
            f"<p>The invitation expires in {days} days. "
            f"If you don't know {who}, ignore this email.</p>"
            f"</div>"
        ),
    }
    headers = {"api-key": cfg.brevo_api_key, "content-type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(BREVO_URL, json=payload, headers=headers)
            resp.raise_for_status()
        logger.info("Group invite email handed to Brevo")
        return True
    except Exception:
        logger.exception("Brevo group invite send failed")
        return False
