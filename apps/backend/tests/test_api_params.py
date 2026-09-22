"""Tests for the shared query-param objects.

Validation used to live inside route bodies (the history route defined
`_parse_hhmm` *inside* the request handler), so the same bad input produced
different errors on different endpoints. These pin one behaviour.
"""
from __future__ import annotations

from datetime import date, time

import pytest
from fastapi import HTTPException

from app.api.params import OIHistoryQuery, parse_clock, parse_csv, parse_iso_date
from app.core.timeframes import OI_ALLOWED_INTERVALS, OI_BUCKET_MINUTES


# --- primitives ------------------------------------------------------------

def test_parse_iso_date():
    assert parse_iso_date("2026-09-18") == date(2026, 9, 18)
    assert parse_iso_date(None) is None
    assert parse_iso_date("") is None


def test_parse_iso_date_rejects_garbage():
    with pytest.raises(HTTPException) as e:
        parse_iso_date("18-09-2026")
    assert e.value.status_code == 400
    assert "YYYY-MM-DD" in e.value.detail


@pytest.mark.parametrize("value,expected", [
    ("09:15", time(9, 15)),
    ("09:15:30", time(9, 15, 30)),   # HH:MM:SS also accepted
    (None, None),
])
def test_parse_clock(value, expected):
    assert parse_clock(value, label="from") == expected


def test_parse_clock_rejects_garbage():
    with pytest.raises(HTTPException) as e:
        parse_clock("9am", label="from")
    assert e.value.status_code == 400
    assert "from" in e.value.detail       # the label identifies WHICH param


@pytest.mark.parametrize("value,expected", [
    ("a,b", ["A", "B"]),
    (" a , b ", ["A", "B"]),           # trimmed
    ("a,,b", ["A", "B"]),              # empties dropped
    ("", []),
    (None, []),
])
def test_parse_csv(value, expected):
    assert parse_csv(value) == expected


# --- the history query object ---------------------------------------------

def test_defaults():
    q = OIHistoryQuery.from_raw()
    assert q.interval == OI_BUCKET_MINUTES
    assert q.trade_date is None and q.expiries == []
    assert q.include_strikes is False


def test_rejects_from_after_to():
    with pytest.raises(HTTPException) as e:
        OIHistoryQuery.from_raw(from_="10:00", to="09:00")
    assert e.value.status_code == 400


def test_allows_from_equal_to():
    q = OIHistoryQuery.from_raw(from_="10:00", to="10:00")
    assert q.from_time == q.to_time == time(10, 0)


@pytest.mark.parametrize("interval", OI_ALLOWED_INTERVALS)
def test_accepts_every_allowed_interval(interval):
    assert OIHistoryQuery.from_raw(interval=interval).interval == interval


@pytest.mark.parametrize("interval", [0, 1, 7, 4, 45, -5, 1440])
def test_rejects_intervals_that_do_not_divide_the_bucket(interval):
    """A non-multiple would straddle stored rows and yield ragged windows."""
    with pytest.raises(HTTPException) as e:
        OIHistoryQuery.from_raw(interval=interval)
    assert e.value.status_code == 400
    assert "interval" in e.value.detail.lower()


def test_expiries_takes_precedence_over_expiry():
    q = OIHistoryQuery.from_raw(expiry="25DEC2026", expiries="01JAN2027,08JAN2027")
    assert q.expiries == ["01JAN2027", "08JAN2027"]


def test_single_expiry_is_normalised_to_a_list():
    assert OIHistoryQuery.from_raw(expiry="25dec2026").expiries == ["25DEC2026"]
