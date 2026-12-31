"""Sector aggregation of per-stock, per-strike option OI (pure; no web / DB deps).

Units: SHARES, exactly the numbers the Stock OI page shows for each stock.
    sector Put OI       = sum over the sector's stocks of their Put OI
    sector Put OI chg % = (sum of current - sum of previous close) / sum of previous close
(same for Call). For a custom [t_from, t_to] the numerator is the change inside
that window only, while the base stays the previous close; every stock of the
sector is counted, forward-filled from its latest snapshot at or before t_to.
Before Dec 2026 each stock was multiplied by its spot price
(Rs notional), which produced figures like "Rs 11,613 Cr" that match nothing a
trader can check. The spot price is now used ONLY for the sector price change.

See app/api/routes/sectorial_oi.py for the published definitions.
"""
from __future__ import annotations

from datetime import date as _date, datetime, time as _time, timedelta
from typing import Optional

from app.core.sector_map import sector_names
from app.engine.stock_oi_calc import (
    FIRST_READING_BY,
    IST,
    SESSION_OPEN,
    last_price,
    previous_close,
    resolve_baseline,
    side_total,
    strike_changes,
)
from app.services.stock_oi_ingest import parse_strikes

SECTORS = sector_names()  # the site's one sector list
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


def strike_rows_needed(
    rows: list[dict], t_from: _time, t_to: _time, sector_map: dict[str, str],
) -> list[dict]:
    """The rows whose per-strike blob build_metrics() will actually read.

    Per stock: the day's first row (resolve_baseline's fallback), the last row at
    or before `t_to`, and the last one before `t_from`. Everything else the build
    reads is a scalar column, so the other ~95 % of the day's blobs need not be
    loaded. Keep this in step with build_metrics() below.
    """
    by_symbol: dict[str, list] = {}
    for r in rows:
        if sector_map.get(r["symbol"]) in SECTORS:
            by_symbol.setdefault(r["symbol"], []).append(r)
    out: list[dict] = []
    for srows in by_symbol.values():
        srows.sort(key=lambda x: x["bucket"])
        upto = [r for r in srows if _ist_t(r["bucket"]) <= t_to]
        if not upto:
            continue
        need = [srows[0], upto[-1]]
        if t_from > SESSION_OPEN:
            before = [r for r in srows if _ist_t(r["bucket"]) < t_from]
            if before:
                need.append(before[-1])
        out.extend({id(r): r for r in need}.values())
    return out


def build_metrics(
    rows: list[dict], bases: dict[str, dict], t_from: _time, t_to: _time,
    sector_map: dict[str, str],
) -> Optional[dict]:
    """Aggregate per-stock, per-strike OI into the sectors for [t_from, t_to]."""
    if not rows:
        return None
    sectors = {s: _empty() for s in SECTORS}
    series: dict[str, dict] = {}  # sector -> {symbol: {"w", "start": (c, p), "pts": [(bucket, c, p)]}}
    as_of = None
    latest = None  # newest snapshot of the whole day: how far the page's timeline can go
    excluded: list[str] = []

    by_symbol: dict[str, list] = {}
    for r in rows:
        by_symbol.setdefault(r["symbol"], []).append(r)

    for sym, srows in by_symbol.items():
        sector = sector_map.get(sym)
        if sector not in sectors:
            continue
        srows.sort(key=lambda x: x["bucket"])
        latest = srows[-1]["bucket"] if latest is None or srows[-1]["bucket"] > latest else latest
        # Forward-fill, exactly like the intraday chart: a stock is represented by
        # its LATEST row at or before t_to, not only by rows that happen to fall
        # inside the window. The all-stocks sweep stamps every stock at the minute
        # its own quotes arrived, so a short range (Last 5 / 10 / 15 mins) contains
        # a row for only a few of them. Dropping the rest used to pull their
        # previous-close OI out of the sector total too, so the % base shrank and
        # the sector silently lost members; a range that straddled no sweep at all
        # returned nothing. A stock with no new row simply did not move: it counts,
        # with a change of zero, on its full previous-close base.
        upto = [r for r in srows if _ist_t(r["bucket"]) <= t_to]
        if not upto:
            continue  # nothing stored for this stock at or before the range end
        window = [r for r in upto if t_from <= _ist_t(r["bucket"])]
        end_row = upto[-1]
        w = 1.0  # OI is summed in shares; price only weights the sector price change below
        spot = last_price(upto, "spot")
        px = spot or last_price(upto, "fut")
        prev, source = resolve_baseline(bases.get(sym), srows)
        start_row = None
        if t_from <= SESSION_OPEN:
            start = prev
        else:
            before = [r for r in srows if _ist_t(r["bucket"]) < t_from]
            if before:
                start_row = before[-1]
                start = parse_strikes(start_row["strikes"])
            else:
                start = prev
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

        # The price move must cover the SAME window as the OI change, or the bias
        # compares a 15-minute OI move against a whole day of price. Mid-session
        # ranges price off the last snapshot before the range; a range that starts
        # at (or before) the open prices off the previous close, as it always did.
        spot_base = last_price(before, "spot") if start_row is not None else (previous_close(srows, "spot_prev") or 0.0)
        if px <= 0:
            excluded.append(sym)  # OI still counted; no price for the sector price change
        if spot > 0 and spot_base > 0:
            # each stock's price move weighted by its option-OI notional (shares x price)
            oi_w = spot * (side_total(prev, "call") + side_total(prev, "put"))
            S["_pxw"] += oi_w
            S["_pxsum"] += oi_w * (spot / spot_base - 1) * 100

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
    return {"sectors": sectors, "series": series, "as_of": as_of, "latest": latest, "excluded": excluded}


def intraday_points(m: dict, sector: str, d: _date, t_from: _time, t_to: _time, step: int = 5) -> list[dict]:
    """Net OI change (shares) on a `step`-minute grid, each stock forward-filled.

    Rows are stamped with the minute their quotes arrived (a sweep spreads its
    stocks over several minutes, focused stocks update every minute), so stocks
    never share one bucket. A grid point is null only before ANY stock of the
    sector has a row in the range (09:15 is the previous close, a change of 0); afterwards each stock contributes its latest
    value at or before the point (its range-start value until its first row).
    The final point is always the newest row, so it equals the detail figures.
    """
    syms = m["series"].get(sector) or {}
    step = max(1, int(step))
    pts_ist = {
        sym: [(b.astimezone(IST), cv, pv) for b, cv, pv in meta["pts"]] for sym, meta in syms.items()
    }
    first = min((p[0][0] for p in pts_ist.values() if p), default=None)
    # 09:15 is the previous close itself: a change of zero (see FIRST_READING_BY)
    opens = first is not None and t_from <= SESSION_OPEN and first.time() <= FIRST_READING_BY
    out = []
    cur = datetime.combine(d, t_from).replace(tzinfo=IST)
    end = min(datetime.combine(d, t_to).replace(tzinfo=IST), m["as_of"].astimezone(IST) if m["as_of"] else cur)
    if end < cur:
        # The newest stored snapshot predates the range: nothing moved inside it.
        # The overview still reports the sector (flat, on its full base); there is
        # simply no point on this chart's grid to draw.
        return []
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
            v = 0.0 if opens and g.time() == SESSION_OPEN else None
            out.append({"t": g.strftime("%H:%M"), "put": v, "call": v})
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
