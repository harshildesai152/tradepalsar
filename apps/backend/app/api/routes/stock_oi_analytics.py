"""Stock OI Analytics endpoints matching StockOIComponent.jsx contract.

Endpoints:
  GET /api/expiries?symbol=&date=
  GET /api/stock-oi?symbol=&from=&to=&expiries=
  GET /api/stock-series?symbol=&since=&expiries=
  GET /api/stock-oi/strikes?symbol=&at=HH:MM   (debug: per-strike dump)

Unit everywhere: OI in SHARES (Angel opnInterest = quantity, as on Sensibull),
summed over the full nearest-expiry chain. ₹ premium value is a separate
`valueINR` field. Math: app/engine/stock_oi_calc.py.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date as _date, datetime, time as _time, timezone, timedelta
from typing import Optional
from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import select
from app.db.session import get_sessionmaker
from app.core.config import get_settings
from app.core.timeframes import session_day
from app.db.repository import (
    load_stock_option_oi_day_light,
    load_stock_option_oi_strikes,
    load_stock_option_oi_baseline,
    latest_stock_option_oi_date,
)
from app.engine.sector_day import AUCTION_START, change_at
from app.engine.stock_oi_calc import (
    FIRST_READING_BY,
    SESSION_CLOSE,
    SESSION_OPEN,
    buckets_needing_strikes,
    last_price,
    previous_close,
    range_summary,
    resolve_baseline,
    side_total,
)
from app.engine.stock_oi_phase import PHASE_CONFIG, PHASE_MINUTES, phase_blocks, phase_minutes
from app.services import day_close, sector_change, stock_oi_backfill, stock_oi_focus
from app.services.stock_oi_ingest import parse_strikes

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Stock OI Analytics"])

IST = timezone(timedelta(hours=5, minutes=30))
_PHASE_RULE = {"minutes": PHASE_MINUTES, "pricePct": PHASE_CONFIG["pricePct"], "oiPct": PHASE_CONFIG["oiPct"]}


def _focus(sym: str, trade_date: _date) -> dict:
    """Register `sym` for the 1-minute tier (only when today's page is open)
    and describe how often it is refreshed."""
    s = get_settings()
    fixed = stock_oi_focus.fixed_symbols(s.stock_oi_focus_symbols)
    today = datetime.now(IST).date()
    if trade_date == today:
        stock_oi_focus.touch(sym, today)
    sticky = today if s.stock_oi_focus_sticky_day else None
    live = stock_oi_focus.is_focused(sym, s.stock_oi_focus_ttl_seconds, s.stock_oi_focus_max, fixed, sticky)
    return {
        "focus": live,
        "focusSeconds": s.stock_oi_focus_interval_seconds,
        "sweepMinutes": s.stock_oi_sweep_minutes,
    }


def _typical_step(rows: list[dict]) -> int:
    """Median gap (minutes) between a stock's stored rows: 1 while it is in the
    focus tier, ~sweep interval otherwise. The chart breaks the line only on
    gaps clearly longer than this."""
    ts = [r["bucket"].astimezone(IST) for r in rows]
    gaps = sorted(
        int((b - a).total_seconds() // 60) for a, b in zip(ts, ts[1:]) if b > a
    )
    if not gaps:
        return 1
    return max(1, gaps[len(gaps) // 2])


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


def _t(r: dict) -> _time:
    return r["bucket"].astimezone(IST).time()


def _parse_t(val: Optional[str], default: _time) -> _time:
    if not val:
        return default
    try:
        return _time.fromisoformat(val)
    except ValueError:
        raise HTTPException(400, detail=f"Invalid time '{val}', expected HH:MM")


def _parse_date(val: Optional[str]) -> _date:
    """The session to show: without a date, or on one without trading, the last one."""
    if not val:
        return session_day()
    try:
        return session_day(asked=_date.fromisoformat(val))
    except ValueError:
        raise HTTPException(400, detail=f"Invalid date '{val}', expected YYYY-MM-DD")


async def _rows_for(sym: str, trade_date: _date, expiries: list[_date]) -> tuple[_date, list[dict]]:
    """The day's snapshots WITHOUT their per-strike blobs (see _hydrate)."""
    rows = await load_stock_option_oi_day_light(sym, trade_date, expiries)
    if not rows:
        fallback = await latest_stock_option_oi_date(sym)
        if fallback and fallback != trade_date:
            trade_date = fallback
            rows = await load_stock_option_oi_day_light(sym, trade_date, expiries)
    return trade_date, await _at_official_close(sym, trade_date, rows)


async def _at_official_close(sym: str, trade_date: _date, rows: list[dict]) -> list[dict]:
    """`rows` with the share's official close (closing auction) as the session's last price.

    A rebuilt minute carries the last candle instead, which is not the auction's price;
    Sector Scope and the sector line show the official close too. Without one, as stored.
    """
    if not rows or _t(rows[-1]).hour * 60 + _t(rows[-1]).minute < AUCTION_START:
        return rows
    try:
        close = (await day_close.load(trade_date)).get(sym)
    except Exception:
        logger.exception("official close of %s (%s) unavailable", sym, trade_date)
        return rows
    return [*rows[:-1], {**rows[-1], "spot": close}] if close else rows


async def _sector_day(request: Request, sym: str, trade_date: _date) -> Optional[dict]:
    """The day of the stock's sector, or None: it is an extra line, never a reason to fail."""
    try:
        return await sector_change.load(request.app, sym, trade_date)
    except Exception:
        logger.exception("sector change of %s (%s) unavailable", sym, trade_date)
        return None


async def _hydrate(sym: str, trade_date: _date, rows: list[dict], buckets: list) -> None:
    """Load the per-strike blobs of `buckets` into `rows`, in place.

    Everything else the page shows (totals, prices, the whole chart) comes from
    scalar columns, so only the one or two snapshots the per-strike math reads
    are fetched. Rows left with strikes=None are never parsed.
    """
    if not buckets:
        return
    blobs = await load_stock_option_oi_strikes(sym, trade_date, buckets)
    if not blobs:
        return
    for r in rows:
        if r["bucket"] in blobs:
            r["strikes"] = blobs[r["bucket"]]


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.astimezone(IST).isoformat() if dt else None


@router.get("/api/expiries")
async def get_expiries(request: Request, symbol: Optional[str] = None, date: Optional[str] = None):
    """Expiries present in the stored stock-option OI for this symbol.

    `date`: the session being looked at (its own expiries, `days` counted from it);
    without it, or when that day has no rows, the latest stored day. `tradeDate` says
    which day answered, so a page left open overnight can ask again once the new
    session has its first rows. Only real stored expiries are returned (empty list =
    no filter); invented dates matched no stored row and made the filter silently do
    nothing.
    """
    from app.db import models

    sym = (symbol or "RELIANCE").upper()
    today = datetime.now(IST).date()
    asked = _parse_date(date) if date else None

    async def _of(day: _date) -> list[_date]:
        async with get_sessionmaker()() as session:
            return list((await session.execute(
                select(models.StockOptionOI.expiry).where(
                    models.StockOptionOI.symbol == sym,
                    models.StockOptionOI.trade_date == day,
                    models.StockOptionOI.expiry.is_not(None),
                ).distinct()
            )).scalars().all())

    try:
        day, exps = asked, (await _of(asked) if asked else [])
        if not exps:
            day = await latest_stock_option_oi_date(sym)
            exps = await _of(day) if day else []
        ref = day if asked else today  # days to expiry as of the session shown
        live = sorted(e for e in exps if e >= ref) or sorted(exps)
        if live:
            return {
                "tradeDate": day.isoformat(),
                "expiries": [{"date": e.isoformat(), "days": (e - ref).days} for e in live],
            }
    except Exception:
        logger.warning("expiries of %s unavailable", sym, exc_info=True)
    return {"tradeDate": None, "expiries": []}


@router.get("/api/stock-oi")
async def get_stock_oi(
    request: Request,
    symbol: str = Query(...),
    date: Optional[str] = None,
    from_time: Optional[str] = Query(None, alias="from"),
    to: Optional[str] = None,
    expiries: Optional[str] = None,
):
    """Stock-level Call/Put OI for [from, to] -- SHARES, full nearest-expiry chain.

    totalOI = OI of the last snapshot in the range; buildUp / unwinding are per
    strike vs the range start (previous close when from = 09:15); net =
    buildUp + unwinding; prevTotalOI = previous-day close. `asOf` is the
    snapshot bucket the numbers come from (not the server clock).
    """
    sym = symbol.upper()
    trade_date = _parse_date(date)
    update_mode = _focus(sym, trade_date)
    exp_list = _parse_expiries(expiries)
    t_from = _parse_t(from_time, SESSION_OPEN)
    t_to = min(_parse_t(to, SESSION_CLOSE), SESSION_CLOSE)
    empty_side = {"totalOI": 0.0, "buildUp": 0.0, "unwinding": 0.0, "net": 0.0, "prevTotalOI": 0.0,
                  "changePct": None, "valueINR": 0.0}

    try:
        trade_date, rows = await _rows_for(sym, trade_date, exp_list)
        baseline = await load_stock_option_oi_baseline(sym, before=trade_date) if rows else None
        await _hydrate(sym, trade_date, rows, buckets_needing_strikes(rows, t_from, t_to))
        summ = range_summary(rows, baseline, t_from, t_to)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(503, detail=f"Database error: {e}")

    if not summ:
        return {
            "selectedStock": sym, "tradeDate": trade_date.isoformat(), "unit": "shares",
            "asOf": None, "updatedAt": None,
            "call": empty_side, "put": empty_side, "pcr": None,
            "snapshots": len(rows), "updateMode": update_mode,
        }
    upto = [r for r in rows if r["bucket"] <= summ["as_of"]]
    return {
        "selectedStock": sym,
        "tradeDate": trade_date.isoformat(),  # may differ from ?date= after the no-data fallback
        "unit": "shares",
        "asOf": _iso(summ["as_of"]),
        "updatedAt": _iso(summ["as_of"]),  # data time, kept for the existing frontend field
        "expiry": summ["expiry"].isoformat() if summ["expiry"] else None,
        "baselineSource": summ["baseline_source"],
        "call": summ["call"],
        "put": summ["put"],
        "pcr": summ["pcr"],
        "spot": last_price(upto, "spot") or None,
        "spotPrevClose": previous_close(rows, "spot_prev"),
        "fut": last_price(upto, "fut") or None,
        "futPrevClose": previous_close(rows, "fut_prev"),
        "snapshots": len(rows),
        "updateMode": update_mode,
    }


@router.get("/api/stock-series")
async def get_stock_series(
    request: Request,
    symbol: str = Query(...),
    since: Optional[str] = None,
    expiries: Optional[str] = None,
    date: Optional[str] = None,
):
    """One point per stored snapshot: total Call/Put OI (shares), spot, futures and the
    change % of the stock's sector (engine/sector_day.py); and the phase of every
    15-minute block (engine/stock_oi_phase.py).

    Spot (`price`) and futures (`futPrice`) come from their own instruments; a
    missing price is sent as null, never copied from the other one. Buckets with
    no snapshot are simply absent -- the chart draws a gap there. The day opens with
    the OI of the previous close: that is the 09:15 point until its own reading exists.
    """
    sym = symbol.upper()
    trade_date = _parse_date(date)
    update_mode = _focus(sym, trade_date)
    exp_list = _parse_expiries(expiries)

    try:
        trade_date, rows = await _rows_for(sym, trade_date, exp_list)
        baseline = sector = None
        if rows:
            baseline, sector = await asyncio.gather(
                load_stock_option_oi_baseline(sym, before=trade_date),
                _sector_day(request, sym, trade_date),
            )
        # The series itself is all scalar columns; only resolve_baseline()'s
        # "first_snapshot" fallback reads a blob, so load that one row's.
        await _hydrate(sym, trade_date, rows, [rows[0]["bucket"]] if rows else [])
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(503, detail=f"Database error: {e}")

    if not rows:
        return {
            "symbol": sym, "tradeDate": trade_date.isoformat(), "unit": "shares",
            "bucketMinutes": 1, "asOf": None, "futContract": None, "updateMode": update_mode,
            "prevClose": {"callOI": None, "putOI": None, "price": None, "futPrice": None},
            "points": [], "sector": None, "phases": [], "phaseTotals": None, "phaseRule": _PHASE_RULE,
        }

    prev, source = resolve_baseline(baseline, rows)
    if trade_date == datetime.now(IST).date():
        # Minutes nobody collected today (before the first view / an outage)
        # are rebuilt from Angel's OI history in the background; the next
        # full load of the page shows them. No-op once done for the day.
        stock_oi_backfill.schedule(sym)
    since_t = _parse_t(since, _time(0, 0)) if since else None
    last = rows[-1]

    def sector_at(r: dict) -> Optional[float]:
        t = _t(r)
        return change_at(sector, t.hour * 60 + t.minute, final=r is last) if sector else None

    points = []
    if since_t is None and source == "prev_close" and SESSION_OPEN < _t(rows[0]) <= FIRST_READING_BY:
        points.append({
            "t": SESSION_OPEN.strftime("%H:%M"), "price": None, "futPrice": None, "sectorChg": None,
            "callOI": side_total(prev, "call"), "putOI": side_total(prev, "put"),
        })
    for r in rows:
        if since_t is not None and _t(r) <= since_t:
            continue
        points.append({
            "t": r["bucket"].astimezone(IST).strftime("%H:%M"),
            "price": r.get("spot") or None,
            "futPrice": r.get("fut") or None,
            "callOI": r["call_oi"],
            "putOI": r["put_oi"],
            "sectorChg": sector_at(r),
        })

    # Previous closes of the instruments come from the exchange (`close` field of
    # the quote), never from a row stored after today's close: see previous_close().
    spot_prev = previous_close(rows, "spot_prev")
    fut_prev = previous_close(rows, "fut_prev")
    phases = phase_blocks(rows)
    return {
        "symbol": sym,
        "tradeDate": trade_date.isoformat(),
        "unit": "shares",
        "bucketMinutes": _typical_step(rows),
        "updateMode": update_mode,
        "asOf": _iso(last["bucket"]),
        "futContract": last["expiry"].isoformat() if last.get("expiry") else None,
        "priceSource": "futures",
        "baselineSource": source,
        "prevClose": {
            "callOI": side_total(prev, "call") or None,
            "putOI": side_total(prev, "put") or None,
            "price": spot_prev,
            "futPrice": fut_prev,
        },
        "points": points,
        # The stock's sector at the newest reading: average change of its F&O stocks
        "sector": sector and {"name": sector["name"], "change": sector_at(last), "stocks": sector["stocks"]},
        # Total stored snapshots of the day: a client polling with `since`
        # reloads in full when this exceeds what it holds (minutes inserted
        # behind it by the gap backfill).
        "snapshots": len(rows),
        # Always the whole day, also with `since`: a new reading moves the running block.
        "phases": phases,
        "phaseTotals": phase_minutes(phases),
        "phaseRule": _PHASE_RULE,
    }


@router.get("/api/stock-oi/strikes")
async def get_stock_oi_strikes(
    request: Request,
    symbol: str = Query(...),
    date: Optional[str] = None,
    at: Optional[str] = None,
):
    """Debug dump: per-strike CE/PE OI (shares) of one snapshot + its baseline.

    Use it to compare a stock line by line with Sensibull / NSE. `at` = HH:MM
    (default: latest snapshot of the day).
    """
    sym = symbol.upper()
    trade_date, rows = await _rows_for(sym, _parse_date(date), [])
    if not rows:
        raise HTTPException(404, detail="No stored snapshots")
    t_at = _parse_t(at, SESSION_CLOSE)
    row = [r for r in rows if _t(r) <= t_at][-1:] or rows[:1]
    row = row[0]
    # _rows_for() leaves blobs unloaded; this dump is all about them.
    await _hydrate(sym, trade_date, rows, [row["bucket"], rows[0]["bucket"]])
    baseline = await load_stock_option_oi_baseline(sym, before=trade_date)
    prev, source = resolve_baseline(baseline, rows)
    cur = parse_strikes(row["strikes"])
    keys = sorted(set(cur) | set(prev), key=float)
    return {
        "symbol": sym,
        "tradeDate": trade_date.isoformat(),
        "bucket": _iso(row["bucket"]),
        "expiry": row["expiry"].isoformat() if row.get("expiry") else None,
        "unit": "shares",
        "baselineSource": source,
        "totals": {"callOI": side_total(cur, "call"), "putOI": side_total(cur, "put")},
        "prevTotals": {"callOI": side_total(prev, "call"), "putOI": side_total(prev, "put")},
        "strikes": [
            {
                "strike": float(k),
                "ceOI": (cur.get(k) or [0, 0, 0, 0])[0], "peOI": (cur.get(k) or [0, 0, 0, 0])[1],
                "ceLTP": (cur.get(k) or [0, 0, 0, 0])[2], "peLTP": (cur.get(k) or [0, 0, 0, 0])[3],
                "cePrevOI": (prev.get(k) or [0, 0])[0], "pePrevOI": (prev.get(k) or [0, 0])[1],
            }
            for k in keys
        ],
    }
