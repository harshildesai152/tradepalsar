"""Per-stock option and futures OI.

Split out of the 1,780-line `dashboard.py`, where stock OI sat beside index OI,
sectors, SP, CZ and breakout with nothing but blank lines between them.

Bodies are unchanged from the original -- only the router, paths and imports
moved -- so this carries no behaviour risk.
"""
from __future__ import annotations

import logging
from datetime import date as _date
from datetime import datetime, time, timedelta

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import select

from app.core.timeframes import IST

# The moved bodies refer to _IST; keep the original spelling rather than
# rewriting ~300 lines of verbatim code.
_IST = IST
from app.db.models import BreakoutEvent, CZEventRow
from app.db.session import get_sessionmaker

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/oi/stock", tags=["OI · Stock"])


def _orch(request: Request):
    return request.app.state.orchestrator


_STOCK_OI_FIXED = [
    ("09:15", "9:15 AM"),
    ("09:30", "9:30 AM"),
    ("09:45", "9:45 AM"),
    ("10:15", "10:15 AM"),
    ("11:15", "11:15 AM (CZ OI)"),
    ("12:15", "12:15 PM"),
    ("13:15", "1:15 PM"),
    ("14:15", "2:15 PM"),
    ("15:30", "3:30 PM (Close)"),
]
# OI-change difference blocks: (label, earlier-key, later-key). Keys are the
# HH:MM fixed labels plus the two event keys "breakout" and "cz_breakout".
_STOCK_OI_DIFFS = [
    ("15M (9:30 -> 9:45)", "09:30", "09:45"),
    ("30M (9:45 -> 10:15)", "09:45", "10:15"),
    ("10:15 -> Breakout", "10:15", "breakout"),
    ("11:15 -> CZ Breakout", "11:15", "cz_breakout"),
    ("12:15 -> CZ Breakout", "12:15", "cz_breakout"),
    ("1:15 -> CZ Breakout", "13:15", "cz_breakout"),
    ("2:15 -> CZ Breakout", "14:15", "cz_breakout"),
]


def _oi_chg(now_val: float, base_val: float) -> dict:
    """Absolute + % change of `now_val` vs a baseline. % is None if base is 0."""
    abs_ = now_val - base_val
    return {
        "abs": round(abs_, 2),
        "pct": round(abs_ / base_val * 100, 2) if base_val else None,
    }


@router.get("/{symbol}")
async def stock_oi(symbol: str, request: Request, date: str | None = None):
    """Timed Total Call/Put OI for one F&O stock through the trading day.

    Returns the OI at each fixed clock time (9:15, 9:30, ... 3:30) plus the
    stock's 1H-SP breakout and CZ-breakout candle, every value's change vs the
    PREVIOUS DAY's closing OI, and the change-difference blocks between chosen
    snapshots (both legs measured against previous day). Raw numbers; the
    frontend renders them in K/L/Cr.

    `date` optional IST `YYYY-MM-DD`; omit for today (falls back to the latest
    day that has data if today is empty).
    """
    from datetime import date as _date
    from datetime import time as _time

    from app.db.repository import (
        latest_stock_option_oi_date,
        load_stock_option_oi_baseline,
        load_stock_option_oi_day,
    )

    sym = symbol.upper()

    trade_date = None
    if date:
        try:
            trade_date = _date.fromisoformat(date)
        except ValueError:
            raise HTTPException(400, f"Invalid date '{date}', expected YYYY-MM-DD")
    if trade_date is None:
        trade_date = datetime.now(_IST).date()
        rows = await load_stock_option_oi_day(sym, trade_date)
        if not rows:
            fallback = await latest_stock_option_oi_date(sym)
            if fallback:
                trade_date, rows = fallback, await load_stock_option_oi_day(sym, fallback)
    else:
        rows = await load_stock_option_oi_day(sym, trade_date)

    _b = await load_stock_option_oi_baseline(sym, before=trade_date) or {}
    baseline = {"call_oi": float(_b.get("call_oi") or 0.0), "put_oi": float(_b.get("put_oi") or 0.0)}

    # Resolve the row nearest at-or-before a target IST time (robust to a missed
    # minute); fall back to the earliest row of the day if none precede it.
    def _at(t: _time) -> dict | None:
        """The last reading at or before `t`, or None if the feed started later.

        There is deliberately NO fallback to the day's first row. Returning the
        09:18 reading for the 09:15 slot would set has_data=True and make the
        diff blocks compute a real-looking delta (often exactly 0, when two
        slots resolve to the same fallback row) out of data that does not
        exist. An honest gap is better than a plausible fabrication.
        """
        best = None
        for r in rows:
            if r["bucket"].astimezone(_IST).time() <= t:
                best = r
        return best

    # Event times for this stock/day: 1H-SP breakout and latest CZ breakout.
    sm = get_sessionmaker()
    async with sm() as db:
        bo = (
            await db.execute(
                select(BreakoutEvent.breakout_time).where(
                    BreakoutEvent.symbol == sym, BreakoutEvent.trade_date == trade_date
                )
            )
        ).scalar_one_or_none()
        cz = (
            (
                await db.execute(
                    select(CZEventRow.breakout_time)
                    .where(
                        CZEventRow.symbol == sym,
                        CZEventRow.trade_date == trade_date,
                        CZEventRow.breakout_time.is_not(None),
                    )
                    .order_by(CZEventRow.breakout_time.desc())
                )
            )
            .scalars()
            .first()
        )

    # Build snap[key] = {call_oi, put_oi, time} for every fixed + event slot.
    snap: dict[str, dict] = {}
    display = []
    for hhmm, label in _STOCK_OI_FIXED:
        t = _time.fromisoformat(hhmm)
        row = _at(t)
        snap[hhmm] = {
            "call_oi": row["call_oi"] if row else 0.0,
            "put_oi": row["put_oi"] if row else 0.0,
            "time": hhmm,
            "has_data": row is not None,
        }
        display.append(
            {
                "key": hhmm,
                "label": label,
                "time": hhmm,
                "has_data": row is not None,
                "call_oi": snap[hhmm]["call_oi"],
                "put_oi": snap[hhmm]["put_oi"],
                "call_chg": _oi_chg(snap[hhmm]["call_oi"], baseline["call_oi"]),
                "put_chg": _oi_chg(snap[hhmm]["put_oi"], baseline["put_oi"]),
            }
        )

    # Event snapshots (inserted at their real time position for the frontend).
    for key, when, label in (("breakout", bo, "Breakout"), ("cz_breakout", cz, "CZ Breakout")):
        if when is None:
            snap[key] = {"call_oi": 0.0, "put_oi": 0.0, "time": None, "has_data": False}
            continue
        t_ist = when.astimezone(_IST)
        row = _at(t_ist.time())
        snap[key] = {
            "call_oi": row["call_oi"] if row else 0.0,
            "put_oi": row["put_oi"] if row else 0.0,
            "time": t_ist.strftime("%H:%M"),
            "has_data": row is not None,
        }
        display.append(
            {
                "key": key,
                "label": label,
                "time": snap[key]["time"],
                "has_data": row is not None,
                "call_oi": snap[key]["call_oi"],
                "put_oi": snap[key]["put_oi"],
                "call_chg": _oi_chg(snap[key]["call_oi"], baseline["call_oi"]),
                "put_chg": _oi_chg(snap[key]["put_oi"], baseline["put_oi"]),
            }
        )

    display.sort(key=lambda d: d["time"] or "99:99")

    # Difference blocks: abs = later - earlier; % measured against previous day.
    def _diff(later: float, earlier: float, base: float) -> dict:
        d = later - earlier
        return {"abs": round(d, 2), "pct": round(d / base * 100, 2) if base else None}

    differences = []
    for label, ek, lk in _STOCK_OI_DIFFS:
        earlier, later = snap.get(ek), snap.get(lk)
        if not earlier or not later or not earlier["has_data"] or not later["has_data"]:
            continue
        differences.append(
            {
                "label": label,
                "call_chg": _diff(later["call_oi"], earlier["call_oi"], baseline["call_oi"]),
                "put_chg": _diff(later["put_oi"], earlier["put_oi"], baseline["put_oi"]),
            }
        )

    return {
        "symbol": sym,
        "trade_date": trade_date.isoformat(),
        "prev_day": baseline,
        "snapshots": display,
        "differences": differences,
        "has_data": bool(rows),
    }


@router.get("/{symbol}/minute")
async def stock_oi_minute(symbol: str, request: Request, date: str | None = None):
    """Minute-by-minute Call/Put OI for one F&O stock throughout the trading day.

    Returns every stored OI snapshot (3-min buckets) from 9:15 to 15:30, plus the baseline
    (previous day close). Frontend uses this to power a timeline slider.

    `date` optional IST `YYYY-MM-DD`; omit for today (falls back to latest
    day that has data if today is empty).
    """
    from datetime import date as _date
    from app.db.repository import (
        latest_stock_option_oi_date,
        load_stock_option_oi_baseline,
        load_stock_option_oi_day,
    )

    sym = symbol.upper()

    trade_date = None
    if date:
        try:
            trade_date = _date.fromisoformat(date)
        except ValueError:
            raise HTTPException(400, f"Invalid date '{date}', expected YYYY-MM-DD")
    if trade_date is None:
        trade_date = datetime.now(_IST).date()
        rows = await load_stock_option_oi_day(sym, trade_date)
        if not rows:
            fallback = await latest_stock_option_oi_date(sym)
            if fallback:
                trade_date, rows = fallback, await load_stock_option_oi_day(sym, fallback)
    else:
        rows = await load_stock_option_oi_day(sym, trade_date)

    _b = await load_stock_option_oi_baseline(sym, before=trade_date) or {}
    baseline = {"call_oi": float(_b.get("call_oi") or 0.0), "put_oi": float(_b.get("put_oi") or 0.0)}

    # Build minute-by-minute time series
    snapshots = []
    for r in rows:
        bucket_ist = r["bucket"].astimezone(_IST)
        call_oi = r["call_oi"] or 0
        put_oi = r["put_oi"] or 0
        snapshots.append(
            {
                "time": bucket_ist.strftime("%H:%M"),
                "bucket": r["bucket"].isoformat(),
                "call_oi": call_oi,
                "put_oi": put_oi,
                "call_chg": {
                    "abs": round(call_oi - baseline["call_oi"], 2),
                    "pct": round((call_oi - baseline["call_oi"]) / baseline["call_oi"] * 100, 2)
                    if baseline["call_oi"]
                    else None,
                },
                "put_chg": {
                    "abs": round(put_oi - baseline["put_oi"], 2),
                    "pct": round((put_oi - baseline["put_oi"]) / baseline["put_oi"] * 100, 2)
                    if baseline["put_oi"]
                    else None,
                },
            }
        )

    return {
        "symbol": sym,
        "trade_date": trade_date.isoformat(),
        "prev_day": baseline,
        "snapshots": snapshots,
        "has_data": bool(rows),
    }


@router.get("/{symbol}/futures-history")
async def stock_oi_futures_history(symbol: str, request: Request, date: str | None = None):
    """Intraday FUTURES OI + price (5-min) for one stock, classified per bucket.

    The option-OI series (`/stock-oi/{symbol}` and `/minute`) carries no price,
    so the buildup regime (LONG/SHORT BUILDUP, SHORT COVERING, LONG UNWINDING)
    is derived here from the futures OI + LTP change bucket-over-bucket. The
    frontend overlays this on the option-OI curve and uses the latest bucket's
    regime as the directional tie-breaker for its bias verdict.

    Each row: { time, bucket, oi, ltp, price_change_pct, oi_change, buildup }.
    `date` optional IST `YYYY-MM-DD`; omit for today (falls back to the latest
    day with data).
    """
    from datetime import date as _date
    from app.db.repository import load_oi_5m_day
    from app.engine.oi_engine import classify_buildup

    sym = symbol.upper()
    trade_date = None
    if date:
        try:
            trade_date = _date.fromisoformat(date)
        except ValueError:
            raise HTTPException(400, f"Invalid date '{date}', expected YYYY-MM-DD")

    data = await load_oi_5m_day(sym, trade_date)
    rows = data["rows"]

    series = []
    prev_oi = prev_ltp = None
    for r in rows:
        oi = r["oi"] or 0.0
        ltp = r["ltp"] or 0.0
        oi_change = (oi - prev_oi) if prev_oi is not None else 0.0
        price_change = (ltp - prev_ltp) if prev_ltp is not None else 0.0
        # First bucket (no prior) stays NEUTRAL; classify_buildup guards ~0 moves.
        buildup = (
            classify_buildup(price_change, oi_change).value if prev_oi is not None else "NEUTRAL"
        )
        series.append(
            {
                "time": r["bucket"][11:16],
                "bucket": r["bucket"],
                "oi": oi,
                "ltp": ltp,
                "price_change_pct": r["price_change_pct"],
                "oi_change": round(oi_change, 2),
                "buildup": buildup,
            }
        )
        prev_oi, prev_ltp = oi, ltp

    return {
        "symbol": sym,
        "trade_date": data["trade_date"],
        "count": len(series),
        "latest_buildup": series[-1]["buildup"] if series else "NEUTRAL",
        "futures": series,
        "has_data": bool(series),
    }


