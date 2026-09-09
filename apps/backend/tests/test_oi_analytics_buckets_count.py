"""Happy-path test for GET /api/oi-analytics/buckets/count."""
from datetime import date

import pytest

from app.db import repository

pytestmark = pytest.mark.asyncio


async def test_oi_analytics_buckets_count_happy_path():
    """The endpoint resolves today (or latest) and returns the spec shape."""
    result = await repository.count_index_oi_buckets()
    # Must contain spec-required top-level keys.
    assert "trade_date" in result
    assert "as_of" in result
    assert result.get("bucket_step_minutes") == 3
    assert "totals" in result
    assert "per_index" in result
    # totals shape
    totals = result["totals"]
    assert isinstance(totals.get("index_count"), int)
    assert isinstance(totals.get("expiry_count"), int)
    assert isinstance(totals.get("stored_buckets"), int)
