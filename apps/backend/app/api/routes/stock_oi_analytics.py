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


def _t(r: dict) -> _time:
    return r["bucket"].astimezone(IST).time()


def _window(rows: list[dict], t_from: _time, t_to: _time) -> list[dict]:
    # No fallback to the whole day: an empty range means "no change in it".
    return [r for r in rows if t_from <= _t(r) <= t_to]


def _valid_baseline(baseline: Optional[dict], rows: list[dict]) -> Optional[dict]:
    """The previous close only counts for the SAME contract month. The day after
    an expiry, yesterday's close is the expired series, and comparing against it
    would show the whole roll as build-up / unwinding."""
    if not baseline or not rows:
        return baseline
    b_exp, r_exp = baseline.get("expiry"), rows[-1].get("expiry")
    return baseline if (b_exp is None or r_exp is None or b_exp == r_exp) else None


def _fut_prev_close(fut_rows: list[dict]) -> float:
    """Futures previous close from Angel's day % change: ltp / (1 + pct / 100)."""
    for fr in fut_rows:
        ltp, pct = float(fr.get("ltp") or 0), float(fr.get("price_change_pct") or 0)
        if ltp > 0 and pct > -100:
            return ltp / (1 + pct / 100)
    return 0.0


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
    """Expiries present in the stored stock-option OI for this symbol (latest day).

    The made-up "today+7 / today+35" dates matched no stored row, so the expiry
    filter silently did nothing. Falls back to them only when nothing is stored.
    """
    from app.db import models

    sym = (symbol or "RELIANCE").upper()
    today = datetime.now(IST).date()
    try:
        latest = await latest_stock_option_oi_date(sym)
        if latest:
            async with get_sessionmaker()() as session:
                exps = (await session.execute(
                    select(models.StockOptionOI.expiry).where(
                        models.StockOptionOI.symbol == sym,
                        models.StockOptionOI.trade_date == latest,
                        models.StockOptionOI.expiry.is_not(None),
                    ).distinct()
                )).scalars().all()
            live = sorted(e for e in exps if e >= today) or sorted(exps)
            if live:
                return {"expiries": [{"date": e.isoformat(), "days": (e - today).days} for e in live]}
    except Exception:
        pass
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
    trade_date = _date.fromisoformat(date) if date else datetime.now(IST).date()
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

        baseline = _valid_baseline(await load_stock_option_oi_baseline(sym, before=trade_date), rows)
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
        before = [r for r in rows if _t(r) < t_from]

        def _prev(side: str) -> float:
            """Previous-day close: the base of every % on the page."""
            prev = _side_value(baseline, side, inr) if baseline else 0.0
            # No usable baseline: the day's first observation, same as /stock-series.
            return prev if prev > 0 else _side_value(rows[0], side, inr)

        def _start(side: str) -> float:
            """OI at the range start. From the open that is the previous close, so
            the opening gap counts; a later start uses the last observation before
            the range, so only OI added / removed INSIDE [from, to] is counted."""
            return _side_value(before[-1], side, inr) if before else _prev(side)

        def _side(side: str) -> dict:
            series = [_start(side)] + [_side_value(r, side, inr) for r in window_rows]
            build, unwind = _buildup_unwinding(series)
            return {
                "totalOI": series[-1],  # OI at the end of the range
                "buildUp": build,
                "unwinding": unwind,
                "prevTotalOI": _prev(side),
            }

        return {
            "selectedStock": sym,
            "tradeDate": trade_date.isoformat(),  # may differ from ?date= after the no-data fallback
            "updatedAt": datetime.now(IST).isoformat(),
            "call": _side("call"),
            "put": _side("put"),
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
    trade_date = _date.fromisoformat(date) if date else datetime.now(IST).date()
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

        baseline = _valid_baseline(await load_stock_option_oi_baseline(sym, before=trade_date), rows)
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
        # Previous close, not today's first print: the % lines read "vs previous close".
        prev_fut = _fut_prev_close(fut.get("rows", [])) or first_fut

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
            "tradeDate": trade_date.isoformat(),
            "futContract": trade_date.isoformat(),
            "priceSource": "futures",
            "prevClose": {
                "callOI": _side_value(baseline, "call", inr) if baseline else _side_value(rows[0], "call", inr),
                "putOI": _side_value(baseline, "put", inr) if baseline else _side_value(rows[0], "put", inr),
                "price": prev_fut,
                "futPrice": prev_fut,
            },
            "points": points,
            "phaseConfig": {"pricePct": 0.006, "oiPct": 0.05, "dominance": 1.5},
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(503, detail=f"Database error: {e}")
