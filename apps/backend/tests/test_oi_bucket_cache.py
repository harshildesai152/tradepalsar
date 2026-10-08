"""Tests for per-bucket OI caching.

The behaviour being pinned: a request at 11:37 must reuse the buckets a request
at 11:34 already cached, and pay only for the one new bucket. The previous
whole-response cache keyed on the current bucket, so 11:37 missed entirely and
re-read the whole day from Postgres.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest

from app.core.timeframes import to_ist
from app.db.cache import bucket_key
from app.services.oi_bucket_cache import (
    _is_complete,
    expected_buckets,
    flatten_buckets,
    group_rows_by_bucket,
)

DAY = date(2026, 9, 22)


# --- which buckets are being asked for ------------------------------------

def test_expected_buckets_spans_the_window():
    out = expected_buckets(DAY, time(9, 15), time(9, 30), 5, to_ist(datetime(2026, 9, 22, 15, 0)))
    assert [b.strftime("%H:%M") for b in out] == ["09:15", "09:20", "09:25", "09:30"]


def test_today_is_capped_at_the_current_bucket():
    """Nothing to serve for a slot the market has not reached; generating them
    would make the cache chase keys that can never exist."""
    out = expected_buckets(DAY, time(9, 15), None, 3, to_ist(datetime(2026, 9, 22, 9, 27)))
    assert [b.strftime("%H:%M") for b in out] == ["09:15", "09:18", "09:21", "09:24", "09:27"]


def test_past_days_are_not_capped():
    out = expected_buckets(date(2026, 9, 21), time(15, 20), time(15, 30), 5,
                           to_ist(datetime(2026, 9, 22, 9, 27)))
    assert [b.strftime("%H:%M") for b in out] == ["15:20", "15:25", "15:30"]


def test_inverted_window_is_empty():
    assert expected_buckets(DAY, time(11, 0), time(10, 0), 5,
                            to_ist(datetime(2026, 9, 22, 15, 0))) == []


@pytest.mark.parametrize("interval,expected", [(5, 4), (15, 2), (30, 1)])
def test_window_respects_the_interval(interval, expected):
    out = expected_buckets(DAY, time(9, 15), time(9, 30), interval,
                           to_ist(datetime(2026, 9, 22, 15, 0)))
    assert len(out) == expected


# --- completeness decides the TTL -----------------------------------------

def test_completed_bucket_is_immutable():
    """A bucket the market has moved past never changes, so it is safe to cache
    for the session. The in-progress one is not."""
    bucket = to_ist(datetime(2026, 9, 22, 11, 30))
    assert _is_complete(bucket, to_ist(datetime(2026, 9, 22, 11, 35)), 5) is True
    assert _is_complete(bucket, to_ist(datetime(2026, 9, 22, 11, 34)), 5) is False


def test_bucket_exactly_at_rollover_counts_as_complete():
    bucket = to_ist(datetime(2026, 9, 22, 11, 30))
    assert _is_complete(bucket, to_ist(datetime(2026, 9, 22, 11, 35)), 5) is True


# --- keys ------------------------------------------------------------------

def test_strike_and_summary_use_separate_keyspaces():
    """A summary-only request must not pay to transfer strike rows."""
    args = ("NIFTY 50", "2026-09-22", "25DEC2026", "2026-09-22T11:30:00+05:30")
    assert bucket_key(*args, strikes=True) != bucket_key(*args, strikes=False)


def test_key_is_scoped_per_expiry_and_bucket():
    base = ("NIFTY 50", "2026-09-22")
    a = bucket_key(*base, "25DEC2026", "2026-09-22T11:30:00+05:30", strikes=True)
    b = bucket_key(*base, "01JAN2027", "2026-09-22T11:30:00+05:30", strikes=True)
    c = bucket_key(*base, "25DEC2026", "2026-09-22T11:35:00+05:30", strikes=True)
    assert len({a, b, c}) == 3


# --- grouping round-trip ---------------------------------------------------

def _summary(bucket, expiry="25DEC2026", level=1000.0):
    return {"bucket": bucket, "expiry": expiry, "total_call_oi": level}


def _strike(bucket, strike, expiry="25DEC2026"):
    return {"bucket": bucket, "expiry": expiry, "strike": strike, "call_oi": 1.0}


def test_group_then_flatten_is_lossless():
    summary = [_summary("2026-09-22T11:30:00+05:30"), _summary("2026-09-22T11:35:00+05:30")]
    strikes = [_strike("2026-09-22T11:30:00+05:30", 100.0),
               _strike("2026-09-22T11:30:00+05:30", 200.0),
               _strike("2026-09-22T11:35:00+05:30", 100.0)]
    back_summary, back_strikes = flatten_buckets(group_rows_by_bucket(summary, strikes))
    assert len(back_summary) == 2
    assert len(back_strikes) == 3


def test_grouping_keeps_expiries_separate():
    summary = [_summary("2026-09-22T11:30:00+05:30", "25DEC2026"),
               _summary("2026-09-22T11:30:00+05:30", "01JAN2027")]
    grouped = group_rows_by_bucket(summary, [])
    assert len(grouped) == 2, "same bucket, different expiries must not merge"


def test_flatten_sorts_chronologically():
    summary = [_summary("2026-09-22T11:35:00+05:30"), _summary("2026-09-22T11:30:00+05:30")]
    back, _ = flatten_buckets(group_rows_by_bucket(summary, []))
    assert [r["bucket"] for r in back] == sorted(r["bucket"] for r in back)


def test_flatten_handles_empty():
    assert flatten_buckets({}) == ([], [])


# --- write-through warming -------------------------------------------------

def _chain(expiry="25DEC2026", level=1000.0):
    return {
        "index": "X", "expiry": expiry, "spot": 100.0, "atm_strike": 100.0,
        "total_call_oi": level, "total_put_oi": 900.0,
        "total_call_oi_change": 10.0, "total_put_oi_change": 5.0,
        "pcr_oi": 0.9, "pcr_volume": 1.0, "max_pain": 100.0,
        "strikes": [{"strike": 100.0, "call_oi": level, "put_oi": 900.0,
                     "call_oi_change": 10.0, "put_oi_change": 5.0,
                     "call_ltp": 1, "put_ltp": 2, "call_volume": 3, "put_volume": 4}],
    }


@pytest.mark.asyncio
async def test_warm_dedupes_the_orchestrator_aliases(monkeypatch):
    """The orchestrator keys the same chain as both "INDEX" and "INDEX:EXPIRY".
    Caching it twice would double the Redis writes for no benefit."""
    from app.services import oi_bucket_cache as bc

    written: list[dict] = []

    async def fake_set(entries, ttl):
        written.append(entries)

    monkeypatch.setattr("app.db.cache.set_buckets", fake_set, raising=False)

    chain = _chain()
    analytics = {"X": chain, "X:25DEC2026": chain}
    n = await bc.warm_from_analytics("X", to_ist(datetime(2026, 9, 22, 11, 30)),
                                     analytics, interval=5)
    assert n == 1


@pytest.mark.asyncio
async def test_warm_ignores_other_indices(monkeypatch):
    """A snapshot dict holds every index; warming one must not cache another's."""
    from app.services import oi_bucket_cache as bc

    async def fake_set(entries, ttl):
        return None

    monkeypatch.setattr("app.db.cache.set_buckets", fake_set, raising=False)
    analytics = {"X": _chain(), "OTHER": _chain(), "OTHER:25DEC2026": _chain()}
    assert await bc.warm_from_analytics("X", to_ist(datetime(2026, 9, 22, 11, 30)),
                                        analytics, interval=5) == 1


@pytest.mark.asyncio
async def test_warm_skips_chains_with_no_spot(monkeypatch):
    """A chain that never loaded would cache zeros over real data."""
    from app.services import oi_bucket_cache as bc

    async def fake_set(entries, ttl):
        return None

    monkeypatch.setattr("app.db.cache.set_buckets", fake_set, raising=False)
    empty = {**_chain(), "spot": 0.0}
    assert await bc.warm_from_analytics("X", to_ist(datetime(2026, 9, 22, 11, 30)),
                                        {"X": empty}, interval=5) == 0


@pytest.mark.asyncio
async def test_warm_on_empty_input_is_a_noop():
    from app.services import oi_bucket_cache as bc
    assert await bc.warm_from_analytics("X", to_ist(datetime(2026, 9, 22, 11, 30)),
                                        {}, interval=5) == 0


# --- TTL invariants --------------------------------------------------------

def test_completed_bucket_ttl_outlives_a_full_session():
    """A completed bucket is immutable, so it must survive the whole session.

    At the previous 6h the 09:15 bucket expired at 15:15 -- fifteen minutes
    before the close -- dropping data that could never have changed and forcing
    late-session reads of the morning back to Postgres.
    """
    from app.core.config import get_settings

    session_seconds = (15 * 60 + 30 - (9 * 60 + 15)) * 60   # 09:15 -> 15:30
    assert get_settings().oi_bucket_ttl > session_seconds


def test_completed_bucket_ttl_does_not_outlive_the_database():
    """Caching past Postgres retention would describe rows that no longer
    exist, so a miss could never be refilled."""
    from app.core.config import get_settings
    from app.db.repository import INDEX_OI_RETENTION_TRADING_DAYS

    assert get_settings().oi_bucket_ttl <= INDEX_OI_RETENTION_TRADING_DAYS * 86400


def test_live_bucket_ttl_stays_under_one_poll_interval():
    """The in-progress bucket is genuinely mutable; the collector rewrites it
    roughly every 60s. A longer TTL would serve a frozen partial reading."""
    from app.core.config import get_settings

    assert get_settings().oi_bucket_live_ttl <= 60


def test_live_ttl_is_far_shorter_than_completed_ttl():
    """The two differ by orders of magnitude on purpose: one is mutable, the
    other cannot change. Converging them means one of the two rules broke."""
    cfg = __import__("app.core.config", fromlist=["get_settings"]).get_settings()
    assert cfg.oi_bucket_live_ttl * 100 < cfg.oi_bucket_ttl


def test_fill_missing_buckets():
    from app.services.oi_history import HistoryRequest, fill_missing_buckets
    from app.core.timeframes import to_ist

    now_ist = to_ist(datetime(2026, 9, 24, 10, 30))
    req = HistoryRequest(
        index="NIFTY 50",
        trade_date=date(2026, 9, 24),
        from_time=time(9, 15),
        to_time=time(9, 24),
        include_strikes=True,
        expiries=["29SEP2026"],
        interval=3,
    )
    # DB only has 09:21
    raw_result = {
        "index": "NIFTY 50",
        "trade_date": "2026-09-24",
        "expiry": "29SEP2026",
        "expiries": ["29SEP2026"],
        "count": 1,
        "summary": [
            {
                "bucket": "2026-09-24T09:21:00+05:30",
                "expiry": "29SEP2026",
                "spot": 23200.0,
                "atm_strike": 23200.0,
                "total_call_oi": 1000.0,
                "total_put_oi": 800.0,
                "pcr_oi": 0.8,
            }
        ],
        "strikes": [],
    }
    res = fill_missing_buckets(raw_result, req, now_ist)
    # Disabled behavior: never synthesize, forward-fill, or generate missing bucket records
    assert res["count"] == 1
    assert len(res["summary"]) == 1
    assert res["summary"][0]["bucket"] == "2026-09-24T09:21:00+05:30"


def test_fill_missing_buckets_respects_result_trade_date_fallback():
    """When req.trade_date is None and result has a fallback trade_date (e.g. past day),
    fill_missing_buckets returns result directly without polluting the summary."""
    from app.services.oi_history import HistoryRequest, fill_missing_buckets
    from app.core.timeframes import to_ist

    now_ist = to_ist(datetime(2026, 10, 3, 10, 30))
    req = HistoryRequest(
        index="NIFTY 50",
        trade_date=None,  # No explicit date requested
        from_time=time(9, 15),
        to_time=time(15, 30),
        include_strikes=True,
        expiries=["06OCT2026"],
        interval=3,
    )
    raw_result = {
        "index": "NIFTY 50",
        "trade_date": "2026-10-02",
        "expiry": "06OCT2026",
        "expiries": ["06OCT2026"],
        "count": 1,
        "summary": [
            {
                "bucket": "2026-10-02T12:33:00+05:30",
                "expiry": "06OCT2026",
                "spot": 22421.95,
                "atm_strike": 22400.0,
                "total_call_oi": 1000.0,
                "total_put_oi": 800.0,
                "pcr_oi": 0.8,
            }
        ],
        "strikes": [],
    }
    res = fill_missing_buckets(raw_result, req, now_ist)
    for s in res["summary"]:
        assert s["bucket"].startswith("2026-10-02"), f"Expected Oct 2 bucket, got {s['bucket']}"



def test_3min_interval_ends_at_1540_not_1539():
    """Verify that for 3-minute interval, the session ends at 15:40 (direct store 15:40 after 15:36)."""
    from app.core.timeframes import floor_to_bucket, to_ist

    dt_39 = to_ist(datetime(2026, 10, 6, 15, 39))
    dt_40 = to_ist(datetime(2026, 10, 6, 15, 40))
    dt_36 = to_ist(datetime(2026, 10, 6, 15, 36))

    assert floor_to_bucket(dt_36, 3).strftime("%H:%M") == "15:36"
    assert floor_to_bucket(dt_39, 3).strftime("%H:%M") == "15:40"
    assert floor_to_bucket(dt_40, 3).strftime("%H:%M") == "15:40"

    # Full day expected buckets
    now = to_ist(datetime(2026, 10, 6, 16, 0))
    buckets = expected_buckets(date(2026, 10, 6), time(9, 15), time(15, 40), 3, now)
    labels = [b.strftime("%H:%M") for b in buckets]

    assert labels[0] == "09:15"
    assert "15:36" in labels
    assert "15:39" not in labels
    assert labels[-1] == "15:40"
    assert len(labels) == 129



