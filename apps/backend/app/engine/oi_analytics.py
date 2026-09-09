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
    atm_strike: float
    strikes: list[StrikeRow]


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
    ks = [s.strike for s in strikes]
    best_k, best_pain = ks[0], None
    for expiry_price in ks:
        pain = 0.0
        for s in strikes:
            # Calls ITM below expiry price pay (expiry - strike) * call_oi.
            if expiry_price > s.strike:
                pain += (expiry_price - s.strike) * s.call_oi
            # Puts ITM above expiry price pay (strike - expiry) * put_oi.
            if expiry_price < s.strike:
                pain += (s.strike - expiry_price) * s.put_oi
        if best_pain is None or pain < best_pain:
            best_pain, best_k = pain, expiry_price
    return best_k


def nearest_strike(spot: float, strikes: list[StrikeRow]) -> float:
    """ATM strike = closest to spot; on an exact tie, round UP (convention)."""
    if not strikes:
        return 0.0
    # Sort by (distance, -strike) so a tie prefers the higher strike.
    return min((s.strike for s in strikes), key=lambda k: (abs(k - spot), -k))


def build_oi_analytics(
    index: str, expiry: str, spot: float, strikes: list[StrikeRow]
) -> OIAnalytics:
    strikes = sorted(strikes, key=lambda s: s.strike)
    tot_call = sum(s.call_oi for s in strikes)
    tot_put = sum(s.put_oi for s in strikes)
    tot_call_chg = sum(s.call_oi_change for s in strikes)
    tot_put_chg = sum(s.put_oi_change for s in strikes)
    tot_call_vol = sum(s.call_volume for s in strikes)
    tot_put_vol = sum(s.put_volume for s in strikes)

    call_buildup = sum(s.call_oi_change for s in strikes if s.call_oi_change > 0)
    call_unwinding = sum(s.call_oi_change for s in strikes if s.call_oi_change < 0)
    put_buildup = sum(s.put_oi_change for s in strikes if s.put_oi_change > 0)
    put_unwinding = sum(s.put_oi_change for s in strikes if s.put_oi_change < 0)

    prev_call = max(0.0, tot_call - tot_call_chg)
    prev_put = max(0.0, tot_put - tot_put_chg)

    call_buildup_pct = round((call_buildup / prev_call) * 100, 2) if prev_call > 0 else 0.0
    call_unwinding_pct = round((call_unwinding / prev_call) * 100, 2) if prev_call > 0 else 0.0
    call_change_pct = round((tot_call_chg / prev_call) * 100, 2) if prev_call > 0 else 0.0

    put_buildup_pct = round((put_buildup / prev_put) * 100, 2) if prev_put > 0 else 0.0
    put_unwinding_pct = round((put_unwinding / prev_put) * 100, 2) if prev_put > 0 else 0.0
    put_change_pct = round((tot_put_chg / prev_put) * 100, 2) if prev_put > 0 else 0.0

    return OIAnalytics(
        index=index, expiry=expiry, spot=spot,
        total_call_oi=tot_call, total_put_oi=tot_put,
        total_call_oi_change=tot_call_chg, total_put_oi_change=tot_put_chg,
        prev_total_call_oi=prev_call, prev_total_put_oi=prev_put,
        call_buildup=call_buildup, call_unwinding=call_unwinding,
        put_buildup=put_buildup, put_unwinding=put_unwinding,
        call_buildup_pct=call_buildup_pct, call_unwinding_pct=call_unwinding_pct,
        call_change_pct=call_change_pct,
        put_buildup_pct=put_buildup_pct, put_unwinding_pct=put_unwinding_pct,
        put_change_pct=put_change_pct,
        pcr_oi=pcr(tot_put, tot_call),
        pcr_volume=pcr(tot_put_vol, tot_call_vol),
        max_pain=max_pain(strikes),
        atm_strike=nearest_strike(spot, strikes),
        strikes=strikes,
    )

