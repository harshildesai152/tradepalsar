"""Happy-path test for GET /api/oi-analytics/buckets/count."""
from datetime import date

import pytest

from app.core.timeframes import OI_BUCKET_MINUTES, OI_BUCKETS_PER_DAY
from app.db import repository

pytestmark = pytest.mark.asyncio


async def test_oi_analytics_buckets_count_happy_path():
    """The endpoint resolves today (or latest) and returns the spec shape."""
    result = await repository.count_index_oi_buckets()
    # Must contain spec-required top-level keys.
    assert "trade_date" in result
    assert "as_of" in result
    # Asserted against the constant, not a literal: the storage bucket is 5
    # min so 15/30/60 views can be folded from it (3 divides into none).
    assert result.get("bucket_step_minutes") == OI_BUCKET_MINUTES
    assert result.get("expected_buckets_per_day") == OI_BUCKETS_PER_DAY
    assert "totals" in result
    assert "per_index" in result
    # totals shape
    totals = result["totals"]
    assert isinstance(totals.get("index_count"), int)
    assert isinstance(totals.get("expiry_count"), int)
    assert isinstance(totals.get("stored_buckets"), int)
