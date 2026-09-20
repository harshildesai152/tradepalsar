"""REST routes serving the engine's cached state.

Endpoints mirror the docs' API surface across all four parts:
  Part 1: GET /market-direction, /sectors/ranking, /sector/{sector}/stocks
  Part 2: GET /sp/sector/{sector}, /sp/overall, /sp/overall/{tab}
  Part 3: GET /breakout-filter
  Part 4: GET /cz, /cz/sector/{sector}, /cz/{symbol}
Plus an admin trigger to run any pipeline step on demand (useful for replay).
"""

from __future__ import annotations

import logging
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import select

from app.api.payloads import (
    build_cz_payload,
    build_oi_payload,
    build_stocks_payload,
    sector_id,
)
from app.core.timeframes import (
    OI_ALLOWED_INTERVALS,
    OI_BUCKET_MINUTES,
    floor_to_bucket,
)
from app.data.angel_one import OPT_UNDERLYING
from app.db.models import BreakoutEvent, CZEventRow, IndexOISummary5m, SectorScopeSnapshot
from app.db.session import get_sessionmaker
from app.models.domain import StockCategory

_IST = ZoneInfo("Asia/Kolkata")


def _indian_number(n: float) -> str:
    """Format a number in Indian style: 1,98,45,125."""
    s = str(int(n))
    if len(s) <= 3:
        return s
    result = s[-3:]
    s = s[:-3]
    while s:
        result = s[-2:] + "," + result
        s = s[:-2]
    return result


# Auth-gated data router: mounted with a get_current_user dependency in main.py,
# so EVERY route here requires a valid access token.
router = APIRouter()


def _orch(request: Request):
    return request.app.state.orchestrator


@router.get("/stocks", tags=["Stocks"])
async def all_stocks(request: Request, sector: str | None = None):
    """All tracked F&O stocks with live data, SP values, and frontend fields.

    Each row includes: symbol, name, sector, sector_id, is_nifty, is_liquid,
    category, last_price, pct_change, ltp, chg, sp, sector_rank,
    breakout_time, breakdown_time, m5, m10, m15, m30, m60.
    """
    orch = _orch(request)
    payload = await build_stocks_payload(orch, sector=sector)
    if payload["sector"] and not payload["stocks"]:
        raise HTTPException(404, f"No stocks for sector '{sector}'")
    return payload


@router.get("/oi-analytics", tags=["OI Analytics"])
async def oi_analytics_list(request: Request):
    """List indices that have options OI analytics available."""
    orch = _orch(request)
    return {
        "available": list(orch.state.oi_analytics.keys()),
        "updated_at": orch.state.oi_updated_at,
    }


@router.get("/oi-analytics/expiries", tags=["OI Analytics"])
async def oi_analytics_expiries(request: Request):
    """Return ALL tradable expiries for the NEXT TWO MONTHS that have expiries per index from Angel One's instrument master.

    Returns: { "NIFTY 50": ["01SEP2026", "08SEP2026", "15SEP2026", "22SEP2026", "29SEP2026", "06OCT2026", ...], ... }
    Use this to populate the frontend expiry dropdown with REAL tradable expiries
    instead of calculated weekly guesses. Returns all expiries in the next two months
    that have available expiries (skipping months with no expiries).
    """
    orch = _orch(request)
    source = request.app.state.data_source

    # Get all available expiries per index from the scrip master
    expiries_map = {}

    # Ensure option index is loaded (this populates _opt_chains with nearest expiry)
    if not hasattr(source, "_opt_chains") or not source._opt_chains:
        if hasattr(source, "_ensure_option_index"):
            await source._ensure_option_index()

    # Also fetch from scrip master directly to get ALL expiries (not just nearest)
    if hasattr(source, "_get_scrip_master"):
        from datetime import datetime
        scrips = await source._get_scrip_master()

        def ek(exp: str):
            try:
                return datetime.strptime(exp.upper(), "%d%b%Y")
            except ValueError:
                return datetime.max

        today = datetime.now().date()

        # Group by index underlying and exchange
        for index, (underlying, exchange) in source._OPT_UNDERLYING.items():
            opts = [
                s for s in scrips
                if s.get("exch_seg") == exchange
                and s.get("instrumenttype") == "OPTIDX"
                and s.get("name") == underlying
            ]
            if not opts:
                continue

            # Get unique expiries, sort by date, filter to future expiries only
            unique_expiries = sorted({o.get("expiry", "") for o in opts if o.get("expiry")}, key=ek)
            future_expiries = [e for e in unique_expiries if ek(e).date() >= today]

            # Group expiries by (year, month) and take the first TWO months that have expiries
            from collections import defaultdict
            exp_by_month = defaultdict(list)
            for exp in future_expiries:
                exp_date = ek(exp).date()
                exp_by_month[(exp_date.year, exp_date.month)].append(exp)

            # Sort months chronologically and take first two
            sorted_months = sorted(exp_by_month.keys())
            filtered = []
            for ym in sorted_months[:2]:
                filtered.extend(exp_by_month[ym])

            if filtered:
                expiries_map[index] = filtered

    # Fallback to _opt_chains if scrip master fetch failed
    if not expiries_map and hasattr(source, "_opt_chains") and source._opt_chains:
        for index, chain in source._opt_chains.items():
            if chain.get("expiry"):
                expiries_map[index] = [chain["expiry"]]

    return {"expiries": expiries_map, "updated_at": orch.state.oi_updated_at}


@router.get("/oi-analytics/{index}", tags=["OI Analytics"])
async def oi_analytics(index: str, request: Request, view: str | None = None):
    """Options OI analytics for an index: PCR, Max Pain, ATM, totals, and the
    strike-wise Call/Put OI chain, plus the intraday OI build-up series.

    `index` is case-insensitive with '-' for spaces: nifty-50, bank-nifty, etc.
    `?view=ltp|pcr|maxpain|volume` adds a 30-min time series under `series`.
    """
    orch = _orch(request)
    key = index.upper().replace("-", " ")
    data = orch.state.oi_analytics.get(key)
    if data is None:
        # No live analytics (replay / pre-open / fresh restart): fall back to the
        # last stored snapshot so the page shows the previous trading day.
        from app.db.repository import latest_index_oi_snapshot

        data = await latest_index_oi_snapshot(key)
    if data is None:
        supported = sorted(OPT_UNDERLYING.keys())
        raise HTTPException(
            404,
            f"No OI analytics for '{index}'. This index has no tradable options "
            f"(or its chain has not loaded yet). Supported: {supported}",
        )

    # Normalise the in-memory analytics dict to the field names the frontend
    # expects, adding defaults for any fields that were not yet computed.
    total_call = data.get("total_call_oi", 0.0)
    total_put = data.get("total_put_oi", 0.0)
    total_oi_val = total_call + total_put

    # Normalise strike rows to the expected shape.
    raw_strikes = data.get("strikes", [])
    norm_strikes = []
    for s in raw_strikes:
        if isinstance(s, dict):
            norm_strikes.append(
                {
                    "strike": s.get("strike", 0.0),
                    "call_oi": int(s.get("call_oi", 0)),
                    "put_oi": int(s.get("put_oi", 0)),
                    "call_oi_chg": int(s.get("call_oi_change", 0)),
                    "put_oi_chg": int(s.get("put_oi_change", 0)),
                    "call_time": None,
                    "put_time": None,
                }
            )

    response: dict = {
        **data,
        # guaranteed fields with friendly names
        "total_oi": _indian_number(total_oi_val),
        "pcr": data.get("pcr_oi", 0.0),
        "max_pain": data.get("max_pain", 0.0),
        "iv": data.get("iv", 0.0),
        "oi_change_pct": round(
            (data.get("total_call_oi_change", 0) + data.get("total_put_oi_change", 0))
            / max(total_oi_val, 1)
            * 100,
            2,
        ),
        "strikes": norm_strikes,
        "buildup": orch.state.oi_buildup.get(key, []),
        "updated_at": orch.state.oi_updated_at,
    }

    # Optional time-series for chart tabs.
    if view in ("ltp", "pcr", "maxpain", "volume"):
        response["view"] = view
        response["series"] = await _build_oi_series(key, view)

    return response


# 30-min timestep labels for the full trading day.
_TIMESTEPS = [
    "09:15",
    "09:45",
    "10:15",
    "10:45",
    "11:15",
    "11:45",
    "12:15",
    "12:45",
    "13:15",
    "13:45",
    "14:15",
    "14:45",
    "15:15",
]


async def _build_oi_series(index_name: str, view: str) -> list[dict]:
    """Aggregate 3-min IndexOISummary5m rows into 30-min buckets for today."""
    today = datetime.now(_IST).date()
    try:
        sm = get_sessionmaker()
        async with sm() as db:
            rows = (
                (
                    await db.execute(
                        select(IndexOISummary5m)
                        .where(
                            IndexOISummary5m.index_name == index_name,
                            IndexOISummary5m.trade_date == today,
                        )
                        .order_by(IndexOISummary5m.bucket)
                    )
                )
                .scalars()
                .all()
            )
    except Exception:
        return []

    if not rows:
        return []

    # Group by 30-min slot: slot index = (minutes_since_915) // 30
    def _slot(bucket: datetime) -> int:
        t = bucket.astimezone(_IST).time()
        mins = (t.hour * 60 + t.minute) - (9 * 60 + 15)
        return max(0, min(12, mins // 30))

    # Keep only the last row per slot.
    slot_row: dict[int, IndexOISummary5m] = {}
    for r in rows:
        slot_row[_slot(r.bucket)] = r

    series = []
    for i, label in enumerate(_TIMESTEPS):
        r = slot_row.get(i)
        if r is None:
            continue
        if view == "ltp":
            value = r.spot
        elif view == "pcr":
            value = r.pcr_oi
        elif view == "maxpain":
            value = r.max_pain
        else:  # volume
            value = r.total_call_oi + r.total_put_oi
        series.append({"time": label, "value": round(value, 2)})
    return series


@router.get("/oi-analytics/buckets/count", tags=["OI Analytics"])
async def oi_analytics_buckets_count(
    date: str | None = Query(None),
    index: str | None = Query(None),
    expiry: str | None = Query(None),
    format: str | None = Query("full", description="full=spec response; grid=126-slot grid only"),
):
    """Count stored 3-min OI buckets per (index, expiry) for a trading day.

    Works live via curl/Postman (JWT required; router is auth-gated in main.py).
    Not cached — counts must be live during testing.
    """
    from datetime import date as _date
    from app.db.repository import count_index_oi_buckets

    td = None
    if date is not None:
        try:
            td = _date.fromisoformat(date)
        except ValueError:
            raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")
    # Normalize index query param (case-insensitive, '-' → space handled by repo).
    if format == "grid":
        from app.db.repository import count_index_oi_buckets_grid
        return await count_index_oi_buckets_grid(trade_date=td, index_name=index, expiry=expiry)
    return await count_index_oi_buckets(trade_date=td, index_name=index, expiry=expiry)


@router.get("/oi-analytics/{index}/history", tags=["OI Analytics"])
async def oi_analytics_history(
    index: str,
    request: Request,
    date: str | None = None,
    from_: str | None = Query(None, alias="from"),
    to: str | None = None,
    strikes: bool = False,
    expiry: str | None = None,
    expiries: str | None = None,  # comma-separated list for multi-expiry
    interval: int = OI_BUCKET_MINUTES,
):
    """Stored intraday option-chain OI history for an index.

    Data is STORED at `OI_BUCKET_MINUTES` (5-min) resolution and folded up to
    `interval` on read. 5 is the storage atom because it divides evenly into
    every coarser view the UI offers (15/30/60); the old 3-min buckets could not
    produce a 5- or 15-minute chart at all.

    Unlike the live `/oi-analytics/{index}` (latest snapshot only), this serves
    the persisted time series so the frontend can plot OI / PCR / Max Pain over
    time and zoom to any window the user selects:
      * `summary` -- one point per bucket (PCR, Max Pain, totals, spot)
      * `strikes` -- one row per (3-min bucket, strike): Call/Put OI, LTP, volume

    `index` is case-insensitive with '-' for spaces (e.g. `nifty-50`, `bank-nifty`,
    `sensex`, `midcpnifty`).

    Query params (all optional):
      * `date` -- IST trading day `YYYY-MM-DD`. Omit for today; if today has no
        data yet (weekend/holiday/pre-open) it auto-falls back to the most recent
        traded day that DOES have data.
      * `from` / `to` -- IST wall-clock `HH:MM` window bounds (e.g. from=09:50 &
        to=13:30). Only 3-min buckets inside [from, to] are returned. Omit both
        for the whole day.
      * `expiry` -- single expiry filter (e.g. `25AUG2026`).
      * `expiries` -- comma-separated list of expiries for multi-expiry view (e.g. `25AUG2026,01SEP2026`).

    Retained for the last 3 trading days only.
    """
    from datetime import date as _date
    from datetime import time as _time

    from app.db.repository import load_index_oi_history

    key = index.upper().replace("-", " ")

    # Reject intervals we cannot fold cleanly. Anything not a multiple of the
    # storage bucket would produce ragged windows (e.g. a 7-min ask straddling
    # 5-min rows), so fail loudly instead of returning subtly wrong buckets.
    if interval not in OI_ALLOWED_INTERVALS:
        raise HTTPException(
            400,
            f"Invalid interval '{interval}'. Allowed: "
            f"{', '.join(str(i) for i in OI_ALLOWED_INTERVALS)}.",
        )

    trade_date = None
    if date:
        try:
            trade_date = _date.fromisoformat(date)
        except ValueError:
            raise HTTPException(400, f"Invalid date '{date}', expected YYYY-MM-DD")

    def _parse_hhmm(val: str | None, label: str):
        if not val:
            return None
        try:
            return _time.fromisoformat(val)  # accepts HH:MM and HH:MM:SS
        except ValueError:
            raise HTTPException(400, f"Invalid {label} '{val}', expected HH:MM")

    from_time = _parse_hhmm(from_, "from")
    to_time = _parse_hhmm(to, "to")
    if from_time and to_time and from_time > to_time:
        raise HTTPException(400, "'from' must be earlier than or equal to 'to'.")

    # Support both single `expiry` and multi `expiries` (comma-separated)
    expiry_list = None
    if expiries:
        expiry_list = [e.strip().upper() for e in expiries.split(",") if e.strip()]
    elif expiry:
        expiry_list = [expiry.strip().upper()]

    # Redis cache: the history payload is index-scoped (not user-scoped), so one
    # entry serves every user. On a hit we skip BOTH the DB read and the (slow)
    # Angel live-fetch fallback entirely. With the background collector (#5) the
    # requested expiries are normally already persisted, so the cache is a second,
    # independent speed layer -- and while the collector is still catching up on a
    # far expiry, repeat reads come from Redis instead of re-fetching from Angel.
    # Optional + graceful: an empty REDIS_URL or a Redis outage falls through to
    # compute (see app.db.cache).
    now_ist = datetime.now(_IST)
    is_today = trade_date is None or trade_date == now_ist.date()
    cur_bucket_dt = floor_to_bucket(now_ist, interval)
    cur_bucket_str = cur_bucket_dt.strftime("%H:%M")

    # Redis cache: the history payload is index-scoped (not user-scoped), so one
    # entry serves every user. On a hit we skip BOTH the DB read and the (slow)
    # Angel live-fetch fallback entirely.
    from app.db.cache import get_oi_history, set_oi_history, oi_history_cache_active as _cache_active

    _exp_key = ",".join(sorted(expiry_list)) if expiry_list else ""
    _b_key = cur_bucket_str if is_today else ""
    cache_key = (
        f"oi_history:{key}:{trade_date or ''}:{_b_key}:"
        f"{from_time.strftime('%H:%M') if from_time else ''}:"
        f"{to_time.strftime('%H:%M') if to_time else ''}:"
        f"strikes={1 if strikes else 0}:{_exp_key}:i{interval}"
    )

    cached = await get_oi_history(cache_key)
    if cached is not None and cached.get("summary"):
        res = cached
        res["cached"] = True
    else:
        if _cache_active():
            logging.getLogger(__name__).info(
                "oi_analytics_history Redis MISS %s -- computing (DB + Angel fallback)",
                cache_key,
            )

        # Backend protection: keep only expiries that actually belong to this index.
        if expiry_list:
            from app.engine.oi_backfill import get_valid_expiries, warm_valid_expiries

            valid = get_valid_expiries(key)
            if valid is None:
                warm_valid_expiries(request.app, key)
            else:
                kept = [e for e in expiry_list if e in valid]
                dropped = [e for e in expiry_list if e not in valid]
                if dropped:
                    logging.getLogger(__name__).warning(
                        "oi_analytics_history %s: dropped invalid expiries %s (valid: %s)",
                        key, dropped, sorted(valid),
                    )
                expiry_list = kept

        res = await load_index_oi_history(
            key, trade_date, from_time, to_time,
            include_strikes=strikes, expiries=expiry_list, interval=interval,
        )

    # Live bucket synthesis for today's active trading session:
    # Any 3-min bucket between min_time and max_time that hasn't been written to DB yet
    # is synthesized from live in-memory analytics / latest snapshot so requested time ranges (e.g. 09:15 to 09:24)
    # always return a complete time series.
    if is_today and now_ist.time() >= _time(9, 15):
        max_time = cur_bucket_dt.time()
        min_time = _time(9, 15)
        if from_time is not None and from_time > min_time:
            min_time = from_time
        if to_time is not None and to_time < max_time:
            max_time = to_time

        existing_buckets = {s.get("bucket") for s in res.get("summary", [])}
        missing_dts = []

        # Iterate all 3-minute slots in [min_time, max_time] for today
        cur_dt = datetime.combine(now_ist.date(), min_time).replace(tzinfo=_IST)
        end_dt = datetime.combine(now_ist.date(), max_time).replace(tzinfo=_IST)

        while cur_dt <= end_dt:
            if cur_dt.isoformat() not in existing_buckets:
                missing_dts.append(cur_dt)
            cur_dt += timedelta(minutes=interval)

        if missing_dts:
            res["synthesized"] = True
            orch = _orch(request)
            live_sources = []
            if expiry_list:
                for exp in expiry_list:
                    if f"{key}:{exp}" in orch.state.oi_analytics:
                        live_sources.append(orch.state.oi_analytics[f"{key}:{exp}"])
                    elif key in orch.state.oi_analytics and orch.state.oi_analytics[key].get("expiry") == exp:
                        live_sources.append(orch.state.oi_analytics[key])
                    else:
                        from app.db.repository import latest_index_oi_snapshot
                        snap = await latest_index_oi_snapshot(key, exp)
                        if snap:
                            live_sources.append(snap)
            else:
                if key in orch.state.oi_analytics:
                    live_sources.append(orch.state.oi_analytics[key])
                else:
                    from app.db.repository import latest_index_oi_snapshot
                    snap = await latest_index_oi_snapshot(key)
                    if snap:
                        live_sources.append(snap)

            summary_additions = []
            strike_additions = []

            for b_dt in missing_dts:
                b_iso = b_dt.isoformat()
                for live_data in live_sources:
                    if live_data and live_data.get("spot"):
                        summary_additions.append({
                            "bucket": b_iso,
                            "expiry": live_data.get("expiry"),
                            "spot": float(live_data.get("spot", 0) or 0),
                            "atm_strike": float(live_data.get("atm_strike", 0) or 0),
                            "total_call_oi": float(live_data.get("total_call_oi", 0) or 0),
                            "total_put_oi": float(live_data.get("total_put_oi", 0) or 0),
                            "total_call_oi_change": float(live_data.get("total_call_oi_change", 0) or 0),
                            "total_put_oi_change": float(live_data.get("total_put_oi_change", 0) or 0),
                            "pcr_oi": float(live_data.get("pcr_oi", 0) or 0),
                            "pcr_volume": float(live_data.get("pcr_volume", 0) or 0),
                            "max_pain": float(live_data.get("max_pain", 0) or 0),
                        })
                        if strikes:
                            for s in live_data.get("strikes", []) or []:
                                strike_additions.append({
                                    "bucket": b_iso,
                                    "expiry": live_data.get("expiry"),
                                    "strike": float(s.get("strike", 0) or 0),
                                    "call_oi": float(s.get("call_oi", 0) or 0),
                                    "put_oi": float(s.get("put_oi", 0) or 0),
                                    "call_oi_change": float(s.get("call_oi_change", 0) or 0),
                                    "put_oi_change": float(s.get("put_oi_change", 0) or 0),
                                    "call_ltp": float(s.get("call_ltp", 0) or 0),
                                    "put_ltp": float(s.get("put_ltp", 0) or 0),
                                    "call_volume": float(s.get("call_volume", 0) or 0),
                                    "put_volume": float(s.get("put_volume", 0) or 0),
                                })

            if summary_additions:
                res.setdefault("summary", []).extend(summary_additions)
                res["summary"].sort(key=lambda x: x.get("bucket", ""))
            if strike_additions:
                res.setdefault("strikes", []).extend(strike_additions)
                res["strikes"].sort(key=lambda x: (x.get("bucket", ""), x.get("strike", 0)))
            res["count"] = len(res.get("summary", []))

    # FAST + NON-BLOCKING: never fetch missing expiries from Angel inside the
    # HTTP request. That synchronous call is what caused the original 26-40s (and
    # the 12-15s regression) — Angel is slow, especially after market close. If a
    # requested expiry has no stored rows, return the available data NOW and let
    # the background collector (collect_full_oi_history) + backfill job fill the
    # DB during market hours, so the NEXT request (and Redis cache) serves it.
    if expiry_list:
        stored_exp_set = {s["expiry"] for s in res.get("summary", [])}
        missing = [e for e in expiry_list if e not in stored_exp_set]
        if missing:
            try:
                from app.engine.oi_backfill import enqueue_missing

                enqueue_missing(request.app, key, missing)
            except Exception:
                logging.getLogger(__name__).exception(
                    "oi_analytics_history: failed to enqueue OI backfill for %s missing %s",
                    key, missing,
                )
            # Clearly flag which requested expiries could not be served yet
            # (additive field; the frontend ignores unknown keys).
            res["missing_expiries"] = sorted(missing)
        res["expiries"] = expiry_list
        res["expiry"] = res["expiries"][0] if res["expiries"] else None
        res["count"] = len(res.get("summary", []))

    # Store the freshly-computed payload so repeat reads (any user) skip the DB
    # read and any live-fetch. NEVER cache an empty result — otherwise a request
    # that found no data (e.g. market closed, or a cold DB) caches the empty body
    # and keeps serving `count:0` even after a background job later fills the DB.
    # Only cache when there is something to show.
    try:
        from app.core.config import get_settings as _gcfg

        if res.get("summary") and not res.get("synthesized"):
            await set_oi_history(cache_key, res, _gcfg().oi_history_cache_ttl)
    except Exception:
        pass

    return res


# --- per-stock timed OI module ----------------------------------------------

# Fixed clock snapshots (IST HH:MM) captured every trading day.
_STOCK_OI_FIXED = [
    ("09:15", "9:15 AM"),
    ("09:30", "9:30 AM"),
    ("09:45", "9:45 AM"),
    ("10:15", "10:15 AM"),
    ("11:15", "11:15 AM (CZ OI)"),
    ("12:15", "12:15 PM"),
    ("13:15", "1:15 PM"),
    ("14:15", "2:15 PM"),
    ("15:30", "3:30 PM (Final)"),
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


@router.get("/stock-oi/{symbol}", tags=["OI Analytics"])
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

    baseline = await load_stock_option_oi_baseline(sym) or {"call_oi": 0.0, "put_oi": 0.0}

    # Resolve the row nearest at-or-before a target IST time (robust to a missed
    # minute); fall back to the earliest row of the day if none precede it.
    def _at(t: _time) -> dict | None:
        best = None
        for r in rows:
            if r["bucket"].astimezone(_IST).time() <= t:
                best = r
        if best is None and rows:
            best = rows[0]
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


@router.get("/stock-oi/{symbol}/minute", tags=["OI Analytics"])
async def stock_oi_minute(symbol: str, request: Request, date: str | None = None):
    """Minute-by-minute Call/Put OI for one F&O stock throughout the trading day.

    Returns every 1-minute OI snapshot from 9:15 to 15:30, plus the baseline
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

    baseline = await load_stock_option_oi_baseline(sym) or {"call_oi": 0.0, "put_oi": 0.0}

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


@router.get("/stock-oi/{symbol}/futures-history", tags=["OI Analytics"])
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


@router.get("/indices", tags=["Market"])
async def indices(request: Request):
    """Live index prices: NIFTY 50, BANK NIFTY, FIN NIFTY + sector indices.

    Each: { name, ltp, pct_change, sector }  (sector is null for broad indices).
    """
    orch = _orch(request)
    from datetime import datetime as _dt
    from app.core.timeframes import IST as _IST

    fetched = orch.indices_updated_at
    age = (_dt.now(_IST) - fetched).total_seconds() if fetched else None
    # Indices are fetched every 15s; >45s (3 missed cycles) means the fetch is
    # failing (throttle storm) and the board below is frozen -- flag it so the
    # frontend can dim it instead of showing stale prices as live.
    return {
        "count": len(orch.indices),
        "updated_at": orch.state.updated_at,
        "indices_updated_at": fetched,
        "indices_age_seconds": round(age, 1) if age is not None else None,
        "indices_stale": age is not None and age > 45,
        "indices": [{"name": name, **d} for name, d in orch.indices.items()],
    }


@router.get("/sectors", tags=["Market"])
async def list_sectors(request: Request):
    """The distinct sectors and how many F&O stocks each contains.

    Lets the frontend build sector tabs/menus without fetching all stocks first.
    """
    orch = _orch(request)
    counts: dict[str, int] = {}
    for inst in orch.instruments:
        counts[inst.sector] = counts.get(inst.sector, 0) + 1
    sectors = [{"sector": k, "stock_count": v} for k, v in sorted(counts.items())]
    return {"count": len(sectors), "sectors": sectors}


@router.get("/oi", tags=["OI"])
async def open_interest(request: Request, sector: str | None = None):
    """Per-stock OI buildup (futures OI change x price change).

    Optional `?sector=IT` filters to one sector. Each row:
      { symbol, sector, ltp, price_change, price_change_pct,
        oi, prev_oi, oi_change, oi_change_pct,
        buildup }   # LONG_BUILDUP | SHORT_BUILDUP | SHORT_COVERING |
                    #   LONG_UNWINDING | NEUTRAL
    """
    orch = _orch(request)
    payload = build_oi_payload(orch, sector=sector)
    if payload["sector"] and not payload["stocks"]:
        raise HTTPException(404, f"No OI data for sector '{sector}'")
    return payload


@router.get("/oi/sectors", tags=["OI"])
async def open_interest_sectors(request: Request):
    """Sector-aggregated OI buildup: total OI, OI change, bullish/bearish
    counts, and the dominant buildup per sector (ranked by total OI).
    """
    orch = _orch(request)
    return {
        "count": len(orch.state.sector_oi),
        "updated_at": orch.state.oi_updated_at,
        "sectors": [s.model_dump() for s in orch.state.sector_oi],
    }


@router.get("/dashboard", tags=["Market"])
async def dashboard_snapshot(request: Request):
    """One-shot snapshot of the whole dashboard.

    Convenience for the frontend: returns market direction, sector ranking,
    SP overall + tabs, breakout filter, and CZ in a single call so the screen
    can be painted without fanning out to five endpoints. All fields mirror the
    individual endpoints' shapes.
    """
    orch = _orch(request)
    _VISIBLE = {"ACTIVE", "BREAKOUT", "BREAKDOWN"}
    cz_rows = [
        e.model_dump()
        for events in orch.state.cz_events.values()
        for e in events
        if e.status.upper() in _VISIBLE
    ]
    cz_rows.sort(
        key=lambda e: (e["breakout_time"] is None, e.get("breakout_time") or e["formation_time"])
    )
    return {
        "updated_at": orch.state.updated_at,
        "market_direction": orch.state.market_direction.value,
        "indices": [
            {"name": name, "ltp": d.get("ltp") or 0.0, "pct_change": d.get("pct_change") or 0.0}
            for name, d in orch.indices.items()
        ],
        "sectors": [
            {"sector": s.sector, "strength": s.strength, "rank": s.rank}
            for s in orch.state.sector_strength
        ],
        "sp_finalized": orch.state.sp_finalized,
        "breakout_count": len(orch.state.breakout_filter),
        "cz": cz_rows,
    }


@router.get("/market-direction", tags=["Market"])
async def market_direction(request: Request):
    orch = _orch(request)
    return {
        "direction": orch.state.market_direction.value,
        "indices": orch.index_pct,
        "updated_at": orch.state.updated_at,
    }


@router.get("/sectors/ranking", tags=["Market"])
async def sectors_ranking(request: Request):
    orch = _orch(request)
    return {
        "direction": orch.state.market_direction.value,
        "sectors": [s.model_dump() for s in orch.state.sector_strength],
    }


@router.get("/sector/{sector}/stocks", tags=["Market"])
async def sector_stocks(sector: str, request: Request):
    orch = _orch(request)
    stocks = orch.state.sector_stocks.get(sector)
    if stocks is None:
        raise HTTPException(404, f"No data for sector '{sector}'")
    return {"sector": sector, "stocks": [s.model_dump() for s in stocks]}


@router.get("/sp/sector/{sector}", tags=["SP"])
async def sp_sector(sector: str, request: Request):
    orch = _orch(request)
    sectors = orch.state.sp_view.get("sectors", {})
    ranked = sectors.get(sector)
    if ranked is None:
        raise HTTPException(404, f"No SP data for sector '{sector}'")
    return {
        "sector": sector,
        "finalized": orch.state.sp_finalized,
        "active_timeframe": orch.state.sp_view.get("active_timeframe"),
        "stocks": [s.model_dump() for s in ranked],
    }


@router.get("/sp/overall", tags=["SP"])
async def sp_overall(request: Request):
    orch = _orch(request)
    view = orch.state.sp_view
    return {
        "finalized": orch.state.sp_finalized,
        "active_timeframe": view.get("active_timeframe"),
        "top30": [s.model_dump() for s in view.get("overall_top30", [])],
    }


@router.get("/sp/overall/{tab}", tags=["SP"])
async def sp_overall_tab(tab: str, request: Request):
    orch = _orch(request)
    try:
        category = StockCategory(tab.upper().replace("-", "_"))
    except ValueError:
        raise HTTPException(400, "tab must be NIFTY, NON_NIFTY, or NON_NIFTY_LIQUID")
    tabs = orch.state.sp_view.get("tabs", {})
    return {
        "tab": category.value,
        "stocks": [s.model_dump() for s in tabs.get(category.value, [])],
    }


@router.get("/sp/sectors", tags=["SP"])
async def sp_sectors(request: Request):
    """Every sector's SP ranking in one call (avoids N per-sector round-trips).

    Powers the all-sectors master table. `sectors` maps each sector to its
    ranked StockSP list; `sector_strength` carries each sector's directional
    strength for group ordering/headers. Defined before /sp/{symbol} so that
    catch-all never captures "sectors" as a symbol.
    """
    orch = _orch(request)
    view = orch.state.sp_view
    return {
        "finalized": orch.state.sp_finalized,
        "active_timeframe": view.get("active_timeframe"),
        "sectors": {
            sector: [s.model_dump() for s in ranked]
            for sector, ranked in view.get("sectors", {}).items()
        },
        "sector_strength": [
            {"sector": s.sector, "strength": round(s.strength, 2)}
            for s in orch.state.sector_strength
        ],
    }


@router.get("/sp/{symbol}", tags=["SP"])
async def sp_symbol(symbol: str, request: Request):
    """Full SP detail for a single stock symbol.

    Returns all timeframe SP values (5M / 10M / 15M / 30M / 1H), bias, sector
    rank, live price, and session context in one call.
    """
    symbol = symbol.upper()
    orch = _orch(request)

    # Walk all sector lists to find the stock's StockSP entry.
    stock_sp = None
    for ranked in orch.state.sp_view.get("sectors", {}).values():
        for s in ranked:
            if s.symbol == symbol:
                stock_sp = s
                break
        if stock_sp is not None:
            break

    if stock_sp is None:
        # Symbol tracked but SP not yet computed (pre-09:20), return skeleton.
        inst = next((i for i in orch.instruments if i.symbol == symbol), None)
        if inst is None:
            raise HTTPException(404, f"Symbol '{symbol}' not found")
        return {
            "symbol": symbol,
            "name": inst.name,
            "sector": inst.sector,
            "sector_id": sector_id(inst.sector),
            "category": "NIFTY"
            if inst.is_nifty
            else ("NON_NIFTY_LIQUID" if inst.is_liquid else "NON_NIFTY"),
            "sp": {},
            "bias": None,
            "rank": None,
            "last_price": orch.last_prices.get(symbol, 0.0),
            "pct_change": round(orch.pct_changes.get(symbol, 0.0), 2),
            "finalized": orch.state.sp_finalized,
            "active_timeframe": orch.state.sp_view.get("active_timeframe"),
            "updated_at": orch.state.updated_at,
        }

    inst = next((i for i in orch.instruments if i.symbol == symbol), None)
    return {
        "symbol": symbol,
        "name": inst.name if inst else symbol,
        "sector": stock_sp.sector,
        "sector_id": sector_id(stock_sp.sector),
        "category": stock_sp.category.value,
        "sp": stock_sp.sp,  # {"5M": 97.0, "10M": 88.0, "15M": 82.0, "30M": 75.0, "1H": 71.0}
        "bias": stock_sp.bias,  # "bullish" | "bearish"
        "rank": stock_sp.rank,
        "last_price": orch.last_prices.get(symbol, stock_sp.last_price),
        "pct_change": round(orch.pct_changes.get(symbol, stock_sp.pct_change), 2),
        "finalized": orch.state.sp_finalized,
        "active_timeframe": orch.state.sp_view.get("active_timeframe"),
        "updated_at": orch.state.updated_at,
    }


@router.get("/breakout-filter", tags=["Breakout"])
async def breakout_filter(request: Request):
    orch = _orch(request)
    return {"breakouts": [e.model_dump() for e in orch.state.breakout_filter]}


@router.get("/cz", tags=["CZ"])
async def cz_overall(
    request: Request,
    sector: str | None = None,
    cz: str | None = None,
    status: str | None = None,
    category: str | None = None,
):
    """All CZ events with optional filters (all combinable):

    * `sector`   — comma-separated sectors, e.g. `?sector=METAL` or `?sector=IT,METAL`
                   (case-insensitive)
    * `cz`       — comma-separated CZ numbers, e.g. `?cz=1` or `?cz=1,2`
    * `status`   — comma-separated statuses: FORMING, ACTIVE, BREAKOUT, BREAKDOWN, EXPIRED
                   e.g. `?status=BREAKOUT,BREAKDOWN` (the BO/BD buttons)
    * `category` — NIFTY, NON_NIFTY, or NON_NIFTY_LIQUID (the category pill filters)
    """
    orch = _orch(request)

    want_sector = {s.strip().upper() for s in sector.split(",") if s.strip()} if sector else None
    want_cz = {int(n.strip()) for n in cz.split(",") if n.strip().isdigit()} if cz else None
    want_status = {s.strip().upper() for s in status.split(",") if s.strip()} if status else None
    want_cat = category.upper().replace("-", "_") if category else None

    out = []
    for row in await build_cz_payload(orch):
        if want_sector and row["sector"].upper() not in want_sector:
            continue
        if want_cz and row["cz_number"] not in want_cz:
            continue
        if want_status and row["status"].upper() not in want_status:
            continue
        if want_cat and row["category"] != want_cat:
            continue
        out.append(row)

    return {
        "filters": {
            "sector": sorted(want_sector) if want_sector else None,
            "cz": sorted(want_cz) if want_cz else None,
            "status": sorted(want_status) if want_status else None,
            "category": want_cat,
        },
        "count": len(out),
        "cz": out,
    }


@router.get("/cz/counts", tags=["CZ"])
async def cz_counts(request: Request):
    """Badge counts for all CZ filter dimensions — one call to paint all pills.

    Returns:
      * `by_cz`      — {1: N, 2: N, 3: N, ...} counts per CZ number
      * `by_status`  — {BREAKOUT: N, BREAKDOWN: N, ACTIVE: N, FORMING: N, ...}
      * `by_sector`  — {METAL: N, IT: N, ...} counts per sector
      * `by_category`— {NIFTY: N, NON_NIFTY: N, NON_NIFTY_LIQUID: N}
      * `total`      — total CZ event count
    """
    orch = _orch(request)

    sym_cat: dict[str, str] = {}
    for inst in orch.instruments:
        if inst.is_nifty:
            sym_cat[inst.symbol] = "NIFTY"
        elif inst.is_liquid:
            sym_cat[inst.symbol] = "NON_NIFTY_LIQUID"
        else:
            sym_cat[inst.symbol] = "NON_NIFTY"

    by_cz: dict[int, int] = {}
    by_status: dict[str, int] = {}
    by_sector: dict[str, int] = {}
    by_category: dict[str, int] = {}
    total = 0

    for events in orch.state.cz_events.values():
        for e in events:
            total += 1
            by_cz[e.cz_number] = by_cz.get(e.cz_number, 0) + 1
            by_status[e.status] = by_status.get(e.status, 0) + 1
            by_sector[e.sector] = by_sector.get(e.sector, 0) + 1
            cat = sym_cat.get(e.symbol, "NON_NIFTY")
            by_category[cat] = by_category.get(cat, 0) + 1

    return {
        "total": total,
        "by_cz": by_cz,
        "by_status": by_status,
        "by_sector": by_sector,
        "by_category": by_category,
        "updated_at": orch.state.updated_at,
    }


@router.get("/cz/sector/{sector}", tags=["CZ"])
async def cz_sector(sector: str, request: Request):
    orch = _orch(request)
    out = []
    for events in orch.state.cz_events.values():
        out.extend(e.model_dump() for e in events if e.sector == sector)
    return {"sector": sector, "cz": out}


@router.get("/cz/{symbol}", tags=["CZ"])
async def cz_symbol(symbol: str, request: Request):
    orch = _orch(request)
    events = orch.state.cz_events.get(symbol.upper())
    if events is None:
        raise HTTPException(404, f"No CZ data for {symbol}")
    return {"symbol": symbol.upper(), "cz": [e.model_dump() for e in events]}


@router.get("/sector-strength", tags=["Market"])
async def weighted_sector_strength(
    request: Request,
    start_time: str = "09:50",
    end_time: str | None = None,
    date: str | None = None,
):
    """Weighted sector strength over a configurable intraday window.

    Uses free-float market-cap weights (static) so large-caps dominate the
    sector score the way they do in real NSE sectoral indices.

    Query params:
      * start_time -- IST HH:MM, default 09:50
      * end_time   -- IST HH:MM, default current time
      * date       -- YYYY-MM-DD, default today

    Each sector row: { sector, strength, rank, up_count, down_count,
                       neutral_count, stock_count, stocks: [...] }
    Each stock row:  { symbol, pct_change, weight_pct, start_price, end_price }
    """
    from collections import defaultdict
    from datetime import date as _date
    from datetime import datetime
    from datetime import time as _time

    from app.core.sector_weights import DEFAULT_MCAP, MARKET_CAP
    from app.core.timeframes import IST
    from app.db.repository import load_candle_price_range

    now_ist = datetime.now(IST)

    trade_date: _date
    if date:
        try:
            trade_date = _date.fromisoformat(date)
        except ValueError:
            raise HTTPException(400, f"Invalid date '{date}', expected YYYY-MM-DD")
    else:
        trade_date = now_ist.date()

    def _parse_time(val: str, label: str) -> _time:
        try:
            return _time.fromisoformat(val)
        except ValueError:
            raise HTTPException(400, f"Invalid {label} '{val}', expected HH:MM")

    t_start = _parse_time(start_time, "start_time")
    t_end = _parse_time(end_time, "end_time") if end_time else now_ist.time()

    if t_start >= t_end:
        raise HTTPException(400, "start_time must be before end_time")

    from_dt = datetime.combine(trade_date, t_start).replace(tzinfo=IST)
    to_dt = datetime.combine(trade_date, t_end).replace(tzinfo=IST)

    prices = await load_candle_price_range(trade_date, from_dt, to_dt)
    if not prices:
        raise HTTPException(404, "No candle data found for the specified range")

    pct_by_symbol: dict[str, float] = {
        sym: (end - start) / start * 100 for sym, (start, end) in prices.items() if start > 0
    }

    orch = _orch(request)
    sector_symbols: dict[str, list[str]] = defaultdict(list)
    for inst in orch.instruments:
        sector_symbols[inst.sector].append(inst.symbol)

    sectors = []
    for sector, symbols in sector_symbols.items():
        active = [s for s in symbols if s in pct_by_symbol]
        if not active:
            continue

        total_mcap = sum(MARKET_CAP.get(s, DEFAULT_MCAP) for s in active)
        strength = 0.0
        up = down = neutral = 0
        stock_rows = []

        for sym in active:
            mcap = MARKET_CAP.get(sym, DEFAULT_MCAP)
            w = mcap / total_mcap
            pct = pct_by_symbol[sym]
            strength += w * pct
            if pct > 0:
                up += 1
            elif pct < 0:
                down += 1
            else:
                neutral += 1
            start_p, end_p = prices[sym]
            stock_rows.append(
                {
                    "symbol": sym,
                    "pct_change": round(pct, 2),
                    "weight_pct": round(w * 100, 2),
                    "start_price": round(start_p, 2),
                    "end_price": round(end_p, 2),
                }
            )

        stock_rows.sort(key=lambda x: x["pct_change"], reverse=True)
        sectors.append(
            {
                "sector": sector,
                "strength": round(strength, 2),
                "up_count": up,
                "down_count": down,
                "neutral_count": neutral,
                "stock_count": len(active),
                "stocks": stock_rows,
            }
        )

    sectors.sort(key=lambda x: x["strength"], reverse=True)
    for i, s in enumerate(sectors):
        s["rank"] = i + 1

    return {
        "trade_date": trade_date.isoformat(),
        "start_time": start_time,
        "end_time": end_time or now_ist.strftime("%H:%M"),
        "sector_count": len(sectors),
        "sectors": sectors,
    }


@router.get("/sector-performance", tags=["Market"])
async def sector_performance(
    request: Request,
    date: str | None = None,
    interval: str | None = "30m",
):
    """Intraday sector % change (strength) at 30-min intervals.

    Returns 13 timesteps from 09:15 to 15:15, one value per sector per slot.
    Values are the sector strength score (0-100 float) from sector_scope_snapshot.
    """
    from datetime import date as _date_t

    today = datetime.now(_IST).date()
    if date:
        try:
            trade_date = _date_t.fromisoformat(date)
        except ValueError:
            raise HTTPException(
                400,
                detail={
                    "error": True,
                    "code": "INVALID_DATE",
                    "message": "date must be YYYY-MM-DD",
                },
            )
    else:
        trade_date = today

    sm = get_sessionmaker()
    async with sm() as db:
        snap_rows = (
            (
                await db.execute(
                    select(SectorScopeSnapshot)
                    .where(SectorScopeSnapshot.trade_date == trade_date)
                    .order_by(SectorScopeSnapshot.captured_at)
                )
            )
            .scalars()
            .all()
        )

    timesteps = _TIMESTEPS  # 13 slots defined near the OI analytics section

    # Group rows by sector, then assign each to a 30-min slot.
    # Slot index: floor((minutes_since_0915) / 30), clamped 0..12.
    def _slot(dt: datetime) -> int:
        t = dt.astimezone(_IST)
        mins = (t.hour * 60 + t.minute) - (9 * 60 + 15)
        return max(0, min(12, mins // 30))

    # sector → {slot_index: last_strength_value}
    from collections import defaultdict

    sector_slots: dict[str, dict[int, float]] = defaultdict(dict)
    sector_meta: dict[str, tuple[float, int]] = {}  # sector -> (latest_strength, latest_rank)

    for row in snap_rows:
        si = _slot(row.captured_at)
        sector_slots[row.sector][si] = float(row.strength)
        sector_meta[row.sector] = (float(row.strength), int(row.rank))

    # Forward-fill slots with last known value.
    def _fill(slot_map: dict[int, float]) -> list[float]:
        filled: list[float] = []
        last = 0.0
        for i in range(13):
            if i in slot_map:
                last = slot_map[i]
            filled.append(round(last, 2))
        return filled

    orch = _orch(request)
    # Collect known sectors from instruments as a fallback ordering.
    known_sectors = dict.fromkeys(inst.sector for inst in orch.instruments)

    result_sectors = []
    for sector in sector_slots.keys() or known_sectors.keys():
        latest_strength, latest_rank = sector_meta.get(sector, (0.0, 0))
        result_sectors.append(
            {
                "id": sector_id(sector),
                "name": sector.title(),
                "strength": int(latest_strength),
                "values": _fill(sector_slots.get(sector, {})),
            }
        )

    result_sectors.sort(key=lambda s: s["strength"], reverse=True)

    return {
        "date": trade_date.isoformat(),
        "timesteps": list(timesteps),
        "sectors": result_sectors,
    }


@router.get("/feed-status", tags=["Market"])
async def feed_status(request: Request):
    """Live data-feed health: which source is active, when the last candle
    arrived, and whether the REST fallback is engaged.

    `source` is "websocket" normally, or "rest_fallback" when the watchdog has
    switched to REST polling because the WS stalled.
    """
    from datetime import datetime

    from app.core.timeframes import IST, MARKET_CLOSE, MARKET_OPEN

    orch = _orch(request)
    health = orch.feed_health()
    age = health["seconds_since_last_candle"]

    now = datetime.now(IST)
    market_open = now.weekday() < 5 and MARKET_OPEN <= now.time() <= MARKET_CLOSE
    health["market_status"] = "open" if market_open else "closed"

    # A stale feed is only a PROBLEM during market hours. Outside hours there are
    # no ticks by design, so "healthy" reflects "closed, as expected" instead of
    # a false alarm the frontend would read as a failure.
    fresh = age is not None and age <= 120
    health["healthy"] = fresh if market_open else True
    return health




async def _fetch_nse_market_status() -> str | None:
    """Fetch live market status from NSE. Returns 'OPEN', 'CLOSED', 'PRE_OPEN', or None."""
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept": "application/json",
            }
            # NSE market status endpoint (unofficial)
            resp = await client.get(
                "https://www.nseindia.com/api/marketStatus",
                headers=headers
            )
            if resp.status_code == 200:
                data = resp.json()
                # NSE returns: [{"market": "Capital Market", "marketStatus": "Open", ...}, ...]
                for market in data:
                    if market.get("market") in ["Capital Market", "Equity", "F&O"]:
                        status = market.get("marketStatus", "").upper()
                        if status in ["OPEN", "CLOSED", "PRE_OPEN", "PRE-OPEN"]:
                            return "PRE_OPEN" if "PRE" in status else status
    except Exception:
        pass
    return None


# --- admin / replay control --------------------------------------------------


@router.post("/admin/run/{step}", tags=["Admin"])
async def admin_run(step: str, request: Request):
    """Manually run a pipeline step (handy in replay/testing)."""
    orch = _orch(request)
    steps = {
        "sector_scope": orch.run_sector_scope,
        "sp_initial": lambda: orch.run_sp(finalized=False),
        "sp_final": lambda: orch.run_sp(finalized=True),
        "breakout": orch.run_breakout_filter,
        "cz": orch.run_cz,
        "mpi": orch.run_mpi,
        "dmpe": orch.run_dmpe,
    }
    fn = steps.get(step)
    if fn is None:
        raise HTTPException(400, f"Unknown step '{step}'. One of {list(steps)}")
    fn()
    return {"ran": step, "updated_at": orch.state.updated_at}


@router.post("/admin/backfill", tags=["Admin"])
async def admin_backfill(request: Request, from_time: str = "09:15", to_time: str | None = None):
    """Backfill real 1-minute OHLC via getCandleData and replay into the engine.

    Recovers candles missed during a WS outage (or to seed today's session).
    `from_time`/`to_time` are IST "HH:MM" for today; to_time defaults to now.
    Then re-runs the pipeline so SP/breakout/CZ reflect the recovered data.
    """
    from datetime import datetime

    from app.core.timeframes import IST

    source = request.app.state.data_source
    if not hasattr(source, "fetch_historical_candles"):
        raise HTTPException(400, "Backfill only available in live mode.")

    orch = _orch(request)
    now = datetime.now(IST)

    def _at(hhmm: str) -> datetime:
        h, m = map(int, hhmm.split(":"))
        return now.replace(hour=h, minute=m, second=0, microsecond=0)

    frm = _at(from_time)
    to = _at(to_time) if to_time else now

    # Memory-safe: ingest each stock's candles via the callback (no big list).
    def _ingest(candles):
        for c in candles:
            orch.ingest_minute(c, source="backfill")

    total = await source.fetch_historical_candles(frm, to, on_candles=_ingest)

    # Re-run the pipeline so the recovered candles take effect immediately.
    # SP is "finalized" (1H rank) once the first hour has closed (>= 10:15 IST).
    from app.core.timeframes import SP_SNAPSHOTS, Timeframe

    finalized = now.time() >= SP_SNAPSHOTS[Timeframe.H1]
    orch.run_sector_scope()
    orch.run_sp(finalized=finalized)
    orch.run_breakout_filter()
    orch.run_cz()

    return {
        "backfilled_candles": total,
        "from": frm.isoformat(),
        "to": to.isoformat(),
        "updated_at": orch.state.updated_at,
    }


_CHART_TIMEFRAMES: dict[str, int] = {
    "1m": 1,
    "3m": 3,
    "5m": 5,
    "15m": 15,
    "30m": 30,
    "1h": 60,
}


@router.get("/candles/{symbol}", tags=["Charts"])
async def stock_candles(
    symbol: str,
    request: Request,
    tf: str = Query("5m", description="Chart timeframe"),
    date: str | None = Query(None, description="YYYY-MM-DD; defaults to today (IST)"),
):
    """OHLCV candles for one symbol, aggregated from stored 1-minute data.

    Higher timeframes (3m/5m/15m/30m/1h) are computed on the fly from the
    candle_1m table using MARKET_OPEN-anchored buckets. `prev_day` high/low (for
    the previous session's markers) and the day's `opening_range` are included so
    the chart needs only one request. Today only -- no historical persistence.
    """
    minutes = _CHART_TIMEFRAMES.get((tf or "").lower())
    if minutes is None:
        raise HTTPException(
            400,
            detail={
                "error": True,
                "code": "INVALID_TIMEFRAME",
                "message": f"tf must be one of: {', '.join(_CHART_TIMEFRAMES)}",
            },
        )

    symbol = symbol.upper().strip()
    if not symbol:
        raise HTTPException(
            400, detail={"error": True, "code": "EMPTY_SYMBOL", "message": "symbol is required"}
        )

    from datetime import date as _date

    from app.db.repository import (
        load_prev_day_high_low,
        load_symbol_day_candles,
        load_symbol_latest_candles,
    )
    from app.engine.aggregator import aggregate_timeframe
    from app.models.domain import Candle

    if date:
        try:
            trade_date = _date.fromisoformat(date)
        except ValueError:
            raise HTTPException(
                400,
                detail={
                    "error": True,
                    "code": "INVALID_DATE",
                    "message": "date must be YYYY-MM-DD",
                },
            )
    else:
        trade_date = datetime.now(_IST).date()

    requested_date = trade_date
    candles = await load_symbol_day_candles(symbol, trade_date)
    is_previous_session = False
    # Only the default "today" view falls back; an explicit ?date= stays strict.
    if not candles and not date:
        session_date, candles = await load_symbol_latest_candles(symbol, trade_date)
        if candles and session_date is not None:
            trade_date = session_date
            is_previous_session = session_date != requested_date
    if not candles:
        raise HTTPException(404, f"No candle data for {symbol} on {requested_date.isoformat()}")

    def _to_payload(c: Candle) -> dict:
        return {
            "time": int(c.start.timestamp()),
            "open": round(c.open, 2),
            "high": round(c.high, 2),
            "low": round(c.low, 2),
            "close": round(c.close, 2),
            "volume": round(c.volume, 0),
        }

    agg = aggregate_timeframe(candles, minutes)
    payload = [_to_payload(c) for c in agg]
    prev = await load_prev_day_high_low(symbol, trade_date)

    return {
        "symbol": symbol,
        "tf": (tf or "5m").lower(),
        "trade_date": trade_date.isoformat(),
        "requested_date": requested_date.isoformat(),
        "is_previous_session": is_previous_session,
        "prev_day": {"high": round(prev[0], 2), "low": round(prev[1], 2)} if prev else None,
        "opening_range": payload[0] if payload else None,
        "candles": payload,
    }
