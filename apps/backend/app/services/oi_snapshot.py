"""Resolve one index's option-chain snapshot, with durable fallbacks.

The snapshot answers "what does the chain look like right now". It is NOT a
thin wrapper over the history series: 13 of its fields (buildup / unwinding /
prev totals / the pct family) are not stored at all, and are recomputed from
the persisted strike rows on every read.

Resolution order, most-fresh first:

    1. in-memory   the orchestrator's live chain, updated by the collector loop
    2. Redis       a cached snapshot, within the cache TTL
    3. Postgres    the newest stored bucket + its strikes, re-derived
    4. 404         only when the index genuinely has no tradable options

Deliberately NO Angel fetch. Angel is rate-limited and the collector loops own
that budget; letting a user-triggered request hit Angel is exactly the 26-40s
in-request stall that `app/engine/oi_backfill.py` was written to remove. This
reads what the collector already wrote.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

from app.engine.oi_analytics import StrikeRow, derive_chain_totals, nearest_strike

logger = logging.getLogger(__name__)

# How the snapshot was obtained, surfaced to clients as `source`.
SOURCE_LIVE = "live"
SOURCE_CACHE = "cache"
SOURCE_STORED = "stored"


@dataclass(slots=True)
class Snapshot:
    """A resolved chain plus the provenance the client needs to judge it."""

    index: str
    expiry: str | None
    spot: float
    atm_strike: float
    strikes: list[dict]
    totals: dict
    source: str
    as_of: datetime | None
    change_basis: str | None = None
    prev_close_date: str | None = None


def format_indian_number(value: float) -> str:
    """Group digits Indian-style: 19845125 -> "1,98,45,125".

    Last three digits, then pairs. Moved verbatim out of `dashboard.py` (it was
    a private route helper) because more than one endpoint formats totals.
    """
    s = str(int(value))
    if len(s) <= 3:
        return s
    result = s[-3:]
    s = s[:-3]
    while s:
        result = s[-2:] + "," + result
        s = s[:-2]
    return result


def _to_strike_rows(raw: list[dict]) -> list[StrikeRow]:
    """Coerce stored/live strike dicts into the engine's StrikeRow model."""
    rows: list[StrikeRow] = []
    for s in raw or []:
        if not isinstance(s, dict):
            continue
        rows.append(
            StrikeRow(
                strike=float(s.get("strike") or 0),
                call_oi=float(s.get("call_oi") or 0),
                put_oi=float(s.get("put_oi") or 0),
                call_oi_change=float(s.get("call_oi_change") or 0),
                put_oi_change=float(s.get("put_oi_change") or 0),
                call_ltp=float(s.get("call_ltp") or 0),
                put_ltp=float(s.get("put_ltp") or 0),
                call_volume=float(s.get("call_volume") or 0),
                put_volume=float(s.get("put_volume") or 0),
            )
        )
    return rows


def _serialise_strikes(rows: list[StrikeRow], expiry: str | None) -> list[dict]:
    """StrikeRow -> wire dict."""
    out = []
    for s in rows:
        out.append({
            "strike": s.strike,
            "call_oi": s.call_oi,
            "put_oi": s.put_oi,
            "call_oi_change": s.call_oi_change,
            "put_oi_change": s.put_oi_change,
            "call_ltp": s.call_ltp,
            "put_ltp": s.put_ltp,
            "call_volume": s.call_volume,
            "put_volume": s.put_volume,
            "expiry": expiry,
        })
    return out


def _build(index: str, data: dict, source: str, as_of: datetime | None) -> Snapshot:
    """Assemble a Snapshot from any source, always re-deriving the totals.

    Re-deriving (rather than trusting whatever the source carried) is what makes
    a restored snapshot equal a live one: storage only holds 10 of the 23
    aggregate fields, so a stored payload alone would report zeros for buildup,
    unwinding and every pct.
    """
    strike_rows = _to_strike_rows(data.get("strikes", []))
    strike_rows.sort(key=lambda s: s.strike)
    spot = float(data.get("spot") or 0)
    expiry = data.get("expiry")
    totals = derive_chain_totals(strike_rows)

    return Snapshot(
        index=index,
        expiry=expiry,
        spot=spot,
        # Prefer the stored ATM, but recompute when absent or stale-looking.
        atm_strike=float(data.get("atm_strike") or 0) or nearest_strike(spot, strike_rows),
        strikes=_serialise_strikes(strike_rows, expiry),
        totals=totals,
        source=source,
        as_of=as_of,
        # Live rows say whether *_change is vs prev close; stored rows don't.
        change_basis=data.get("change_basis"),
        prev_close_date=data.get("prev_close_date"),
    )


def _parse_as_of(value):
    """Cached buckets come back as ISO strings; live ones are datetimes."""
    if value is None or isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


async def resolve_snapshot(orch, index: str, expiry: str | None = None) -> Snapshot | None:
    """Best available chain for `index`, or None when nothing exists anywhere.

    Order: in-memory -> Redis -> Postgres. The Redis step exists because the
    Postgres fallback runs a two-table read (summary + every strike row) on a
    path hit by every page load once the market closes and nothing is live --
    exactly when it is pure repeated work. SOURCE_CACHE was declared for this
    from the start but never actually reachable.
    """
    live = orch.state.oi_analytics.get(index) if orch else None
    if live and (not expiry or str(live.get("expiry")) == str(expiry)):
        # as_of = when the chain data was observed, not when we last re-ran it.
        as_of = _parse_as_of(live.get("as_of")) or getattr(orch.state, "oi_updated_at", None)
        return _build(index, live, SOURCE_LIVE, as_of)

    from app.core.config import get_settings
    from app.db.cache import get_snapshot, set_snapshot

    cache_key_index = f"{index}:{expiry}" if expiry else index
    try:
        cached = await get_snapshot(cache_key_index)
    except Exception:
        logger.exception("snapshot cache read failed for %s", cache_key_index)
        cached = None

    if cached:
        await _rebase_stored(index, cached)
        return _build(index, cached, SOURCE_CACHE, _parse_as_of(cached.get("bucket")))

    # Nothing live or cached: the process restarted, it is pre-open, or the
    # market is closed. Fall back to the newest persisted bucket so the page
    # shows the previous session instead of 404-ing.
    from app.db.repository import latest_index_oi_snapshot

    try:
        stored = await latest_index_oi_snapshot(index, expiry=expiry)
    except Exception:
        logger.exception("stored OI snapshot lookup failed for %s", index)
        stored = None

    if not stored:
        return None

    try:
        # Serialise the bucket so the cached copy round-trips through JSON.
        cacheable = dict(stored)
        bucket = cacheable.get("bucket")
        if hasattr(bucket, "isoformat"):
            cacheable["bucket"] = bucket.isoformat()
        await set_snapshot(index, cacheable, get_settings().oi_history_cache_ttl)
    except Exception:
        logger.exception("snapshot cache write failed for %s", index)

    await _rebase_stored(index, stored)
    return _build(index, stored, SOURCE_STORED, stored.get("bucket"))


async def _rebase_stored(index: str, data: dict) -> None:
    """Re-measure a stored chain's changes against the previous session's stored close.

    Stored rows written before the Dec 2026 fix carry the old WebSocket-% baseline.
    When no close is stored for that expiry the stored values are kept as-is.
    """
    from datetime import date as _d

    from app.db.repository import load_index_prev_close_oi
    from app.engine.oi_prev_close import rebase_strikes

    try:
        day = _d.fromisoformat(str(data.get("trade_date")))
        expiry = str(data.get("expiry") or "")
        pc = await load_index_prev_close_oi(index, expiry, day) if expiry else None
    except Exception:
        logger.exception("stored snapshot prev-close lookup failed for %s", index)
        return
    if not pc:
        return
    data["strikes"] = rebase_strikes([dict(r) for r in data.get("strikes") or []], pc["strikes"])
    data["change_basis"] = "prev_close"
    data["prev_close_date"] = pc["day"].isoformat()


def to_response(snap: Snapshot) -> dict:
    """Snapshot -> the wire payload matching `OISnapshotResponse`."""
    total_oi = snap.totals["total_call_oi"] + snap.totals["total_put_oi"]
    oi_change = (
        snap.totals["total_call_oi_change"] + snap.totals["total_put_oi_change"]
    )
    # Percent change is relative to the PREVIOUS total, not the current one --
    # the current total already contains `oi_change`, so dividing by it
    # understates every move (a +50% day would report +33%). The sibling
    # call_change_pct / put_change_pct fields already use prev; this used not
    # to, so one payload carried two different answers for the same question.
    prev_total = (
        snap.totals["prev_total_call_oi"] + snap.totals["prev_total_put_oi"]
    )
    return {
        "index": snap.index,
        "expiry": snap.expiry,
        "spot": snap.spot,
        "atm_strike": snap.atm_strike,
        "strikes": snap.strikes,
        "source": snap.source,
        "as_of": snap.as_of,
        "change_basis": snap.change_basis,
        "prev_close_date": snap.prev_close_date,
        "total_oi": format_indian_number(total_oi),
        # None (not 0.0) when there is no baseline: "undefined" and "no
        # change" are different facts and the UI must be able to tell them
        # apart.
        "oi_change_pct": (
            round(oi_change / prev_total * 100, 2) if prev_total > 0 else None
        ),
        **snap.totals,
    }
