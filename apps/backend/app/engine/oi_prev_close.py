"""Index option OI change vs the PREVIOUS trading day's close (pure, no I/O).

Why this exists (Dec 2026)
--------------------------
The page showed "Prev Total" almost equal to "Current Total" (NIFTY put 21.83 Cr
vs 21.70 Cr) while Sensibull showed yesterday's real total (12.45 Cr), and
per-strike "Call Chg / Put Chg" were tiny (+73,385) where Sensibull showed lakhs.

Cause: the per-strike baseline was taken FIRST from the WebSocket field
`open_interest_change_percentage` (prev = oi * 100 / (100 + pct)). Angel's
SmartAPI does not support OI change in its feeds (their forum: "change in OI
(absolute or percentage) is not yet supported by the API"), so that field is
not a real day change: it produced prev ~= current, i.e. changes ~= 0. The
getOIData daily close was only a fallback, and it loaded hours late because it
costs ~270 throttled REST calls per expiry.

Fix: the baseline is the previous session's CLOSING chain that this app already
stored (last 3-min bucket of the previous trade_date, same index + expiry) --
the same "yesterday's total" Sensibull shows. getOIData stays as the fallback.
The WebSocket percentage is no longer used for anything.

Baseline rule per strike (`base` = {strike: {"call_oi", "put_oi"}}):
  * strike in base            -> change = oi - base
  * strike outside base range -> listed today: prev 0, change = oi
  * strike inside base range but missing from it -> prev unknown: change 0
"""
from __future__ import annotations


def _strike_change(base: dict, lo: float | None, hi: float | None, strike: float, side: str, oi: float) -> float:
    b = base.get(strike)
    if b is not None:
        return oi - float(b.get(f"{side}_oi", 0.0) or 0.0)
    if lo is not None and lo <= strike <= hi:
        return 0.0  # existed yesterday but not in the stored close: unknown, not "all new"
    return oi  # newly listed strike: yesterday's OI was 0


def rebase_strikes(rows: list[dict], base: dict[float, dict]) -> list[dict]:
    """Set call/put_oi_change on each strike row from the previous close. Mutates and returns rows."""
    if not base:
        return rows
    lo, hi = min(base), max(base)
    for r in rows:
        k = float(r.get("strike", 0) or 0)
        for side in ("call", "put"):
            oi = float(r.get(f"{side}_oi", 0) or 0)
            r[f"{side}_oi_change"] = _strike_change(base, lo, hi, k, side, oi)
    return rows


def base_totals(base: dict[float, dict]) -> tuple[float, float]:
    return (
        float(sum(float(v.get("call_oi", 0) or 0) for v in base.values())),
        float(sum(float(v.get("put_oi", 0) or 0) for v in base.values())),
    )


def rebase_history(summary: list[dict], strikes: list[dict], bases: dict[str, dict[float, dict]]) -> None:
    """Recompute every stored change in a history payload vs the previous close. In place.

    `bases` = expiry -> per-strike previous close. Expiries without a baseline
    are left exactly as stored. Idempotent (change is always oi - base).
    Summary change = sum of that bucket's strike changes, so the page's
    "Prev Total" (= total - change) is yesterday's closing total.
    """
    if not bases:
        return
    sums: dict[tuple[str, str], list[float]] = {}
    bounds = {e: (min(b), max(b)) for e, b in bases.items() if b}
    for r in strikes:
        base = bases.get(r.get("expiry"))
        if not base:
            continue
        lo, hi = bounds[r["expiry"]]
        k = float(r.get("strike", 0) or 0)
        for side in ("call", "put"):
            r[f"{side}_oi_change"] = _strike_change(base, lo, hi, k, side, float(r.get(f"{side}_oi", 0) or 0))
        acc = sums.setdefault((r.get("bucket"), r.get("expiry")), [0.0, 0.0])
        acc[0] += r["call_oi_change"]
        acc[1] += r["put_oi_change"]
    for s in summary:
        base = bases.get(s.get("expiry"))
        if not base:
            continue
        acc = sums.get((s.get("bucket"), s.get("expiry")))
        if acc is None:  # strikes not requested: total - yesterday's total
            bc, bp = base_totals(base)
            acc = [float(s.get("total_call_oi", 0) or 0) - bc, float(s.get("total_put_oi", 0) or 0) - bp]
        s["total_call_oi_change"], s["total_put_oi_change"] = acc[0], acc[1]


# --- Official exchange close: sanity gate (used before it replaces our stored close)
_OFFICIAL_MIN_NONZERO = 0.5   # share of strikes that must carry OI (BFO answers AB1012 -> all zeros)
_OFFICIAL_MAX_DRIFT = 0.25    # reject if total differs from our stored close by more than this


def official_prev_close_usable(strikes: dict, stored: dict | None = None) -> bool:
    """Sanity gate for an official baseline before it replaces the stored close.

    Pure. `strikes` = {strike: {"call_oi", "put_oi"}}; `stored` = our own close
    in the same shape (optional). Rejects mostly-empty answers and OI that
    disagrees wildly with what we stored ourselves.

    Only strikes our close actually holds are compared. Whole-chain totals were
    compared before, so when a restart near the close had left us with a partial
    chain (22 Dec 2026: BANK NIFTY 151 of 229 strikes) the CORRECT official close
    looked "too far off" and was thrown away for the partial one.
    """
    if not strikes:
        return False
    nonzero = sum(1 for v in strikes.values() if (v.get("call_oi") or 0) + (v.get("put_oi") or 0) > 0)
    if nonzero < _OFFICIAL_MIN_NONZERO * len(strikes):
        return False
    if stored:
        for side in ("call_oi", "put_oi"):
            have = {k: float(v.get(side) or 0) for k, v in stored.items() if float(v.get(side) or 0) > 0}
            a = sum(float((strikes.get(k) or {}).get(side) or 0) for k in have)
            b = sum(have.values())
            if b > 0 and abs(a - b) / b > _OFFICIAL_MAX_DRIFT:
                return False
    return True


def closing_bucket(tail: list[tuple]) -> object | None:
    """Which of a session's last stored buckets is its close.

    `tail` = [(bucket, strike count)], newest first. The newest one that holds
    (nearly) the whole chain: a restart minutes before the close can leave a
    partial chain in the very last bucket, and a partial chain is not a close.
    """
    if not tail:
        return None
    full = max(n for _, n in tail)
    return next(b for b, n in tail if n >= 0.9 * full)
