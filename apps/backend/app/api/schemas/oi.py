"""Response schemas for the OI endpoints.

These exist so the API has a machine-readable contract. The routes previously
returned bare dicts, which meant `/docs` and `/openapi.json` advertised nothing
and a client developer had to read Python to learn the response shape.

Field naming is deliberately uniform across snapshot and history:
`*_oi_change`, never `*_oi_chg`. The live endpoint used the short spelling and
the history endpoint the long one for the same numbers; the short form is kept
only as a deprecated duplicate key on snapshot strike rows (see
`OIStrikeRow.call_oi_chg`) so the existing UI keeps working through the
handover.
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class OIStrikeRow(BaseModel):
    """One strike's Call/Put state at a point in time."""

    strike: float
    call_oi: float = 0.0
    put_oi: float = 0.0
    call_oi_change: float = 0.0
    put_oi_change: float = 0.0
    call_ltp: float = 0.0
    put_ltp: float = 0.0
    call_volume: float = 0.0
    put_volume: float = 0.0
    expiry: str | None = None

    # --- deprecated aliases -------------------------------------------------
    # The snapshot endpoint historically spelled these `*_chg`. Emitted so the
    # current frontend keeps working; remove once it has migrated.
    call_oi_chg: float | None = Field(
        default=None, deprecated=True, description="Deprecated: use call_oi_change."
    )
    put_oi_chg: float | None = Field(
        default=None, deprecated=True, description="Deprecated: use put_oi_change."
    )


class OIChainTotals(BaseModel):
    """Aggregates derived from a strike chain.

    Recomputed from strike rows on every read, including when a snapshot is
    restored from Postgres -- only 10 of these are persisted, and the buildup /
    unwinding / pct family used to come back as zeros after a restart.
    """

    total_call_oi: float = 0.0
    total_put_oi: float = 0.0
    total_call_oi_change: float = 0.0
    total_put_oi_change: float = 0.0
    prev_total_call_oi: float = 0.0
    prev_total_put_oi: float = 0.0

    call_buildup: float = 0.0
    call_unwinding: float = 0.0   # negative: a sum of negative deltas
    put_buildup: float = 0.0
    put_unwinding: float = 0.0    # negative

    call_buildup_pct: float = 0.0
    call_unwinding_pct: float = 0.0
    call_change_pct: float = 0.0
    put_buildup_pct: float = 0.0
    put_unwinding_pct: float = 0.0
    put_change_pct: float = 0.0

    pcr_oi: float = 0.0
    pcr_volume: float = 0.0
    max_pain: float = 0.0

    # Directional pressure. Unwinding is negative, so these are sums:
    #   bulls = puts written + calls covered
    #   bears = calls written + puts covered
    total_bulls_oi: float = 0.0
    total_bears_oi: float = 0.0


class OISnapshotResponse(OIChainTotals):
    """The option chain for one index at a single moment.

    `source` tells the client how fresh this is, which the previous contract
    made impossible to know:
      * `live`   -- the in-memory chain, current as of the last collector tick
      * `cache`  -- a Redis-cached snapshot (<= the cache TTL old)
      * `stored` -- rebuilt from the newest persisted bucket, so up to one
                    bucket (5 min) old, or from a previous session entirely
                    when the market is closed
    """

    index: str
    expiry: str | None = None
    spot: float = 0.0
    atm_strike: float = 0.0
    strikes: list[OIStrikeRow] = Field(default_factory=list)

    source: str = Field(description="live | cache | stored")
    as_of: datetime | None = Field(
        default=None, description="Timestamp of the underlying data (IST)."
    )

    # Convenience fields the dashboard renders directly.
    total_oi: str = Field(default="", description="Formatted Indian notation, e.g. '1.2 Cr'.")
    oi_change_pct: float | None = Field(
        default=None,
        description="Change vs the PREVIOUS total. None when no baseline exists.",
    )


class OISummaryRow(BaseModel):
    """Index-level totals for one time bucket."""

    bucket: datetime
    expiry: str | None = None
    spot: float = 0.0
    atm_strike: float = 0.0
    total_call_oi: float = 0.0
    total_put_oi: float = 0.0
    total_call_oi_change: float = 0.0
    total_put_oi_change: float = 0.0
    pcr_oi: float = 0.0
    pcr_volume: float = 0.0
    max_pain: float = 0.0


class OIHistoryResponse(BaseModel):
    """The stored intraday time series for one index.

    Rows are persisted at `OI_BUCKET_MINUTES` (5 min) and folded up to
    `interval` on read. 5 is the storage atom because it divides evenly into
    every coarser view (15/30/60).

    This endpoint is the SERIES. For a fully-derived single moment -- including
    the buildup/unwinding block -- use `GET /api/oi/index/{index}`.
    """

    index: str
    trade_date: str
    interval: int = Field(description="Bucket width in minutes for the returned rows.")
    from_: str | None = Field(default=None, alias="from")
    to: str | None = None
    expiry: str | None = None
    expiries: list[str] | None = None
    count: int = 0
    summary: list[OISummaryRow] = Field(default_factory=list)
    strikes: list[OIStrikeRow] = Field(default_factory=list)

    # Read-path signals.
    cached: bool = False
    synthesized: bool = Field(
        default=False,
        description="True when recent buckets were filled from the live snapshot "
                    "because the collector had not yet written them.",
    )
    missing_expiries: list[str] = Field(default_factory=list)

    model_config = {"populate_by_name": True}
