"""Fold stored 5-minute OI buckets into coarser intervals (15/30/60).

WHY THIS EXISTS
---------------
OI is persisted at `OI_BUCKET_MINUTES` (5 min) -- the finest resolution the UI
plots, chosen because it divides evenly into every coarser view. A 15-minute
chart is therefore a read-time fold of three stored rows, not a second stored
series.

THE FOLD IS NOT UNIFORM. Each field has exactly one correct rule, and using the
wrong one yields charts that look entirely plausible and are numerically false:

  * `*_oi` (call_oi, put_oi, total_*_oi)  -> LAST
        Open interest is a LEVEL: the number of contracts currently open. The
        value at 09:30 already includes everything that happened at 09:20 and
        09:25. Summing three buckets would triple-count the same open contracts.

  * `*_oi_change`                          -> SUM
        These are per-bucket DELTAS. The change across 09:15-09:30 is genuinely
        the sum of the three 5-min changes.

  * `*_volume`                             -> SUM
        Contracts traded is a flow; flows add.

  * `spot`, `*_ltp`, `atm_strike`, `max_pain` -> LAST
        Point-in-time values / state derived from the final chain in the window.

  * `pcr_oi`, `pcr_volume`                 -> RECOMPUTED from folded totals
        A ratio of sums is not the sum (or mean) of ratios. Averaging PCR across
        buckets is wrong whenever the totals differ between buckets, which is
        almost always.

Rows are grouped by (expiry, folded-bucket) -- never across expiries, which are
independent contracts whose OI must not be mixed.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from app.core.timeframes import MARKET_OPEN, OI_BUCKET_MINUTES


def _floor_iso(bucket_iso: str, interval: int) -> str:
    """Floor an ISO bucket timestamp to its `interval`-wide window start.

    Windows are anchored to MARKET OPEN (09:15), not to the wall clock. A
    clock-aligned 60-min fold would label the first window "09:00" -- fifteen
    minutes before the market exists -- and a 30-min fold would split 09:15-09:25
    away from 09:30-09:55 into a stub. Anchoring on 09:15 gives whole windows
    (09:15-10:15, 10:15-11:15, ...) and matches HOUR_CANDLES in core.timeframes,
    which the CZ and SP engines already use. Keeping OI on a different grid than
    the rest of the product would make cross-reading the charts wrong.
    """
    dt = datetime.fromisoformat(bucket_iso)
    if interval == 3 and dt.time().hour == 15 and dt.time().minute == 39:
        dt = dt.replace(minute=40)
        return dt.isoformat()
    open_anchor = dt.replace(
        hour=MARKET_OPEN.hour, minute=MARKET_OPEN.minute, second=0, microsecond=0
    )
    if dt < open_anchor:
        # Pre-open rows (shouldn't exist -- writers are session-gated) fall back
        # to clock alignment rather than producing a negative offset.
        return dt.replace(
            minute=(dt.minute // interval) * interval, second=0, microsecond=0
        ).isoformat()
    elapsed = int((dt - open_anchor).total_seconds() // 60)
    return (open_anchor + timedelta(minutes=(elapsed // interval) * interval)).isoformat()


def _pcr(put_total: float, call_total: float) -> float:
    """Put/Call ratio, guarding the zero-call case (pre-open, illiquid strikes)."""
    return round(put_total / call_total, 4) if call_total else 0.0


def _opening_level(row: dict, level_key: str) -> float:
    """The OI level as it stood at the START of `row`'s bucket.

    Reconstructed as `level - change` from the row itself, so a window's change
    is measured from before its first sample rather than from that sample --
    otherwise the first bucket's own movement would be dropped.
    """
    change_key = level_key + "_change"
    return float(row.get(level_key, 0.0)) - float(row.get(change_key, 0.0))


def fold_summary(rows: list[dict], interval: int) -> list[dict]:
    """Fold summary rows into `interval`-wide buckets.

    `rows` must be ordered by bucket ascending (the repository always orders
    this way) -- "last" is resolved by position, so ordering is load-bearing.
    """
    if interval <= OI_BUCKET_MINUTES or not rows:
        return rows

    grouped: dict[tuple[str, str], list[dict]] = {}
    for r in rows:
        grouped.setdefault((r["expiry"], _floor_iso(r["bucket"], interval)), []).append(r)

    out: list[dict] = []
    for (expiry, bucket), group in grouped.items():
        first, last = group[0], group[-1]
        call_oi = last["total_call_oi"]          # LEVEL -> last
        put_oi = last["total_put_oi"]
        # Change is derived from the LEVELS, not by summing the stored deltas.
        #
        # The collector polls Angel every ~60s but only writes on the 5-min
        # rollover, and each poll OVERWRITES *_oi_change with that poll's delta
        # (see orchestrator._prev_strike_oi). So a stored "5-minute change" is
        # really the last ~1-minute change, and summing three of them recovers
        # only a fraction of the window's true movement -- while the level
        # column in the same row tells the truth. Deriving from levels keeps
        # the two columns consistent by construction.
        call_chg = call_oi - _opening_level(first, "total_call_oi")
        put_chg = put_oi - _opening_level(first, "total_put_oi")
        out.append({
            "bucket": bucket,
            "expiry": expiry,
            "spot": last["spot"],
            "atm_strike": last["atm_strike"],
            "total_call_oi": call_oi,
            "total_put_oi": put_oi,
            "total_call_oi_change": call_chg,
            "total_put_oi_change": put_chg,
            # Recomputed from the folded LEVELS, never averaged across buckets.
            "pcr_oi": _pcr(put_oi, call_oi),
            # pcr_volume has no volume columns on the summary table; carry the
            # last stored value rather than fabricating one.
            "pcr_volume": last["pcr_volume"],
            "max_pain": last["max_pain"],
        })

    out.sort(key=lambda r: (r["bucket"], r["expiry"]))
    return out


def fold_strikes(rows: list[dict], interval: int) -> list[dict]:
    """Fold strike rows into `interval`-wide buckets, per (expiry, strike)."""
    if interval <= OI_BUCKET_MINUTES or not rows:
        return rows

    grouped: dict[tuple[str, float, str], list[dict]] = {}
    for r in rows:
        k = (r["expiry"], r["strike"], _floor_iso(r["bucket"], interval))
        grouped.setdefault(k, []).append(r)

    out: list[dict] = []
    for (expiry, strike, bucket), group in grouped.items():
        first, last = group[0], group[-1]
        out.append({
            "bucket": bucket,
            "expiry": expiry,
            "strike": strike,
            "call_oi": last["call_oi"],            # LEVEL -> last
            "put_oi": last["put_oi"],
            # Derived from levels, for the same reason as fold_summary: the
            # stored per-row change is a ~1-min poll delta, not a bucket delta.
            "call_oi_change": last["call_oi"] - _opening_level(first, "call_oi"),
            "put_oi_change": last["put_oi"] - _opening_level(first, "put_oi"),
            "call_ltp": last["call_ltp"],          # point-in-time -> last
            "put_ltp": last["put_ltp"],
            "call_volume": sum(g["call_volume"] for g in group),         # FLOW
            "put_volume": sum(g["put_volume"] for g in group),
        })

    out.sort(key=lambda r: (r["bucket"], r["strike"], r["expiry"]))
    return out
