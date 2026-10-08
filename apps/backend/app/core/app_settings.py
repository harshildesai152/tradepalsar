"""Centralized system settings runtime state and persistence helpers.

Provides in-memory caching for synchronous background job checks with async DB
write-through so settings persist across server restarts.
"""
from __future__ import annotations

import logging
from typing import Any

from app.db import repository

logger = logging.getLogger(__name__)

SETTING_UPDATE_ALL_EXPIRIES = "update_all_expiries_last_2_months"

# In-memory cache for fast O(1) synchronous reads in background loops.
_settings_cache: dict[str, str] = {
    SETTING_UPDATE_ALL_EXPIRIES: "false"  # Default OFF (Rate-limit saver mode)
}


async def load_settings_from_db() -> None:
    """Load persisted system settings from the database at startup."""
    try:
        val = await repository.get_system_setting(SETTING_UPDATE_ALL_EXPIRIES, "false")
        _settings_cache[SETTING_UPDATE_ALL_EXPIRIES] = str(val).lower()
        logger.info(
            "System setting loaded: %s = %s",
            SETTING_UPDATE_ALL_EXPIRIES,
            _settings_cache[SETTING_UPDATE_ALL_EXPIRIES],
        )
    except Exception:
        logger.exception("Failed to load system settings from database")


def is_update_all_expiries_enabled() -> bool:
    """True when 'Update All Expiries (Last 2 Months)' is enabled (ON).

    When False (OFF), ingestion loops fetch only the nearest upcoming expiry
    per index to save Angel One REST API rate limit budget.
    """
    return _settings_cache.get(SETTING_UPDATE_ALL_EXPIRIES, "false") in ("true", "1", "yes")


async def set_update_all_expiries_enabled(enabled: bool) -> bool:
    """Update the setting in runtime cache and persist to database."""
    val_str = "true" if enabled else "false"
    _settings_cache[SETTING_UPDATE_ALL_EXPIRIES] = val_str
    try:
        await repository.set_system_setting(SETTING_UPDATE_ALL_EXPIRIES, val_str)
        logger.info("System setting updated: %s = %s", SETTING_UPDATE_ALL_EXPIRIES, val_str)
    except Exception:
        logger.exception("Failed to persist system setting %s to database", SETTING_UPDATE_ALL_EXPIRIES)
    return enabled
