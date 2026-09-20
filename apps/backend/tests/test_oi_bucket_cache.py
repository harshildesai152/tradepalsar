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
    out = expected_buckets(DAY, time(9, 15), None, 5, to_ist(datetime(2026, 9, 22, 9, 27)))
    assert [b.strftime("%H:%M") for b in out] == ["09:15", "09:20", "09:25"]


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
