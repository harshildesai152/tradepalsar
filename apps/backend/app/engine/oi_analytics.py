"""Options-chain OI analytics: PCR, Max Pain, strike-wise Call/Put OI.

Pure functions over a strike-wise chain so they're unit-testable. The chain is a
list of per-strike rows:
    {strike, call_oi, put_oi, call_oi_change, put_oi_change,
     call_ltp, put_ltp, call_volume, put_volume}

Built by the Angel adapter (fetch_option_chain) from getMarketData FULL on the
index option contracts of the nearest expiry.
"""
from __future__ import annotations

from pydantic import BaseModel


class StrikeRow(BaseModel):
    strike: float
    call_oi: float = 0.0
    put_oi: float = 0.0
    call_oi_change: float = 0.0
    put_oi_change: float = 0.0
    call_ltp: float = 0.0
    put_ltp: float = 0.0
    call_volume: float = 0.0
    put_volume: float = 0.0


class OIAnalytics(BaseModel):
    index: str
    expiry: str
    spot: float
    total_call_oi: float
    total_put_oi: float
    total_call_oi_change: float
    total_put_oi_change: float
    prev_total_call_oi: float = 0.0
    prev_total_put_oi: float = 0.0
    call_buildup: float = 0.0
    call_unwinding: float = 0.0
    put_buildup: float = 0.0
    put_unwinding: float = 0.0
    call_buildup_pct: float = 0.0
    call_unwinding_pct: float = 0.0
    call_change_pct: float = 0.0
    put_buildup_pct: float = 0.0
    put_unwinding_pct: float = 0.0
    put_change_pct: float = 0.0
    pcr_oi: float                 # put OI / call OI
    pcr_volume: float
    max_pain: float               # strike where option writers lose least
    # Directional pressure: bulls = put writing + call covering, bears the
    # mirror. Unwinding is negative, so both are sums, not differences.
    total_bulls_oi: float = 0.0
    total_bears_oi: float = 0.0
    atm_strike: float
    strikes: list[StrikeRow]
    # "exchange": *_change is the exchange's own change vs prev close (WS feed).
    # "prev_close": every *_change is vs the previous trading day's closing OI.
    # "unavailable": baseline not loaded yet, changes are 0 and must not be shown.
    change_basis: str = "unavailable"
    prev_close_date: str | None = None  # ISO date the baseline closed on
    as_of: str | None = None  # when the underlying chain data was observed


def pcr(total_put: float, total_call: float) -> float:
    """Put-Call Ratio. >1 = more puts (bullish-ish), <1 = more calls."""
    return round(total_put / total_call, 2) if total_call else 0.0


def max_pain(strikes: list[StrikeRow]) -> float:
    """The strike at which total option-holder payout (writer loss) is minimised.

    For each candidate expiry price = each strike, sum the intrinsic value that
    call + put holders would collect; the strike with the LEAST total payout is
    Max Pain (where the most options expire worthless).
    """
    if not strikes:
        return 0.0
    # O(n log n) with prefix sums instead of the O(n^2) double loop, which ran
    # ~27 chains x 260^2 every 30s on the event loop and starved /api/health on
    # Render's 0.1 CPU. Same candidates, same order, same strict-< tie rule.
    #   pain(E) = sum_{K<E} (E-K)*call_oi + sum_{K>E} (K-E)*put_oi
    from bisect import bisect_left, bisect_right

    rows = sorted((s.strike, s.call_oi, s.put_oi) for s in strikes)
    ks_sorted = [k for k, _, _ in rows]
    c_cnt, c_w, p_cnt, p_w = [0.0], [0.0], [0.0], [0.0]  # prefix sums
    for k, c, p in rows:
        c_cnt.append(c_cnt[-1] + c)
        c_w.append(c_w[-1] + c * k)
        p_cnt.append(p_cnt[-1] + p)
        p_w.append(p_w[-1] + p * k)

    best_k, best_pain = strikes[0].strike, None
    for s in strikes:
        e = s.strike
        lo = bisect_left(ks_sorted, e)   # rows[:lo] have K < E (calls ITM)
        hi = bisect_right(ks_sorted, e)  # rows[hi:] have K > E (puts ITM)
        pain = (e * c_cnt[lo] - c_w[lo]) + (
            (p_w[-1] - p_w[hi]) - e * (p_cnt[-1] - p_cnt[hi])
        )
        if best_pain is None or pain < best_pain:
            best_pain, best_k = pain, e
    return best_k


def nearest_strike(spot: float, strikes: list[StrikeRow]) -> float:
    """ATM strike = closest to spot; on an exact tie, round UP (convention)."""
    if not strikes:
        return 0.0
    # Sort by (distance, -strike) so a tie prefers the higher strike.
    return min((s.strike for s in strikes), key=lambda k: (abs(k - spot), -k))


def derive_chain_totals(strikes: list[StrikeRow]) -> dict:
    """Every aggregate derivable from a strike chain, as a plain dict.

    Split out of `build_oi_analytics` so the LIVE path and the RESTORED-from-
    Postgres path compute these identically. Only 10 of these fields are
    persisted to `index_oi_summary_5m`; the other 13 (buildup / unwinding /
    prev totals / the pct family) used to be dropped on write, so a snapshot
    rebuilt after a restart silently reported zeros for all of them.

    They are pure functions of the strike rows -- which ARE persisted -- so the
    read path recomputes them here rather than denormalising 13 more columns
    that could drift out of sync with the rows they came from.

    Buildup vs unwinding: a strike whose OI rose contributes to buildup, one
    whose OI fell contributes to unwinding. Unwinding therefore stays NEGATIVE
    (it is a sum of negative deltas), which is what the UI expects.
    """
    total_call_oi = sum(s.call_oi for s in strikes)
    total_put_oi = sum(s.put_oi for s in strikes)
    total_call_oi_change = sum(s.call_oi_change for s in strikes)
    total_put_oi_change = sum(s.put_oi_change for s in strikes)
    total_call_volume = sum(s.call_volume for s in strikes)
    total_put_volume = sum(s.put_volume for s in strikes)

    call_buildup = sum(s.call_oi_change for s in strikes if s.call_oi_change > 0)
    call_unwinding = sum(s.call_oi_change for s in strikes if s.call_oi_change < 0)
    put_buildup = sum(s.put_oi_change for s in strikes if s.put_oi_change > 0)
    put_unwinding = sum(s.put_oi_change for s in strikes if s.put_oi_change < 0)

    # "Previous" OI is reconstructed from the broker's own change field rather
    # than a prior bucket, so it is correct even for the day's first snapshot.
    # No strike carries a change -> the prev-close baseline was never loaded:
    # report prev as 0 (unknown), not a copy of today's total.
    known = any(s.call_oi_change or s.put_oi_change for s in strikes)
    prev_total_call_oi = max(0.0, total_call_oi - total_call_oi_change) if known else 0.0
    prev_total_put_oi = max(0.0, total_put_oi - total_put_oi_change) if known else 0.0

    def _pct(part: float, base: float) -> float:
        return round((part / base) * 100, 2) if base > 0 else 0.0

    return {
        "total_call_oi": total_call_oi,
        "total_put_oi": total_put_oi,
        "total_call_oi_change": total_call_oi_change,
        "total_put_oi_change": total_put_oi_change,
        "prev_total_call_oi": prev_total_call_oi,
        "prev_total_put_oi": prev_total_put_oi,
        "call_buildup": call_buildup,
        "call_unwinding": call_unwinding,
        "put_buildup": put_buildup,
        "put_unwinding": put_unwinding,
        "call_buildup_pct": _pct(call_buildup, prev_total_call_oi),
        "call_unwinding_pct": _pct(call_unwinding, prev_total_call_oi),
        "call_change_pct": _pct(total_call_oi_change, prev_total_call_oi),
        "put_buildup_pct": _pct(put_buildup, prev_total_put_oi),
        "put_unwinding_pct": _pct(put_unwinding, prev_total_put_oi),
        "put_change_pct": _pct(total_put_oi_change, prev_total_put_oi),
        "pcr_oi": pcr(total_put_oi, total_call_oi),
        "pcr_volume": pcr(total_put_volume, total_call_volume),
        "max_pain": max_pain(strikes),
        # Directional pressure, per the strategy's own definition:
        #   bulls = puts being written + calls being covered
        #   bears = calls being written + puts being covered
        # Unwinding is negative, so these are sums, not differences.
        "total_bulls_oi": put_buildup + call_unwinding,
        "total_bears_oi": call_buildup + put_unwinding,
    }


def build_oi_analytics(
    index: str, expiry: str, spot: float, strikes: list[StrikeRow]
) -> OIAnalytics:
    """Full analytics for one index/expiry snapshot from its strike chain."""
    strikes = sorted(strikes, key=lambda s: s.strike)
    return OIAnalytics(
        index=index, expiry=expiry, spot=spot,
        atm_strike=nearest_strike(spot, strikes),
        strikes=strikes,
        **derive_chain_totals(strikes),
    )


