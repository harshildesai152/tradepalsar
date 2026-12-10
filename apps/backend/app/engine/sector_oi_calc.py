"""Sector aggregation of per-stock, per-strike option OI (pure; no web / DB deps).

Units: SHARES, exactly the numbers the Stock OI page shows for each stock.
    sector Put OI       = sum over the sector's stocks of their Put OI
    sector Put OI chg % = (sum of current - sum of previous close) / sum of previous close
(same for Call). Before Dec 2026 each stock was multiplied by its spot price
(Rs notional), which produced figures like "Rs 11,613 Cr" that match nothing a
trader can check. The spot price is now used ONLY for the sector price change.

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


def needed_strike_rows(rows: list[dict], t_from: _time, t_to: _time) -> list[int]:
    """Ids of the only rows whose per-strike JSON build_metrics reads, per stock:
    the first row of the day (fallback base), the last row before `t_from`
    (range start) and the last row inside the range (range end). Every other
    row is used for its totals only, so the API loads strikes for just these.
    """
    by_sym: dict[str, list[dict]] = {}
    for r in rows:
        by_sym.setdefault(r["symbol"], []).append(r)
    ids: set[int] = set()
    for srows in by_sym.values():
        srows = sorted(srows, key=lambda x: x["bucket"])
        window = [r for r in srows if t_from <= _ist_t(r["bucket"]) <= t_to]
        if not window:
            continue
        ids.add(srows[0]["id"])
        ids.add(window[-1]["id"])
        if t_from > SESSION_OPEN:
            before = [r for r in srows if _ist_t(r["bucket"]) < t_from]
            if before:
                ids.add(before[-1]["id"])
    return sorted(ids)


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
        w = 1.0  # OI is summed in shares; price only weights the sector price change below
        px = end_row.get("spot") or end_row.get("fut") or 0.0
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
        if px <= 0:
            excluded.append(sym)  # OI still counted; no price for the sector price change
        if spot > 0 and spot_prev > 0:
            # each stock's price move weighted by its option-OI notional (shares x price)
            oi_w = spot * (side_total(prev, "call") + side_total(prev, "put"))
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


def intraday_points(m: dict, sector: str, d: _date, t_from: _time, t_to: _time, step: int = 5) -> list[dict]:
    """Net OI change (shares) on a `step`-minute grid, each stock forward-filled.

    Rows are stamped with the minute their quotes arrived (a sweep spreads its
    stocks over several minutes, focused stocks update every minute), so stocks
    never share one bucket. A grid point is null only before ANY stock of the
    sector has a row in the range; afterwards each stock contributes its latest
    value at or before the point (its range-start value until its first row).
    The final point is always the newest row, so it equals the detail figures.
    """
    syms = m["series"].get(sector) or {}
    step = max(1, int(step))
    pts_ist = {
        sym: [(b.astimezone(IST), cv, pv) for b, cv, pv in meta["pts"]] for sym, meta in syms.items()
    }
    first = min((p[0][0] for p in pts_ist.values() if p), default=None)
    out = []
    cur = datetime.combine(d, t_from).replace(tzinfo=IST)
    end = min(datetime.combine(d, t_to).replace(tzinfo=IST), m["as_of"].astimezone(IST) if m["as_of"] else cur)
    # align to the 09:15-anchored grid
    offset = ((cur.hour * 60 + cur.minute) - (9 * 60 + 15)) % step
    if offset:
        cur += timedelta(minutes=step - offset)
    grid = []
    while cur <= end:
        grid.append(cur)
        cur += timedelta(minutes=step)
    if end not in grid and (not grid or end > grid[-1]):
        grid.append(end)  # always finish on the newest data
    for g in grid:
        if first is None or g < first:
            out.append({"t": g.strftime("%H:%M"), "put": None, "call": None})
            continue
        net_c = net_p = 0.0
        for sym, meta in syms.items():
            c0, p0 = meta["start"]
            c, p = c0, p0
            for b, cv, pv in pts_ist[sym]:
                if b <= g:
                    c, p = cv, pv
                else:
                    break
            net_c += meta["w"] * (c - c0)
            net_p += meta["w"] * (p - p0)
        out.append({"t": g.strftime("%H:%M"), "put": round(net_p, 2), "call": round(net_c, 2)})
    return out
