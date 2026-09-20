"""Resolve the tradable option expiries per index.

Lifted out of the route body, which inlined scrip-master parsing, date
bucketing and a fallback chain. Behaviour is preserved exactly; only the
structure changed.

Source of truth is Angel's instrument master (real contracts), not calculated
weekly guesses -- NSE/BSE add and skip expiries, so a computed calendar drifts.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime

logger = logging.getLogger(__name__)

# How many distinct expiry MONTHS to return per index. Two covers the near and
# next series, which is everything the dropdown needs.
MONTHS_AHEAD = 2


def _expiry_sort_key(expiry: str) -> datetime:
    """Angel expiry string ('25DEC2026') -> datetime, unparseable sorts last."""
    try:
        return datetime.strptime(expiry.upper(), "%d%b%Y")
    except ValueError:
        return datetime.max


async def list_tradable_expiries(source) -> dict[str, list[str]]:
    """Index -> its future expiries across the next `MONTHS_AHEAD` months.

    Falls back to the nearest-expiry chain cache when the scrip master is
    unavailable, so the dropdown degrades to one option rather than to empty.
    """
    expiries: dict[str, list[str]] = {}

    # Warm the option index so the fallback below has something to read.
    if not getattr(source, "_opt_chains", None) and hasattr(source, "_ensure_option_index"):
        try:
            await source._ensure_option_index()
        except Exception:
            logger.exception("option index warm failed")

    if hasattr(source, "_get_scrip_master"):
        try:
            expiries = await _from_scrip_master(source)
        except Exception:
            logger.exception("scrip-master expiry scan failed; using chain fallback")

    if not expiries:
        expiries = _from_chain_cache(source)

    return expiries


async def _from_scrip_master(source) -> dict[str, list[str]]:
    """Every future OPTIDX expiry per index, limited to the next few months."""
    scrips = await source._get_scrip_master()
    today = datetime.now().date()
    out: dict[str, list[str]] = {}

    for index, (underlying, exchange) in source._OPT_UNDERLYING.items():
        contracts = [
            s for s in scrips
            if s.get("exch_seg") == exchange
            and s.get("instrumenttype") == "OPTIDX"
            and s.get("name") == underlying
        ]
        if not contracts:
            continue

        future = [
            e for e in sorted(
                {c.get("expiry", "") for c in contracts if c.get("expiry")},
                key=_expiry_sort_key,
            )
            if _expiry_sort_key(e).date() >= today
        ]

        by_month: dict[tuple[int, int], list[str]] = defaultdict(list)
        for expiry in future:
            d = _expiry_sort_key(expiry).date()
            by_month[(d.year, d.month)].append(expiry)

        selected: list[str] = []
        for month in sorted(by_month)[:MONTHS_AHEAD]:
            selected.extend(by_month[month])
        if selected:
            out[index] = selected

    return out


def _from_chain_cache(source) -> dict[str, list[str]]:
    """Nearest expiry per index from the in-memory chain cache."""
    chains = getattr(source, "_opt_chains", None) or {}
    return {
        index: [chain["expiry"]]
        for index, chain in chains.items()
        if chain.get("expiry")
    }
