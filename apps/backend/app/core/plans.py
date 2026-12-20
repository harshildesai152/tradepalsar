"""Subscription plan catalogue and plan-state resolution.

Single source of truth for what a plan is called, what it costs and which
product areas it carries. The Account page renders whatever this module
reports -- nothing about a plan is hardcoded in the frontend.

The per-user plan itself lives on `users.plan` / `users.plan_started_at` /
`users.plan_expires_at` in the database; this module only interprets those
columns. No market data, prices or dates are invented here: the catalogue is
product configuration, the user's plan record is read from the DB.

NOTE (not yet built): plan entitlements are *reported* here but are not yet
enforced on the feature routes themselves. Gating each page/route by plan is
separate work; until it lands every account can still reach every page.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

PLAN_FREE = "free"
PLAN_PREMIUM = "premium"
VALID_PLANS = (PLAN_FREE, PLAN_PREMIUM)
DEFAULT_PLAN = PLAN_FREE

# Product areas a plan can carry. `key` matches the app's own sections.
FEATURE_CATALOGUE: list[dict[str, str]] = [
    {"key": "sectorscope", "label": "Sector Scope & Sector Strength"},
    {"key": "oianalytics", "label": "Index OI Analytics"},
    {"key": "stock_oi", "label": "Stock & Sectorial OI Analytics"},
    {"key": "buildup", "label": "Futures Build-up"},
    {"key": "cz", "label": "CZ Scanner"},
    {"key": "signals", "label": "Trade Signals"},
    {"key": "dmpe", "label": "DMPE / MPI Market Pulse"},
    {"key": "watchlist", "label": "Watchlists"},
    {"key": "journal", "label": "Trade Journal"},
    {"key": "realtime", "label": "Real-time live market data"},
]

PLANS: dict[str, dict[str, Any]] = {
    PLAN_FREE: {
        "id": PLAN_FREE,
        "label": "Free",
        "tagline": "Core market structure, delayed depth.",
        "price_inr": 0,
        "billing_period": "forever",
        "is_paid": False,
        "features": [
            "sectorscope",
            "oianalytics",
            "watchlist",
            "journal",
        ],
    },
    PLAN_PREMIUM: {
        "id": PLAN_PREMIUM,
        "label": "Premium",
        "tagline": "Every scanner, every signal, live.",
        "price_inr": 0,          # billing is not live yet -- see upgrade_mode
        "billing_period": "monthly",
        "is_paid": True,
        "features": [f["key"] for f in FEATURE_CATALOGUE],
    },
}

# No payment gateway is wired up yet, so the UI must not pretend to charge.
UPGRADE_MODE = "contact"
UPGRADE_NOTE = "Billing is not live yet. Contact support to move to Premium."


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime | None) -> datetime | None:
    """Treat a naive timestamp as UTC (SQLite round-trips drop the tzinfo)."""
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def normalize_plan(value: str | None) -> str:
    """Map a stored plan string to a known plan id, defaulting to free."""
    v = (value or "").strip().lower()
    return v if v in VALID_PLANS else DEFAULT_PLAN


def plan_features(plan_id: str) -> list[dict[str, Any]]:
    """Full catalogue annotated with whether `plan_id` includes each area."""
    included = set(PLANS[normalize_plan(plan_id)]["features"])
    return [
        {"key": f["key"], "label": f["label"], "included": f["key"] in included}
        for f in FEATURE_CATALOGUE
    ]


def plan_catalogue() -> list[dict[str, Any]]:
    """Every plan with its annotated feature matrix, for the compare table."""
    return [
        {
            "id": p["id"],
            "label": p["label"],
            "tagline": p["tagline"],
            "price_inr": p["price_inr"],
            "billing_period": p["billing_period"],
            "is_paid": p["is_paid"],
            "features": plan_features(p["id"]),
        }
        for p in PLANS.values()
    ]


def resolve_plan_state(
    plan: str | None,
    started_at: datetime | None,
    expires_at: datetime | None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Interpret a user's stored plan columns into display-ready state.

    A paid plan whose `expires_at` has passed is reported as expired and the
    *effective* plan drops back to free, so the page can never show paid
    access that the account no longer has.
    """
    now = now or _now()
    stored = normalize_plan(plan)
    started_at = _aware(started_at)
    expires_at = _aware(expires_at)

    is_paid = PLANS[stored]["is_paid"]
    expired = bool(is_paid and expires_at is not None and expires_at <= now)
    effective = DEFAULT_PLAN if expired else stored

    if not is_paid:
        status = "active"
    elif expired:
        status = "expired"
    else:
        status = "active"

    # Days left only means something for a paid plan with a real end date.
    days_remaining: int | None = None
    total_days: int | None = None
    elapsed_days: int | None = None
    if is_paid and expires_at is not None:
        days_remaining = max(0, (expires_at - now).days)
        if started_at is not None and expires_at > started_at:
            total_days = max(1, (expires_at - started_at).days)
            elapsed_days = max(0, min(total_days, (now - started_at).days))

    meta = PLANS[effective]
    return {
        "plan": effective,
        "plan_label": meta["label"],
        "tagline": meta["tagline"],
        "stored_plan": stored,
        "is_paid": meta["is_paid"],
        "status": status,
        "is_lifetime": bool(is_paid and expires_at is None and not expired),
        "started_at": started_at.isoformat() if started_at else None,
        "expires_at": expires_at.isoformat() if expires_at else None,
        "days_remaining": days_remaining,
        "total_days": total_days,
        "elapsed_days": elapsed_days,
        "features": plan_features(effective),
        "upgrade_mode": UPGRADE_MODE,
        "upgrade_note": UPGRADE_NOTE,
        "can_upgrade": effective != PLAN_PREMIUM,
    }
