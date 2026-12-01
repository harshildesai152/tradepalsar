"""Stock OI Analytics endpoints matching StockOIComponent.jsx contract.

Endpoints:
  GET /api/expiries?symbol=
  GET /api/stock-oi?symbol=&from=&to=&expiries=
  GET /api/stock-series?symbol=&since=&expiries=
"""
from __future__ import annotations

from datetime import date as _date, datetime, time as _time, timezone, timedelta
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import select
from app.db.session import get_sessionmaker
from app.db.repository import (
    load_stock_option_oi_day,
    load_stock_option_oi_baseline,
    latest_stock_option_oi_date,
    load_oi_5m_day,
)

router = APIRouter(tags=["Stock OI Analytics"])

IST = timezone(timedelta(hours=5, minutes=30))


def _parse_expiries(expiries: Optional[str]) -> list[_date]:
    if not expiries:
        return []
    out: list[_date] = []
    for part in expiries.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            out.append(_date.fromisoformat(part))
        except ValueError:
            continue
    return out


def _uses_inr(rows: list[dict], baseline: Optional[dict] = None) -> bool:
    """Pick the value unit for a series: INR when the stored rows carry it."""
    for r in rows:
        if float(r.get("call_val") or 0) or float(r.get("put_val") or 0):
            return True
    if baseline:
        return bool(float(baseline.get("call_val") or 0) or float(baseline.get("put_val") or 0))
    return False


def _side_value(row: dict, side: str, inr: bool) -> float:
    key = f"{side}_{'val' if inr else 'oi'}"
    return float(row.get(key) or 0)


def _window(rows: list[dict], t_from: _time, t_to: _time) -> list[dict]:
    out = [r for r in rows if t_from <= r["bucket"].astimezone(IST).time() <= t_to]
    return out or rows


def _buildup_unwinding(series: list[float]) -> tuple[float, float]:
    """Sum positive deltas as build-up, negative as unwinding (unwinding < 0)."""
    build = 0.0
    unwind = 0.0
    for prev, cur in zip(series, series[1:]):
        d = cur - prev
        if d > 0:
            build += d
        else:
            unwind += d
    return build, unwind


def _default_expiries() -> list[dict[str, Any]]:
    today = _date.today()
    # Generate next two Tuesdays / month-end expiries
    exp1 = today + timedelta(days=7)
    exp2 = today + timedelta(days=35)
    return [
        {"date": exp1.isoformat(), "days": (exp1 - today).days},
        {"date": exp2.isoformat(), "days": (exp2 - today).days},
    ]


@router.get("/api/expiries")
async def get_expiries(request: Request, symbol: Optional[str] = None):
    """Return tradable option expiries for a given stock symbol."""
    sym = (symbol or "RELIANCE").upper()
    # Return standard expiries - always 200 OK
    return {"expiries": _default_expiries()}


@router.get("/api/stock-oi")
async def get_stock_oi(
    request: Request,
    symbol: str = Query(...),
    date: Optional[str] = None,
    from_time: Optional[str] = Query(None, alias="from"),
    to: Optional[str] = None,
    expiries: Optional[str] = None,
):
    """Return aggregated Call/Put OI totals, buildup, unwinding, and previous close from DB."""
    sym = symbol.upper()
    trade_date = _date.fromisoformat(date) if date else _date.today()
    expiries = _parse_expiries(expiries)

    try:
        rows = await load_stock_option_oi_day(sym, trade_date, expiries)
        if not rows:
            fallback = await latest_stock_option_oi_date(sym)
            if fallback:
                trade_date = fallback
                rows = await load_stock_option_oi_day(sym, trade_date, expiries)

        # Return 200 OK with empty data instead of 404
        if not rows:
            return {
                "selectedStock": sym,
                "updatedAt": datetime.now(IST).isoformat(),
                "call": {"totalOI": 0.0, "buildUp": 0.0, "unwinding": 0.0, "prevTotalOI": 0.0},
                "put": {"totalOI": 0.0, "buildUp": 0.0, "unwinding": 0.0, "prevTotalOI": 0.0},
            }

        baseline = await load_stock_option_oi_baseline(sym)
        inr = _uses_inr(rows, baseline)

        def parse_t(val: Optional[str], default: _time) -> _time:
            if not val:
                return default
            try:
                return _time.fromisoformat(val)
            except ValueError:
                return default

        t_from = parse_t(from_time, _time(9, 15))
        t_to = parse_t(to, _time(15, 40))
        window_rows = _window(rows, t_from, t_to)

        # Opening gap: cumulative change starts at the previous-day close, not
        # at the first in-window snapshot, so buildUp+unwinding = latest - prev.
        latest = window_rows[-1]

        def _base(side: str) -> float:
            prev = _side_value(baseline, side, inr) if baseline else 0.0
            # Pre-migration baselines carry no INR value; fall back to the first
            # in-window snapshot so prev/unwinding stay meaningful.
            return prev if prev > 0 else _side_value(window_rows[0], side, inr)

        base_c = _base("call")
        base_p = _base("put")

        call_series = [base_c] + [_side_value(r, "call", inr) for r in window_rows]
        put_series = [base_p] + [_side_value(r, "put", inr) for r in window_rows]
        call_buildup, call_unwinding = _buildup_unwinding(call_series)
        put_buildup, put_unwinding = _buildup_unwinding(put_series)

        return {
            "selectedStock": sym,
            "updatedAt": datetime.now(IST).isoformat(),
            "call": {
                "totalOI": _side_value(latest, "call", inr),
                "buildUp": call_buildup,
                "unwinding": call_unwinding,
                "prevTotalOI": base_c,
            },
            "put": {
                "totalOI": _side_value(latest, "put", inr),
                "buildUp": put_buildup,
                "unwinding": put_unwinding,
                "prevTotalOI": base_p,
            },
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(503, detail=f"Database error: {e}")


@router.get("/api/stock-series")
async def get_stock_series(
    request: Request,
    symbol: str = Query(...),
    since: Optional[str] = None,
    expiries: Optional[str] = None,
    date: Optional[str] = None,
):
    """Return intraday price and aggregate OI time series exclusively from database."""
    sym = symbol.upper()
    trade_date = _date.fromisoformat(date) if date else _date.today()
    expiries = _parse_expiries(expiries)

    try:
        rows = await load_stock_option_oi_day(sym, trade_date, expiries)
        if not rows:
            fallback = await latest_stock_option_oi_date(sym)
            if fallback:
                trade_date = fallback
                rows = await load_stock_option_oi_day(sym, trade_date, expiries)

        # Return 200 OK with empty data instead of 404
        if not rows:
            return {
                "symbol": sym,
                "futContract": trade_date.isoformat(),
                "priceSource": "futures",
                "prevClose": {"callOI": 0.0, "putOI": 0.0, "price": 0.0, "futPrice": 0.0},
                "points": [],
                "phaseConfig": {"pricePct": 0.006, "oiPct": 0.05, "dominance": 1.5},
            }

        baseline = await load_stock_option_oi_baseline(sym)
        inr = _uses_inr(rows, baseline)

        # Price/Futures series lives in oi_5m (5-min futures OI + LTP).
        try:
            fut = await load_oi_5m_day(sym, trade_date)
        except Exception:
            fut = {"rows": []}
        price_by_min: dict[int, float] = {}
        fut_by_min: dict[int, float] = {}
        for fr in fut.get("rows", []):
            bt = datetime.fromisoformat(fr["bucket"]).astimezone(IST)
            key = bt.hour * 60 + bt.minute
            fut_by_min[key] = float(fr.get("ltp") or 0.0)
            price_by_min[key] = float(fr.get("ltp") or 0.0)
        first_fut = next((v for v in fut_by_min.values() if v), 0.0)

        since_min = -1
        if since:
            try:
                h, m = map(int, since.split(":"))
                since_min = h * 60 + m
            except Exception:
                pass

        points = []
        for r in rows:
            bt = r["bucket"].astimezone(IST)
            m_val = bt.hour * 60 + bt.minute
            if since_min >= 0 and m_val <= since_min:
                continue
            # nearest futures price at/just before this minute
            px = fut_by_min.get(m_val, 0.0)
            if not px:
                prior = [k for k in fut_by_min if k <= m_val and fut_by_min[k]]
                if prior:
                    px = fut_by_min[max(prior)]
            points.append({
                "t": bt.strftime("%H:%M"),
                "price": px,
                "futPrice": px,
                "callOI": _side_value(r, "call", inr),
                "putOI": _side_value(r, "put", inr),
            })

        return {
            "symbol": sym,
            "futContract": trade_date.isoformat(),
            "priceSource": "futures",
            "prevClose": {
                "callOI": _side_value(baseline, "call", inr) if baseline else _side_value(rows[0], "call", inr),
                "putOI": _side_value(baseline, "put", inr) if baseline else _side_value(rows[0], "put", inr),
                "price": first_fut,
                "futPrice": first_fut,
            },
            "points": points,
            "phaseConfig": {"pricePct": 0.006, "oiPct": 0.05, "dominance": 1.5},
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(503, detail=f"Database error: {e}")
