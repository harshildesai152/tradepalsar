"""Sectorial OI Analytics endpoints.

Endpoints:
  GET /api/sectorial-oi
  GET /api/sectorial-oi/detail?sector=IT
  GET /api/sectorial-oi/intraday?sector=IT

Accepts query parameters:
  date=YYYY-MM-DD
  from=HH:MM
  to=HH:MM
  expiries=YYYY-MM-DD,YYYY-MM-DD

Source of truth: per-stock option OI in `stock_option_oi` (INR value), aggregated
by sector. Falls back to the dedicated `sectorial_oi_snapshots` table when it has
data. All three endpoints are computed from the same series so they always agree.
"""
from __future__ import annotations

from bisect import bisect_right
from datetime import date as _date, datetime, time as _time, timezone, timedelta
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import select, func

from app.db.session import get_sessionmaker
from app.db.models import SectorialOISnapshot
from app.db.repository import (
    load_stock_option_oi_all,
    load_stock_option_oi_baselines,
)
from app.services.sectorial_oi_service import STOCK_SECTOR_MAP

router = APIRouter(prefix="/api/sectorial-oi", tags=["Sectorial OI Analytics"])

SECTORS = [
    "IT", "INFRA", "POWER", "AUTO", "REALTY",
    "METAL", "FMCG", "TELECOM", "CHEMICAL", "ENERGY",
    "BANK", "CEMENT", "PHARMA", "CONSUMER", "TEXTILE",
]

IST = timezone(timedelta(hours=5, minutes=30))


def _parse_params(
    date_str: Optional[str],
    from_str: Optional[str],
    to_str: Optional[str],
    expiries_str: Optional[str],
) -> tuple[_date, _time, _time, list[_date]]:
    d = _date.today()
    if date_str:
        try:
            d = _date.fromisoformat(date_str)
        except ValueError:
            raise HTTPException(400, detail={"message": f"Invalid date '{date_str}', expected YYYY-MM-DD"})

    def parse_t(val: str, name: str) -> _time:
        try:
            return _time.fromisoformat(val)
        except ValueError:
            raise HTTPException(400, detail={"message": f"Invalid {name} '{val}', expected HH:MM"})

    t_from = parse_t(from_str, "from") if from_str else _time(9, 15)
    t_to = parse_t(to_str, "to") if to_str else _time(15, 40)

    if t_from >= t_to:
        raise HTTPException(400, detail={"message": "from time must be before to time"})

    expiries: list[_date] = []
    if expiries_str:
        for part in expiries_str.split(","):
            part = part.strip()
            if not part:
                continue
            try:
                expiries.append(_date.fromisoformat(part))
            except ValueError:
                raise HTTPException(400, detail={"message": "Invalid expiry date format, expected YYYY-MM-DD"})
    return d, t_from, t_to, expiries


def _val(row: dict, side: str, inr: bool) -> float:
    return float(row.get(f"{side}_{'val' if inr else 'oi'}") or 0)


def _inr(rows: list[dict], bases: dict[str, dict]) -> bool:
    if any((r.get("call_val") or 0) or (r.get("put_val") or 0) for r in rows):
        return True
    return any((b.get("call_val") or 0) or (b.get("put_val") or 0) for b in bases.values())


def _empty_metrics() -> dict:
    return {
        "putPrev": 0.0, "putCur": 0.0, "callPrev": 0.0, "callCur": 0.0,
        "putBuildup": 0.0, "putUnwinding": 0.0,
        "callBuildup": 0.0, "callUnwinding": 0.0,
    }


def _build_metrics(d: _date, t_from: _time, t_to: _time,
                   rows: list[dict], bases: dict[str, dict]) -> Optional[dict]:
    """Aggregate per-stock OI rows into per-sector prev/cur/buildup/unwinding.

    Same range math as /api/stock-oi: build-up / unwinding count only OI added /
    removed inside [from, to]. The range starts at the previous close when `from`
    is the open (opening gap included), else at the last snapshot before `from`.
    prev stays the previous close (base of every %) and cur = prev + net, so
    cur - prev == buildup + unwinding per side.
    """
    if not rows:
        return None
    inr = _inr(rows, bases)
    dt_from = datetime.combine(d, t_from).replace(tzinfo=IST)
    dt_to = datetime.combine(d, t_to).replace(tzinfo=IST)

    sectors = {s: _empty_metrics() for s in SECTORS}
    symbols: dict[str, dict] = {}

    by_symbol: dict[str, list] = {}
    for r in rows:
        by_symbol.setdefault(r["symbol"], []).append(r)

    for sym, srows in by_symbol.items():
        sector = STOCK_SECTOR_MAP.get(sym)
        if sector not in sectors:
            continue
        srows = [r for r in srows if r["bucket"] <= dt_to]
        if not srows:
            continue
        srows.sort(key=lambda x: x["bucket"])
        base = bases.get(sym)

        def _base(side: str) -> float:
            prev = _val(base, side, inr) if base else 0.0
            # Baselines written before the INR columns existed hold 0; use the
            # first snapshot then so prev/unwinding remain meaningful.
            return prev if prev > 0 else _val(srows[0], side, inr)

        base_c = _base("call")
        base_p = _base("put")
        before = [r for r in srows if r["bucket"] < dt_from]
        start_c = _val(before[-1], "call", inr) if before else base_c
        start_p = _val(before[-1], "put", inr) if before else base_p

        prev_c, prev_p = start_c, start_p
        last_c, last_p = start_c, start_p
        points = []
        for r in srows:
            if r["bucket"] < dt_from:
                points.append((r["bucket"], _val(r, "call", inr), _val(r, "put", inr)))
                continue
            c = _val(r, "call", inr)
            p = _val(r, "put", inr)
            dc, dp = c - prev_c, p - prev_p
            if dc > 0:
                sectors[sector]["callBuildup"] += dc
            else:
                sectors[sector]["callUnwinding"] += dc
            if dp > 0:
                sectors[sector]["putBuildup"] += dp
            else:
                sectors[sector]["putUnwinding"] += dp
            prev_c, prev_p = c, p
            last_c, last_p = c, p
            points.append((r["bucket"], c, p))

        sectors[sector]["callPrev"] += base_c
        sectors[sector]["putPrev"] += base_p
        sectors[sector]["callCur"] += base_c + (last_c - start_c)
        sectors[sector]["putCur"] += base_p + (last_p - start_p)
        symbols.setdefault(sector, {})[sym] = {
            "base_c": start_c, "base_p": start_p, "points": points,
        }

    return {"inr": inr, "sectors": sectors, "symbols": symbols}


def _grid(d: _date, t_from: _time, t_to: _time) -> list[datetime]:
    dt_from = datetime.combine(d, t_from).replace(tzinfo=IST)
    dt_to = datetime.combine(d, t_to).replace(tzinfo=IST)
    out = []
    cur = dt_from
    while cur <= dt_to:
        out.append(cur)
        cur += timedelta(minutes=5)
    if out and out[-1] < dt_to:
        out.append(dt_to)
    return out


def _value_at(points: list[tuple], minute: datetime, side_idx: int) -> float:
    """Last point value at/just before `minute` (forward fill)."""
    if not points:
        return 0.0
    i = bisect_right([p[0] for p in points], minute) - 1
    if i < 0:
        return 0.0
    return float(points[i][side_idx] or 0)


def _intraday_points(metrics: dict, sector: str, d: _date, t_from: _time, t_to: _time) -> list[dict]:
    syms = metrics["symbols"].get(sector) or {}
    out = []
    for bt in _grid(d, t_from, t_to):
        net_put = 0.0
        net_call = 0.0
        for meta in syms.values():
            pts = meta["points"]
            base_c, base_p = meta["base_c"], meta["base_p"]
            if not pts or bt < pts[0][0]:
                c, p = base_c, base_p  # before the first snapshot: no change
            else:
                c = _value_at(pts, bt, 1)
                p = _value_at(pts, bt, 2)
            net_call += c - base_c
            net_put += p - base_p
        out.append({"t": bt.strftime("%H:%M"), "put": round(net_put, 2), "call": round(net_call, 2)})
    return out


async def _metrics_from_stock(d: _date, t_from: _time, t_to: _time, expiries: list[_date]) -> Optional[dict]:
    rows = await load_stock_option_oi_all(d, expiries)
    if not rows:
        return None
    bases = await load_stock_option_oi_baselines(expiries)
    return _build_metrics(d, t_from, t_to, rows, bases)


async def _metrics_from_snapshots(d: _date, t_from: _time, t_to: _time, expiries: list[_date]) -> Optional[dict]:
    """Legacy per-contract snapshot path (used when the stock table is empty)."""
    async with get_sessionmaker()() as session:
        stmt = select(SectorialOISnapshot).where(SectorialOISnapshot.trade_date == d)
        if expiries:
            stmt = stmt.where(SectorialOISnapshot.expiry.in_(expiries))
        rows = (await session.execute(stmt)).scalars().all()
        if not rows:
            latest = (await session.execute(
                select(func.max(SectorialOISnapshot.trade_date)).where(
                    SectorialOISnapshot.trade_date <= d
                )
            )).scalar()
            if latest and latest != d:
                stmt = select(SectorialOISnapshot).where(SectorialOISnapshot.trade_date == latest)
                rows = (await session.execute(stmt)).scalars().all()
                d = latest
    if not rows:
        return None

    dt_to = datetime.combine(d, t_to).replace(tzinfo=IST)
    sectors = {s: _empty_metrics() for s in SECTORS}
    symbols: dict[str, dict] = {}
    by_token: dict[str, list] = {}
    for r in rows:
        by_token.setdefault(r.token, []).append(r)

    for snaps in by_token.values():
        if not snaps:
            continue
        sec = snaps[0].sector
        side = "call" if snaps[0].side == "CE" else "put"
        if sec not in sectors:
            continue
        snaps.sort(key=lambda x: x.ts)
        snaps = [s for s in snaps if s.ts <= dt_to]
        if not snaps:
            continue

        def value(s):
            price = s.ltp if s.ltp and s.ltp > 0 else 1000.0
            return float(s.oi) * float(s.lot_size) * price

        base = value(snaps[0])
        prev = base
        last = base
        points = []
        for s in snaps:
            v = value(s)
            dv = v - prev
            if side == "call":
                sectors[sec]["callBuildup" if dv > 0 else "callUnwinding"] += dv
            else:
                sectors[sec]["putBuildup" if dv > 0 else "putUnwinding"] += dv
            prev = v
            last = v
            points.append((s.ts, v))
        if side == "call":
            sectors[sec]["callPrev"] += base
            sectors[sec]["callCur"] += last
        else:
            sectors[sec]["putPrev"] += base
            sectors[sec]["putCur"] += last
        symbols.setdefault(sec, {})[snaps[0].symbol + ":" + side] = {
            "base_c": base if side == "call" else 0.0,
            "base_p": base if side == "put" else 0.0,
            "points": [(t, v, 0.0) if side == "call" else (t, 0.0, v) for t, v in points],
        }
    return {"inr": True, "sectors": sectors, "symbols": symbols}


async def _metrics(d: _date, t_from: _time, t_to: _time, expiries: list[_date]) -> Optional[dict]:
    m = await _metrics_from_stock(d, t_from, t_to, expiries)
    if m is not None:
        return m
    return await _metrics_from_snapshots(d, t_from, t_to, expiries)


@router.get("")
async def get_sectorial_oi(
    request: Request,
    date: Optional[str] = None,
    from_time: Optional[str] = Query(None, alias="from"),
    to: Optional[str] = None,
    expiries: Optional[str] = None,
):
    """Return sector-aggregated previous and current OI in INR for all 15 sectors."""
    d, t_from, t_to, exp_list = _parse_params(date, from_time, to, expiries)
    m = await _metrics(d, t_from, t_to, exp_list)
    if not m:
        return []
    return [
        {
            "sector": s,
            "putPrev": round(m["sectors"][s]["putPrev"], 2),
            "putCur": round(m["sectors"][s]["putCur"], 2),
            "callPrev": round(m["sectors"][s]["callPrev"], 2),
            "callCur": round(m["sectors"][s]["callCur"], 2),
        }
        for s in SECTORS
    ]


@router.get("/detail")
async def get_sectorial_oi_detail(
    request: Request,
    sector: str = Query(...),
    date: Optional[str] = None,
    from_time: Optional[str] = Query(None, alias="from"),
    to: Optional[str] = None,
    expiries: Optional[str] = None,
):
    """Return detailed buildup and unwinding for a single sector."""
    if sector not in SECTORS:
        raise HTTPException(400, detail={"message": f"Invalid sector '{sector}'. Must be one of {SECTORS}"})
    d, t_from, t_to, exp_list = _parse_params(date, from_time, to, expiries)
    m = await _metrics(d, t_from, t_to, exp_list)
    if not m:
        return {}
    s = m["sectors"][sector]
    return {
        "sector": sector,
        "putPrev": round(s["putPrev"], 2),
        "putBuildup": round(s["putBuildup"], 2),
        "putUnwinding": round(s["putUnwinding"], 2),
        "callPrev": round(s["callPrev"], 2),
        "callBuildup": round(s["callBuildup"], 2),
        "callUnwinding": round(s["callUnwinding"], 2),
    }


@router.get("/intraday")
async def get_sectorial_oi_intraday(
    request: Request,
    sector: str = Query(...),
    date: Optional[str] = None,
    from_time: Optional[str] = Query(None, alias="from"),
    to: Optional[str] = None,
    expiries: Optional[str] = None,
):
    """Return 5-minute intraday net OI change series for a single sector.

    Values are cumulative change from the start of the range (previous-day close
    when `from` is the open), so the last point equals detail's
    putBuildup+putUnwinding (and call).
    """
    if sector not in SECTORS:
        raise HTTPException(400, detail={"message": f"Invalid sector '{sector}'. Must be one of {SECTORS}"})
    d, t_from, t_to, exp_list = _parse_params(date, from_time, to, expiries)
    m = await _metrics(d, t_from, t_to, exp_list)
    if not m:
        return {"sector": sector, "points": []}
    return {
        "sector": sector,
        "points": _intraday_points(m, sector, d, t_from, t_to),
    }
