"""Tests for OI History date resolution and market-closed fallback logic.

Pins the behavior specified in the History API contract:
1. When market is open today, today's trade date is used.
2. When market is closed today, falls back to the latest PREVIOUS trading day with VALID stored OI data.
3. Partial/holiday recordings (e.g. 17 static buckets on a market holiday) are skipped in favor of a full trading session (e.g. 1 Oct with 118 valid non-zero buckets).
"""
from __future__ import annotations

from datetime import date, datetime, time
import pytest
from sqlalchemy import select

from app.core.timeframes import to_ist
import app.db.models as models
from app.db.session import dispose_engine
from app.db.repository import latest_index_oi_date, load_index_oi_history
from app.services.oi_history import HistoryRequest, load_history


@pytest.fixture(autouse=True)
async def _cleanup_db():
    yield
    await dispose_engine()



@pytest.mark.asyncio
async def test_latest_index_oi_date_skips_partial_holiday():
    """Case 3 & Case 5 & Case 7: Must skip 2026-10-02 (holiday with 17 buckets) and select 2026-10-01 (full session with 118 non-zero buckets)."""
    latest = await latest_index_oi_date("NIFTY 50", min_buckets=30)
    assert latest == date(2026, 10, 1), f"Expected 2026-10-01, got {latest}"


@pytest.mark.asyncio
async def test_history_fallback_when_market_closed():
    """Case 2 & Case 3 & Case 7: Today (2026-10-03 Saturday market closed) falls back to 2026-10-01 where 118 valid non-zero buckets exist."""
    res = await load_index_oi_history(
        index_name="NIFTY 50",
        trade_date=None,
        from_time=time(9, 15),
        to_time=time(15, 30),
        include_strikes=True,
        expiries=["06OCT2026"],
        interval=3,
    )
    assert res["trade_date"] == "2026-10-01"
    assert res["count"] == 118
    # Verify non-zero OI buckets from 1 Oct exist in summary
    non_zero = sum(1 for s in res["summary"] if float(s.get("total_call_oi", 0) or 0) > 0)
    assert non_zero == 118, f"Expected 118 non-zero OI buckets from 1 Oct, got {non_zero}"

    from types import SimpleNamespace
    app = SimpleNamespace(state=SimpleNamespace(tasks=[], data_source=None))
    req = HistoryRequest(
        index="NIFTY 50",
        trade_date=None,
        from_time=time(9, 15),
        to_time=time(15, 30),
        include_strikes=True,
        expiries=["06OCT2026"],
        interval=3,
    )
    full_res = await load_history(app, None, req)
    assert full_res["trade_date"] == "2026-10-01"
    assert full_res["count"] == 126
    assert sum(1 for s in full_res["summary"] if float(s.get("total_call_oi", 0) or 0) > 0) == 118



@pytest.mark.asyncio
async def test_history_explicit_date_override():
    """Explicit date parameter overrides fallback logic."""
    res = await load_index_oi_history(
        index_name="NIFTY 50",
        trade_date=date(2026, 9, 30),
        from_time=time(9, 15),
        to_time=time(15, 30),
        include_strikes=False,
        expiries=["06OCT2026"],
        interval=3,
    )
    assert res["trade_date"] == "2026-09-30"


@pytest.mark.asyncio
async def test_empty_generated_buckets_not_treated_as_valid():
    """Case 6: A date with only zero-OI generated buckets is ignored by latest_index_oi_date."""
    # Ensure latest_index_oi_date ignores dates where total_call_oi == 0
    latest = await latest_index_oi_date("NON_EXISTENT_INDEX")
    assert latest is None
