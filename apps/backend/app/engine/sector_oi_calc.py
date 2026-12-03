"""Sector aggregation of per-stock, per-strike option OI (pure; no web / DB deps).

See app/api/routes/sectorial_oi.py for the published definitions.
"""
from __future__ import annotations

from datetime import date as _date, datetime, time as _time, timedelta
from typing import Optional

from app.engine.stock_oi_calc import (
    IST,
    SESSION_OPEN,
    resolve_baseline,
    side_total,
    strike_changes,
)
from app.services.stock_oi_ingest import parse_strikes

SECTORS = [
    "IT", "INFRA", "POWER", "AUTO", "REALTY",
    "METAL", "FMCG", "TELECOM", "CHEMICAL", "ENERGY",
    "BANK", "CEMENT", "PHARMA", "CONSUMER", "TEXTILE",
]
BIAS_OI_PP = 1.0      # put% - call% gap (percentage points) needed for a bias
BIAS_PRICE_PCT = 0.15  # sector price move (%) that must agree with it


def classify_bias(put_pct: Optional[float], call_pct: Optional[float], price_pct: Optional[float]) -> str:
    if put_pct is None or call_pct is None or price_pct is None:
        return "NEUTRAL"
    gap = put_pct - call_pct
    if gap >= BIAS_OI_PP and price_pct >= BIAS_PRICE_PCT:
        return "LONG"
    if gap <= -BIAS_OI_PP and price_pct <= -BIAS_PRICE_PCT:
        return "SHORT"
    return "NEUTRAL"


def _empty() -> dict:
    return {
        "putPrev": 0.0, "putCur": 0.0, "callPrev": 0.0, "callCur": 0.0,
        "putBuildup": 0.0, "putUnwinding": 0.0, "callBuildup": 0.0, "callUnwinding": 0.0,
        "_pxw": 0.0, "_pxsum": 0.0, "stocks": 0, "baselineFallback": [],
    }


def _ist_t(dt: datetime) -> _time:
    return dt.astimezone(IST).time()


def build_metrics(
    rows: list[dict], bases: dict[str, dict], t_from: _time, t_to: _time,
    sector_map: dict[str, str],
) -> Optional[dict]:
    """Aggregate per-stock, per-strike OI into the 15 sectors for [t_from, t_to]."""
    if not rows:
        return None
    sectors = {s: _empty() for s in SECTORS}
    series: dict[str, dict] = {}  # sector -> {symbol: {"w", "start": (c, p), "pts": [(bucket, c, p)]}}
    as_of = None
    excluded: list[str] = []

    by_symbol: dict[str, list] = {}
    for r in rows:
        by_symbol.setdefault(r["symbol"], []).append(r)

    for sym, srows in by_symbol.items():
        sector = sector_map.get(sym)
        if sector not in sectors:
            continue
        srows.sort(key=lambda x: x["bucket"])
        window = [r for r in srows if t_from <= _ist_t(r["bucket"]) <= t_to]
        if not window:
            continue
        end_row = window[-1]
        w = end_row.get("spot") or end_row.get("fut") or 0.0
        if w <= 0:
            excluded.append(sym)  # no price -> cannot be put on a common scale
            continue
        prev, source = resolve_baseline(bases.get(sym), srows)
        if t_from <= SESSION_OPEN:
            start = prev
        else:
            before = [r for r in srows if _ist_t(r["bucket"]) < t_from]
            start = parse_strikes(before[-1]["strikes"]) if before else prev
        end = parse_strikes(end_row["strikes"])

        S = sectors[sector]
        S["stocks"] += 1
        if source != "prev_close":
            S["baselineFallback"].append(sym)
        for side, key in (("call", "call"), ("put", "put")):
            b, u = strike_changes(end, start, side)
            p_tot = side_total(prev, side)
            S[f"{key}Prev"] += w * p_tot
            S[f"{key}Buildup"] += w * b
            S[f"{key}Unwinding"] += w * u
            S[f"{key}Cur"] += w * (p_tot + b + u)

        spot, spot_prev = end_row.get("spot") or 0.0, end_row.get("spot_prev") or 0.0
        if spot > 0 and spot_prev > 0:
            oi_w = w * (side_total(prev, "call") + side_total(prev, "put"))
            S["_pxw"] += oi_w
            S["_pxsum"] += oi_w * (spot / spot_prev - 1) * 100

        series.setdefault(sector, {})[sym] = {
            "w": w,
            "start": (side_total(start, "call"), side_total(start, "put")),
            "pts": [(r["bucket"], r["call_oi"], r["put_oi"]) for r in window],
        }
        as_of = end_row["bucket"] if as_of is None or end_row["bucket"] > as_of else as_of

    for s in SECTORS:
        S = sectors[s]
        S["putPct"] = (S["putCur"] - S["putPrev"]) / S["putPrev"] * 100 if S["putPrev"] > 0 else None
        S["callPct"] = (S["callCur"] - S["callPrev"]) / S["callPrev"] * 100 if S["callPrev"] > 0 else None
        S["priceChgPct"] = S["_pxsum"] / S["_pxw"] if S["_pxw"] > 0 else None
        S["bias"] = classify_bias(S["putPct"], S["callPct"], S["priceChgPct"])
    return {"sectors": sectors, "series": series, "as_of": as_of, "excluded": excluded}


def intraday_points(m: dict, sector: str, d: _date, t_from: _time, t_to: _time, step: int = 3) -> list[dict]:
    """Net change (notional) per snapshot bucket; a bucket no stock reported is null (gap)."""
    syms = m["series"].get(sector) or {}
    have: set[datetime] = set()
    for meta in syms.values():
        have.update(b for b, _, _ in meta["pts"])
    out = []
    cur = datetime.combine(d, t_from).replace(tzinfo=IST)
    end = min(datetime.combine(d, t_to).replace(tzinfo=IST), m["as_of"] or cur)
    # align to the 09:15-anchored bucket grid
    offset = ((cur.hour * 60 + cur.minute) - (9 * 60 + 15)) % step
    if offset:
        cur += timedelta(minutes=step - offset)
    have_ist = {b.astimezone(IST) for b in have}
    while cur <= end:
        if cur not in have_ist:
            out.append({"t": cur.strftime("%H:%M"), "put": None, "call": None})
        else:
            net_c = net_p = 0.0
            for meta in syms.values():
                c0, p0 = meta["start"]
                c, p = c0, p0
                for b, cv, pv in meta["pts"]:  # forward-fill this stock up to the bucket
                    if b.astimezone(IST) <= cur:
                        c, p = cv, pv
                    else:
                        break
                net_c += meta["w"] * (c - c0)
                net_p += meta["w"] * (p - p0)
            out.append({"t": cur.strftime("%H:%M"), "put": round(net_p, 2), "call": round(net_c, 2)})
        cur += timedelta(minutes=step)
    return out


