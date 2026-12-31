"""Sectorial OI Analytics endpoints.

Endpoints:
  GET /api/sectorial-oi                       the enabled sectors (STOCK_OI_SECTORS): prev / cur / % / bias
  GET /api/sectorial-oi/detail?sector=IT      build-up / unwinding for one sector
  GET /api/sectorial-oi/intraday?sector=IT    net change per 3-min bucket
  GET /api/sectorial-oi/mapping               stock -> sector map actually used

Query: date=YYYY-MM-DD (IST), from=HH:MM, to=HH:MM (<= 15:45), expiries=YYYY-MM-DD,...

Source of truth: `stock_option_oi` (per stock, per strike, OI in SHARES, full
nearest-expiry chain). The same rows feed the Stock OI page, so a sector is
exactly the sum of its stocks.

Aggregation (sums of the stocks' own OI, never an average of stock %):
  OI is in SHARES, the same numbers the Stock OI page shows for each stock
  (Dec 2026: the earlier OI x spot "Rs notional" produced figures like
  "Rs 11,613 Cr" that matched nothing a trader could check):

      sector Put OI = sum_i PutOI_i
      sector Put%   = sum_i dPutOI_i / sum_i prevPutOI_i x 100

  dPutOI_i is per strike vs the previous close (app/engine/stock_oi_calc.py).
  Note: low-priced stocks carry more shares, so they weigh more in the sum.

Custom time range (from / to):
  dPutOI_i is the change INSIDE the range (the snapshot at or before `to` minus
  the one at or before `from`); the % base stays the previous close, exactly as
  on the Stock OI page. Every stock of the sector counts in both, forward-filled
  from its own latest snapshot: the all-stocks sweep stamps each stock at the
  minute its quotes arrived, so a short range (Last 5 / 10 / 15 mins) holds a row
  for only some of them, and a stock with no new row simply did not move. The
  sector price change is measured over the same range, so the bias compares like
  with like.

Only the sectors in STOCK_OI_SECTORS are collected and returned: one Angel
account cannot refresh the full chain of every F&O stock in time.

Bias (Long / Short / Neutral), see `sector_oi_calc.classify_bias`:
  OI alone is ambiguous, so the sector's price move (OI-notional-weighted spot
  % change vs previous close) must agree:
      LONG  : putPct - callPct >= +1.0 pp  AND  price >= +0.15 %
      SHORT : putPct - callPct <= -1.0 pp  AND  price <= -0.15 %
      otherwise NEUTRAL (mixed / weak signal)

Previously the page summed option PREMIUM value (oi x lot x ltp). On a falling
day put premiums rise, so put "OI" rose with no new positions -> most sectors
showed "Long (Put +)" on a bearish day. That is gone.
"""
from __future__ import annotations

import asyncio
import time as _clock
from datetime import date as _date, datetime, time as _time, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request

from app.core.config import get_settings
from app.core.timeframes import session_day
from app.db.repository import (
    load_stock_option_oi_all,
    load_stock_option_oi_baselines,
    load_stock_option_oi_blobs,
)
from app.engine.sector_oi_calc import SECTORS, build_metrics, intraday_points, strike_rows_needed
from app.engine.stock_oi_calc import SESSION_CLOSE, SESSION_OPEN
from app.services import stock_oi_backfill
from app.services.sectorial_oi_service import STOCK_SECTOR_MAP, enabled_sectors
from app.services.stock_oi_ingest import has_hole

router = APIRouter(prefix="/api/sectorial-oi", tags=["Sectorial OI Analytics"])

IST = timezone(timedelta(hours=5, minutes=30))


def _parse_params(
    date_str: Optional[str],
    from_str: Optional[str],
    to_str: Optional[str],
    expiries_str: Optional[str],
) -> tuple[_date, _time, _time, list[_date]]:
    try:
        # without a date, or on one without trading: the last session
        d = session_day(asked=_date.fromisoformat(date_str) if date_str else None)
    except ValueError:
        raise HTTPException(400, detail={"message": f"Invalid date '{date_str}', expected YYYY-MM-DD"})

    def parse_t(val: str, name: str) -> _time:
        try:
            return _time.fromisoformat(val)
        except ValueError:
            raise HTTPException(400, detail={"message": f"Invalid {name} '{val}', expected HH:MM"})

    t_from = parse_t(from_str, "from") if from_str else SESSION_OPEN
    t_to = min(parse_t(to_str, "to") if to_str else SESSION_CLOSE, SESSION_CLOSE)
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


# One visit to the page asks for the sector list, then the selected sector's
# detail and its intraday series, and the page re-polls while it is open. Each
# of those used to load the WHOLE day for every stock and rebuild every sector
# from scratch, so three full-day copies were alive at once; on the 512 MB
# instance that ran the process out of memory mid-request and the browser, left
# without a response, showed "Could not load sector OI. Network Error."
#
# The build depends only on the query (date, range, expiries), so the three
# calls share one. The lock matters as much as the cache: the three requests
# arrive together, and without it all three would miss and all three would
# load. It also keeps two different ranges from building at the same time,
# which is what the memory limit cannot take.
_METRICS_CACHE: dict[tuple, tuple[float, Optional[dict]]] = {}
_METRICS_LOCK = asyncio.Lock()
_METRICS_CACHE_MAX = 2  # a full day is tens of MB; never hold more than a couple


def _metrics_ttl() -> float:
    # A bucket is only written every few minutes, so a few seconds of sharing
    # costs no freshness. Reuses the live-OI TTL the rest of the app uses.
    return max(5.0, float(get_settings().oi_bucket_live_ttl))


def _cache_get(key: tuple) -> tuple[bool, Optional[dict]]:
    hit = _METRICS_CACHE.get(key)
    if hit and hit[0] > _clock.monotonic():
        return True, hit[1]
    _METRICS_CACHE.pop(key, None)
    return False, None


def _cache_put(key: tuple, value: Optional[dict]) -> None:
    now = _clock.monotonic()
    for k, (expires, _v) in list(_METRICS_CACHE.items()):
        if expires <= now:
            _METRICS_CACHE.pop(k, None)
    while len(_METRICS_CACHE) >= _METRICS_CACHE_MAX:
        _METRICS_CACHE.pop(next(iter(_METRICS_CACHE)))
    _METRICS_CACHE[key] = (now + _metrics_ttl(), value)


async def _metrics(d: _date, t_from: _time, t_to: _time, expiries: list[_date]) -> Optional[dict]:
    key = (d, t_from, t_to, tuple(sorted(expiries)))
    found, cached = _cache_get(key)
    if found:
        return cached
    async with _METRICS_LOCK:
        found, cached = _cache_get(key)  # another request may have built it while we waited
        if found:
            return cached
        rows = await load_stock_option_oi_all(d, expiries)
        if not rows:
            _cache_put(key, None)
            return None
        bases = await load_stock_option_oi_baselines(expiries, before=d)
        # Blobs only for the rows the build reads, and the build itself off the
        # event loop, so /api/health and every other page keep answering.
        await load_stock_option_oi_blobs(strike_rows_needed(rows, t_from, t_to, STOCK_SECTOR_MAP))
        m = await asyncio.to_thread(build_metrics, rows, bases, t_from, t_to, STOCK_SECTOR_MAP)
        _cache_put(key, m)
        return m


def _as_of(m: Optional[dict], key: str = "as_of") -> Optional[str]:
    """`as_of`: the snapshot the numbers come from. `latest`: the newest one stored that day."""
    return m[key].astimezone(IST).isoformat() if m and m.get(key) else None


@router.get("")
async def get_sectorial_oi(
    request: Request,
    date: Optional[str] = None,
    from_time: Optional[str] = Query(None, alias="from"),
    to: Optional[str] = None,
    expiries: Optional[str] = None,
):
    """The enabled sectors (STOCK_OI_SECTORS). OI values are in shares."""
    d, t_from, t_to, exp_list = _parse_params(date, from_time, to, expiries)
    m = await _metrics(d, t_from, t_to, exp_list)
    if not m:
        return []
    as_of, latest = _as_of(m), _as_of(m, "latest")
    out = []
    for s in enabled_sectors():
        S = m["sectors"][s]
        out.append({
            "sector": s,
            "putPrev": round(S["putPrev"], 2),
            "putCur": round(S["putCur"], 2),
            "callPrev": round(S["callPrev"], 2),
            "callCur": round(S["callCur"], 2),
            "putPct": S["putPct"],
            "callPct": S["callPct"],
            "priceChgPct": S["priceChgPct"],
            "bias": S["bias"],
            "stocks": S["stocks"],
            "baselineFallback": S["baselineFallback"],
            "unit": "shares",
            "asOf": as_of,
            # Independent of from / to: the page's timeline ends here. (It used asOf, which
            # follows `to`, so moving the end back once locked everything after it.)
            "latestAt": latest,
        })
    return out


@router.get("/detail")
async def get_sectorial_oi_detail(
    request: Request,
    sector: str = Query(...),
    date: Optional[str] = None,
    from_time: Optional[str] = Query(None, alias="from"),
    to: Optional[str] = None,
    expiries: Optional[str] = None,
):
    """Build-up / unwinding for one sector (per strike, per stock, then summed)."""
    if sector not in enabled_sectors():
        raise HTTPException(400, detail={"message": f"Sector '{sector}' is not collected. Enabled: {enabled_sectors()}"})
    d, t_from, t_to, exp_list = _parse_params(date, from_time, to, expiries)
    m = await _metrics(d, t_from, t_to, exp_list)
    if not m:
        return {}
    S = m["sectors"][sector]
    return {
        "sector": sector,
        "putPrev": round(S["putPrev"], 2),
        "putBuildup": round(S["putBuildup"], 2),
        "putUnwinding": round(S["putUnwinding"], 2),
        "callPrev": round(S["callPrev"], 2),
        "callBuildup": round(S["callBuildup"], 2),
        "callUnwinding": round(S["callUnwinding"], 2),
        "priceChgPct": S["priceChgPct"],
        "bias": S["bias"],
        "stocks": S["stocks"],
        "unit": "shares",
        "asOf": _as_of(m),
    }


def _fill_gaps(m: dict, sector: str) -> None:
    """Queue the stocks of an opened sector that had no reading for a quarter of an hour:
    until they are filled from the exchange's history, the sector's line jumps when they come in.
    Only one sector or so at a time: the rest waits for the evening (stock_oi_backfill.schedule_day)."""
    if stock_oi_backfill.pending() >= 15:
        return
    for sym, s in m["series"].get(sector, {}).items():
        have = {(t := b.astimezone(IST)).hour * 60 + t.minute for b, _c, _p in s["pts"]}
        if have and has_hole(have, max(have), 15):
            stock_oi_backfill.schedule(sym, stock_oi_backfill.GRID)


@router.get("/intraday")
async def get_sectorial_oi_intraday(
    request: Request,
    sector: str = Query(...),
    date: Optional[str] = None,
    from_time: Optional[str] = Query(None, alias="from"),
    to: Optional[str] = None,
    expiries: Optional[str] = None,
):
    """Net OI change on a SECTOR_OI_CHART_STEP_MINUTES grid from the range start;
    each stock is forward-filled from its latest stored row (stocks are stamped
    at the minute their quotes arrived, so they do not share one bucket). The
    last point equals detail's build-up + unwinding."""
    if sector not in enabled_sectors():
        raise HTTPException(400, detail={"message": f"Sector '{sector}' is not collected. Enabled: {enabled_sectors()}"})
    d, t_from, t_to, exp_list = _parse_params(date, from_time, to, expiries)
    m = await _metrics(d, t_from, t_to, exp_list)
    if not m:
        return {"sector": sector, "points": [], "asOf": None}
    if t_from <= SESSION_OPEN and d == datetime.now(IST).date():
        _fill_gaps(m, sector)
    return {
        "sector": sector,
        "points": intraday_points(m, sector, d, t_from, t_to, get_settings().sector_oi_chart_step_minutes),
        "asOf": _as_of(m),
    }


@router.get("/mapping")
async def get_sector_mapping(request: Request):
    """The stock -> sector map every sector figure is built from."""
    by_sector: dict[str, list[str]] = {s: [] for s in SECTORS}
    for sym, sec in sorted(STOCK_SECTOR_MAP.items()):
        if sec in by_sector:
            by_sector[sec].append(sym)
    return {
        "sectors": by_sector,
        "count": sum(len(v) for v in by_sector.values()),
        "enabled": enabled_sectors(),
    }
