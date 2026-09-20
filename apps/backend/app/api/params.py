"""Reusable query-parameter objects, injected with `Depends()`.

Route bodies previously parsed and validated their own params inline -- the
history route even defined a `_parse_hhmm` helper *inside* the request handler,
so the same "invalid date" case raised differently depending on which endpoint
you hit. Declaring params once here means validation is uniform, the error
messages match, and `/docs` documents them properly.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date as _date
from datetime import time as _time

from fastapi import HTTPException, Query

from app.core.timeframes import OI_ALLOWED_INTERVALS, OI_BUCKET_MINUTES


def parse_iso_date(value: str | None, *, label: str = "date") -> _date | None:
    """YYYY-MM-DD -> date, or 400. Returns None when unset."""
    if not value:
        return None
    try:
        return _date.fromisoformat(value)
    except ValueError:
        raise HTTPException(400, f"Invalid {label} '{value}', expected YYYY-MM-DD.")


def parse_clock(value: str | None, *, label: str) -> _time | None:
    """HH:MM (or HH:MM:SS) -> time, or 400. Returns None when unset."""
    if not value:
        return None
    try:
        return _time.fromisoformat(value)
    except ValueError:
        raise HTTPException(400, f"Invalid {label} '{value}', expected HH:MM.")


def parse_csv(value: str | None) -> list[str]:
    """'A,B , c' -> ['A','B','C']. Empty/None -> []."""
    if not value:
        return []
    return [p.strip().upper() for p in value.split(",") if p.strip()]


@dataclass(slots=True)
class OIHistoryQuery:
    """Validated query params for the OI history endpoint.

    Construct via `from_raw()`, or `Depends(oi_history_query)` in a route,
    rather than calling the dataclass directly -- parsing is kept separate from
    the FastAPI binding so the validation rules are unit-testable without a
    request in flight.
    """

    trade_date: _date | None = None
    from_time: _time | None = None
    to_time: _time | None = None
    include_strikes: bool = False
    expiries: list[str] = field(default_factory=list)
    interval: int = OI_BUCKET_MINUTES

    @classmethod
    def from_raw(
        cls,
        *,
        date: str | None = None,
        from_: str | None = None,
        to: str | None = None,
        strikes: bool = False,
        expiry: str | None = None,
        expiries: str | None = None,
        interval: int = OI_BUCKET_MINUTES,
    ) -> "OIHistoryQuery":
        """Parse + validate raw query strings. Raises HTTPException(400)."""
        from_time = parse_clock(from_, label="from")
        to_time = parse_clock(to, label="to")

        if from_time and to_time and from_time > to_time:
            raise HTTPException(400, "'from' must be earlier than or equal to 'to'.")

        # An interval that is not a multiple of the storage bucket would straddle
        # stored rows and yield ragged windows, so reject it rather than return
        # numbers that look right and are not.
        if interval not in OI_ALLOWED_INTERVALS:
            raise HTTPException(
                400,
                f"Invalid interval '{interval}'. Allowed: "
                f"{', '.join(str(i) for i in OI_ALLOWED_INTERVALS)}.",
            )

        return cls(
            trade_date=parse_iso_date(date),
            from_time=from_time,
            to_time=to_time,
            include_strikes=strikes,
            # `expiries` wins over `expiry`; an explicitly empty result stays
            # empty (meaning "matched nothing"), never "no filter".
            expiries=parse_csv(expiries) or parse_csv(expiry),
            interval=interval,
        )


def oi_history_query(
    date: str | None = Query(
        None, description="Trading day as YYYY-MM-DD. Defaults to today (or the latest stored day)."
    ),
    from_: str | None = Query(None, alias="from", description="Window start as HH:MM IST."),
    to: str | None = Query(None, description="Window end as HH:MM IST."),
    strikes: bool = Query(False, description="Include the per-strike rows."),
    expiry: str | None = Query(None, description="Single expiry filter."),
    expiries: str | None = Query(
        None, description="Comma-separated expiries. Takes precedence over `expiry`."
    ),
    interval: int = Query(
        OI_BUCKET_MINUTES,
        description=(
            "Bucket width in minutes for the returned rows. Data is stored at "
            f"{OI_BUCKET_MINUTES} min and folded up on read. "
            f"Allowed: {', '.join(str(i) for i in OI_ALLOWED_INTERVALS)}."
        ),
    ),
) -> OIHistoryQuery:
    """FastAPI dependency wrapper -- declares the params, delegates the rules."""
    return OIHistoryQuery.from_raw(
        date=date, from_=from_, to=to, strikes=strikes,
        expiry=expiry, expiries=expiries, interval=interval,
    )


@dataclass(slots=True)
class TradingDayQuery:
    """Just a trading day, for endpoints scoped to one session."""

    trade_date: _date | None = None


def trading_day_query(
    date: str | None = Query(
        None, description="Trading day as YYYY-MM-DD. Defaults to today."
    ),
) -> TradingDayQuery:
    return TradingDayQuery(trade_date=parse_iso_date(date))
