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

from app.core.timeframes import IST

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
    """Index -> its tradable expiries based on the 'Update All Expiries (Last 2 Months)' setting.

    When switch is OFF: returns [nearest_expiry] per index.
    When switch is ON: returns all valid expiries in the 2-month range per index.
    """
    from app.data.angel_one import OPT_UNDERLYING

    expiries: dict[str, list[str]] = {}

    # Warm the option index so the fallback below has something to read.
    if not getattr(source, "_opt_chains", None) and hasattr(source, "_ensure_option_index"):
        try:
            await source._ensure_option_index()
        except Exception:
            logger.exception("option index warm failed")

    if hasattr(source, "get_available_expiries"):
        for index in OPT_UNDERLYING.keys():
            try:
                all_exps = await source.get_available_expiries(index)
                if all_exps:
                    target_exps = await resolve_target_expiries(source, index, all_exps)
                    if target_exps:
                        expiries[index] = target_exps
            except Exception:
                logger.exception("get_available_expiries failed for %s", index)

    if not expiries and hasattr(source, "_get_scrip_master"):
        try:
            expiries = await _from_scrip_master(source)
        except Exception:
            logger.exception("scrip-master expiry scan failed; using chain fallback")

    if not expiries:
        expiries = _from_chain_cache(source)

    return expiries


async def _from_scrip_master(source) -> dict[str, list[str]]:
    """Every future OPTIDX expiry per index, limited to the configured expiry setting range."""
    from app.core.app_settings import is_update_all_expiries_enabled

    scrips = await source._get_scrip_master()
    today = datetime.now(IST).date()
    out: dict[str, list[str]] = {}
    update_all = is_update_all_expiries_enabled()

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

        if not future:
            continue

        if not update_all:
            selected = [future[0]]
        else:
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


async def resolve_target_expiries(source, index: str, all_expiries: list[str] | None = None) -> list[str]:
    """Determine the active expiries to fetch/update for `index` based on app settings.

    When 'Update All Expiries (Last 2 Months)' is OFF:
        Returns ONLY [nearest_expiry], where nearest_expiry is the first valid expiry >= today.
    When ON:
        Returns all valid expiries returned by Angel One covering the configured 2-month range.
    """
    from app.core.app_settings import is_update_all_expiries_enabled

    if all_expiries is None:
        if hasattr(source, "get_available_expiries"):
            all_expiries = await source.get_available_expiries(index)
        else:
            all_expiries = []

    today = datetime.now(IST).date()

    # Filter future valid expiries >= today
    future_expiries = [
        exp for exp in all_expiries
        if exp and _expiry_sort_key(exp).date() >= today
    ]
    future_expiries.sort(key=_expiry_sort_key)

    if not future_expiries:
        return []

    # Switch = OFF: fetch ONLY the nearest upcoming valid expiry
    if not is_update_all_expiries_enabled():
        return [future_expiries[0]]

    # Switch = ON: fetch expiries covering the last 2 months / 2-month range
    by_month: dict[tuple[int, int], list[str]] = defaultdict(list)
    for expiry in future_expiries:
        d = _expiry_sort_key(expiry).date()
        by_month[(d.year, d.month)].append(expiry)

    selected: list[str] = []
    for month in sorted(by_month.keys())[:MONTHS_AHEAD]:
        selected.extend(by_month[month])

    return selected if selected else future_expiries[:6]

