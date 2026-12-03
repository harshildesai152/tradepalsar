"""Stock-level option-OI math (per strike), shared by the Stock OI and Sectorial OI APIs.

Definitions (all OI in SHARES)
------------------------------
For one side (CE or PE) and a range [from, to]:

    start   = per-strike OI at the range start
              - from == 09:15: the PREVIOUS DAY's closing OI per strike (baseline)
              - later `from`:  the last snapshot strictly before `from`
    end     = per-strike OI of the last snapshot inside [from, to]
    change_k = end_k - start_k                     for every strike k in either set
    build-up  = sum(change_k for change_k > 0)
    unwinding = sum(change_k for change_k < 0)     (negative)
    net       = build-up + unwinding = end_total - start_total
    change %  = net / previous-day total x 100

Changes are taken strike by strike against ONE reference, never summed bucket by
bucket: summing 3-min deltas adds up intraday noise (an OI that goes 100 -> 120
-> 100 would show +20 build-up and -20 unwinding with no real change), which is
what made build-up / unwinding ~30 % of total OI before.

Baseline validity: the previous close only counts for the SAME expiry. The day
after an expiry the stored close belongs to the expired series, so the first
snapshot of the day is used instead and the response says so
(baseline_source = "first_snapshot").
"""
from __future__ import annotations

from datetime import time, timedelta, timezone

from app.services.stock_oi_ingest import parse_strikes

IST = timezone(timedelta(hours=5, minutes=30))  # stdlib only: keeps this module dependency-free

SESSION_OPEN = time(9, 15)
SESSION_CLOSE = time(15, 30)
_IDX = {"call": 0, "put": 1}


def side_total(strikes: dict, side: str) -> float:
    i = _IDX[side]
    return float(sum(float(v[i] or 0) for v in strikes.values()))


def side_value(strikes: dict, side: str) -> float:
    """₹ premium value of one side: sum(oi * ltp)."""
    i = _IDX[side]
    return float(sum(float(v[i] or 0) * float(v[i + 2] or 0) for v in strikes.values() if len(v) >= 4))


def strike_changes(end: dict, start: dict, side: str) -> tuple[float, float]:
    """(build-up, unwinding) of one side from `start` to `end`, strike by strike."""
    i = _IDX[side]
    build = unwind = 0.0
    for k in set(end) | set(start):
        e = float((end.get(k) or [0, 0])[i] or 0)
        s = float((start.get(k) or [0, 0])[i] or 0)
        d = e - s
        if d > 0:
            build += d
        elif d < 0:
            unwind += d
    return build, unwind


def resolve_baseline(baseline: dict | None, rows: list[dict]) -> tuple[dict, str]:
    """(per-strike previous-close OI, source) for a day's rows.

    source: "prev_close" | "first_snapshot" | "none"
    """
    if not rows:
        return {}, "none"
    if baseline and baseline.get("strikes"):
        b_exp, r_exp = baseline.get("expiry"), rows[-1].get("expiry")
        if b_exp is None or r_exp is None or b_exp == r_exp:
            strikes = parse_strikes(baseline["strikes"])
            if strikes:
                return strikes, "prev_close"
    return parse_strikes(rows[0].get("strikes")), "first_snapshot"


def _t(row: dict) -> time:
    return row["bucket"].astimezone(IST).time()


def range_summary(rows: list[dict], baseline: dict | None, t_from: time, t_to: time) -> dict | None:
    """Per-side totals, build-up, unwinding and net for [t_from, t_to].

    Returns None when no snapshot falls inside the range.
    """
    if not rows:
        return None
    t_to = min(t_to, SESSION_CLOSE)
    window = [r for r in rows if t_from <= _t(r) <= t_to]
    if not window:
        return None
    end_row = window[-1]
    end = parse_strikes(end_row.get("strikes"))
    prev, source = resolve_baseline(baseline, rows)

    if t_from <= SESSION_OPEN:
        start, start_label = prev, ("prev_close" if source == "prev_close" else "first_snapshot")
    else:
        before = [r for r in rows if _t(r) < t_from]
        if before:
            start, start_label = parse_strikes(before[-1].get("strikes")), before[-1]["bucket"]
        else:
            start, start_label = prev, ("prev_close" if source == "prev_close" else "first_snapshot")

    out = {
        "as_of": end_row["bucket"],
        "baseline_source": source,
        "range_start": start_label,
        "expiry": end_row.get("expiry"),
    }
    for side in ("call", "put"):
        build, unwind = strike_changes(end, start, side)
        prev_total = side_total(prev, side)
        net = build + unwind
        out[side] = {
            "totalOI": side_total(end, side),
            "buildUp": build,
            "unwinding": unwind,
            "net": net,
            "prevTotalOI": prev_total,
            "changePct": (net / prev_total * 100) if prev_total > 0 else None,
            "valueINR": side_value(end, side),
        }
    c, p = out["call"]["totalOI"], out["put"]["totalOI"]
    out["pcr"] = (p / c) if c > 0 else None
    return out
