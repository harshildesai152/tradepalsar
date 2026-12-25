"""Index option-chain OI: snapshot, history, expiries, coverage.

Routes orchestrate only. Parsing/validation lives in `app/api/params.py`,
business logic in `app/services/oi_*.py`, wire shapes in
`app/api/schemas/oi.py`.

Two endpoints that look similar and are not:

  GET /api/oi/index/{index}          ONE moment, fully derived. Includes the
                                     buildup/unwinding block, which is NOT
                                     stored and is recomputed on every read.
  GET /api/oi/index/{index}/history  The stored time series, foldable to
                                     5/15/30/60-minute buckets.
"""
from __future__ import annotations

import gzip
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from app.api.params import OIHistoryQuery, oi_history_query, parse_iso_date
from app.api.routes.auth import get_current_user
from app.api.schemas.oi import OIHistoryResponse, OISnapshotResponse
from app.data.angel_one import OPT_UNDERLYING
from app.db import models
from app.services import oi_buildup, oi_expiries, oi_history, oi_snapshot

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/oi/index", tags=["OI · Index"])


def _orchestrator(request: Request):
    return request.app.state.orchestrator


def _normalise_index(index: str) -> str:
    """URL slug -> the engine's index key: 'nifty-50' -> 'NIFTY 50'."""
    return index.upper().replace("-", " ")


@router.get("", summary="Indices with OI analytics available")
async def list_indices(request: Request) -> dict:
    orch = _orchestrator(request)
    return {
        "available": list(orch.state.oi_analytics.keys()),
        "updated_at": orch.state.oi_updated_at,
    }


@router.get("/expiries", summary="Tradable expiries per index")
async def list_expiries(request: Request) -> dict:
    """Every tradable expiry for the next two months, per index.

    Sourced from Angel's instrument master, so these are REAL contracts rather
    than calculated weekly guesses.
    """
    expiries = await oi_expiries.list_tradable_expiries(request.app.state.data_source)
    return {
        "expiries": expiries,
        "updated_at": _orchestrator(request).state.oi_updated_at,
    }


@router.get("/coverage", summary="Stored bucket coverage for a trading day")
async def bucket_coverage(
    date: str | None = Query(None, description="Trading day as YYYY-MM-DD."),
    index: str | None = Query(None, description="Restrict to one index."),
    expiry: str | None = Query(None, description="Restrict to one expiry."),
    grid: bool = Query(False, description="Return the per-slot grid instead of totals."),
) -> dict:
    """How many buckets are stored per (index, expiry).

    Diagnostic: shows collector gaps. Never cached — a stale coverage number is
    worse than no number.
    """
    from app.db.repository import count_index_oi_buckets, count_index_oi_buckets_grid

    trade_date = parse_iso_date(date)
    if grid:
        return await count_index_oi_buckets_grid(
            trade_date=trade_date, index_name=index, expiry=expiry
        )
    return await count_index_oi_buckets(
        trade_date=trade_date, index_name=index, expiry=expiry
    )


@router.get(
    "/{index}",
    response_model=OISnapshotResponse,
    response_model_exclude_none=True,
    summary="Current option chain for one index",
)
async def index_snapshot(
    index: str,
    request: Request,
    expiry: str | None = Query(None, description="Optional expiry date filter"),
    user: models.User = Depends(get_current_user),
) -> dict:
    """The chain as of now, with every aggregate derived from the strikes.

    Falls back to the newest stored bucket when nothing is live (restart,
    pre-open, market closed) instead of 404-ing, and reports which it used via
    `source`. Never fetches from Angel -- the collector owns that budget.
    """
    key = _normalise_index(index)
    snapshot = await oi_snapshot.resolve_snapshot(_orchestrator(request), key, expiry=expiry)
    if snapshot is None:
        raise HTTPException(
            404,
            f"No OI analytics for '{index}'. This index has no tradable options, "
            f"or its chain has not loaded yet. Supported: {sorted(OPT_UNDERLYING)}",
        )
    return oi_snapshot.to_response(snapshot)


@router.get(
    "/{index}/history",
    response_model=OIHistoryResponse,
    response_model_by_alias=True,
    summary="Stored OI time series for one index",
)
async def index_history(
    index: str,
    request: Request,
    query: OIHistoryQuery = Depends(oi_history_query),
    user: models.User = Depends(get_current_user),
) -> dict:
    """The persisted series, folded to `interval` minutes on read.

    Stored at 5-minute buckets; 15/30/60 are derived. Windows anchor to the
    09:15 open so they line up with the CZ/SP hour candles.
    """
    request_spec = oi_history.HistoryRequest(
        index=_normalise_index(index),
        trade_date=query.trade_date,
        from_time=query.from_time,
        to_time=query.to_time,
        include_strikes=query.include_strikes,
        expiries=query.expiries,
        interval=query.interval,
    )
    # Pre-serialized gzip body: skips response_model validation and
    # jsonable_encoder, which took ~10s for a full day on Render's free CPU.
    body = await oi_history.load_history_gzip(
        request.app, _orchestrator(request), request_spec
    )
    if "gzip" in request.headers.get("accept-encoding", "").lower():
        return Response(
            body,
            media_type="application/json",
            headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"},
        )
    return Response(gzip.decompress(body), media_type="application/json")


@router.get("/{index}/dashboard", summary="OI Analytics page payload, fully computed")
async def index_dashboard(
    index: str,
    request: Request,
    expiries: str | None = Query(
        None, description="Comma-separated expiries, or 'all' / empty for every offered expiry with data."
    ),
    to: str | None = Query(None, description="Window end as HH:MM IST (default: latest bucket)."),
    from_: str | None = Query(
        None, alias="from",
        description="Window start as HH:MM IST. Omitted / market open = change vs previous close; "
                    "later = change between the start and end buckets.",
    ),
    strikes: str | None = Query("all", description="Strikes each side of ATM: 5, 10, 15 or 'all'."),
    user: models.User = Depends(get_current_user),
) -> Response:
    """Everything the OI Analytics page shows, computed server-side.

    Totals, build-up / unwinding, PCR (now and previous day), max pain, the
    strike distribution, net change split and the expiry choices (3 for weekly
    indices, 2 for monthly-only). The page renders this as-is; no maths runs in
    the browser. With no `from` (or `from` at the open) changes are measured from
    the day's 09:15 reading; with a later `from` they are the change between the
    `from` and `to` readings (Sensibull-style interval change). While the market
    is open a window reaching the current time uses the live chain
    (`live: true`, `as_of` = when it was observed).
    """
    from app.api.params import parse_clock, parse_csv
    from app.services import oi_dashboard

    key = _normalise_index(index)
    if key not in OPT_UNDERLYING:
        raise HTTPException(404, f"No OI analytics for '{index}'. Supported: {sorted(OPT_UNDERLYING)}")
    raw = (strikes or "all").strip().lower()
    if raw in ("all", "show all", ""):
        strike_count = None
    elif raw.isdigit() and 1 <= int(raw) <= 50:
        strike_count = int(raw)
    else:
        raise HTTPException(400, f"Invalid strikes '{strikes}', expected 5, 10, 15 or 'all'.")
    picked = [] if (expiries or "").strip().lower() in ("", "all") else parse_csv(expiries)
    to_time, from_time = parse_clock(to, label="to"), parse_clock(from_, label="from")
    try:
        body = await oi_dashboard.load_dashboard_json(
            request.app,
            _orchestrator(request),
            key,
            expiries=picked or None,
            to_time=to_time,
            from_time=from_time,
            strike_count=strike_count,
        )
    except Exception as e:  # database unreachable: the page keeps its numbers and retries
        logger.exception("oi dashboard failed for %s", key)
        raise HTTPException(503, "OI data is temporarily unavailable.") from e
    return Response(body, media_type="application/json")


@router.get("/{index}/buildup", summary="OI Build-Up · Intraday page payload, fully computed")
async def index_buildup(
    index: str,
    request: Request,
    expiry: str | None = Query(
        None, pattern=r"^\d{2}[A-Za-z]{3}\d{4}$", description="Option expiry, e.g. 29DEC2026 (default: the nearest)."
    ),
    have: str | None = Query(
        None, max_length=32,
        description="`oi_rev` of the answer the page holds: call_oi / put_oi then come as the changed slots only (`oi_patch`).",
    ),
    user: models.User = Depends(get_current_user),
) -> Response:
    """One session of one option chain on a 3-minute grid: OI per strike, totals, PCR, max pain,
    walls, regime, spot and futures, with every change since 09:15 and since the previous close.

    Today's session (its last slot straight from the live stream), or the last one before
    the open and on holidays. `state` says which, `as_of` when the data was read and
    `poll_s` when to ask again. The rules are in `app/engine/oi_buildup.py`.
    """
    key = _normalise_index(index)
    if key not in OPT_UNDERLYING:
        raise HTTPException(404, f"No OI build-up for '{index}'. Supported: {sorted(OPT_UNDERLYING)}")
    try:
        if not expiry:
            nearest = await oi_expiries.resolve_target_expiries(request.app.state.data_source, key)
            if not nearest:
                raise HTTPException(503, "The list of expiries is still loading, please try again in a moment.")
            expiry = nearest[0]
        answer = await oi_buildup.load(request.app, _orchestrator(request), key, expiry.upper())
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("OI build-up failed for %s %s", key, expiry)
        raise HTTPException(503, "The OI data cannot be read right now, please try again in a moment.") from e
    gzipped = "gzip" in request.headers.get("accept-encoding", "").lower()
    if have and gzipped and (patch := answer.patch(have)):
        return Response(patch, media_type="application/json",
                        headers={"Vary": "Accept-Encoding", "Content-Encoding": "gzip"})
    headers = {"ETag": answer.etag, "Vary": "Accept-Encoding"}
    if answer.etag in request.headers.get("if-none-match", ""):
        return Response(status_code=304, headers=headers)
    if gzipped:
        return Response(answer.body, media_type="application/json", headers={**headers, "Content-Encoding": "gzip"})
    return Response(gzip.decompress(answer.body), media_type="application/json", headers=headers)


# (index, expiry, day) -> (expires_at, payload). Each read costs 2 Angel REST
# calls on the general pool, so a page polling every few seconds shares one.
_FUT_TTL_S = 30
_fut_cache: dict[tuple, tuple[float, dict]] = {}


@router.get("/{index}/futures", summary="Index futures + spot quote and 3-min futures series")
async def index_futures(
    index: str,
    request: Request,
    expiry: str | None = Query(None, description="Option expiry; picks that month's futures."),
    date: str | None = Query(None, description="Trading day as YYYY-MM-DD (default today)."),
    user: models.User = Depends(get_current_user),
) -> dict:
    """Futures LTP / previous close / premium inputs for the build-up page.

    Futures come from their own contract (never copied from spot); prev close
    is the previous session's close of each instrument, 0 when unknown.
    """
    import time
    from datetime import datetime

    from app.core.timeframes import IST

    key_index = _normalise_index(index)
    if key_index not in OPT_UNDERLYING:
        raise HTTPException(404, f"No futures for '{index}'.")
    day = parse_iso_date(date) or datetime.now(IST).date()
    key = (key_index, (expiry or "").upper(), day)
    hit = _fut_cache.get(key)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    source = request.app.state.data_source
    if not hasattr(source, "fetch_index_futures"):
        raise HTTPException(503, "Futures quotes need the live Angel data source.")
    try:
        data = await source.fetch_index_futures(key_index, expiry or "", day)
    except Exception as e:  # rate limit / Angel outage: degrade, never 500 the page
        raise HTTPException(503, f"Futures quote unavailable: {e}") from e
    if not data:
        raise HTTPException(404, f"No futures contract for '{index}' {expiry or ''}.")
    has_quote = float(data.get("ltp") or 0) > 0
    has_series = bool(data.get("series"))
    if not has_quote and not has_series:
        # Both Angel reads failed (throttle): an all-zero payload must not be
        # served or cached as if it were data. The page keeps its last value.
        raise HTTPException(503, "Futures quote unavailable right now (Angel rate limit).")
    data["as_of"] = datetime.now(IST).isoformat()
    # A partial answer (quote or series missing) is only cached briefly so the
    # missing half is retried on the next poll.
    # Prices straight from the live stream cost no REST call: keep them fresh.
    ttl = 3 if data.get("live") else _FUT_TTL_S if (has_quote and has_series) else 10
    _fut_cache[key] = (time.monotonic() + ttl, data)
    return data
