"""Regression tests for mathematical bugs found in the OI audit.

Each test pins one defect that produced a plausible-looking but WRONG number.
In a trading system that is the dangerous failure mode: nothing crashes, the
chart renders, and the figure is simply false.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta

import pytest

from app.core.timeframes import IST, to_ist
from app.engine.oi_aggregate import fold_strikes, fold_summary
from app.services.oi_history import HistoryRequest, _missing_buckets
from app.services.oi_snapshot import SOURCE_STORED, _build, to_response


def _summary(hhmm: str, level: float, change: float, expiry: str = "25DEC2026") -> dict:
    return {
        "bucket": f"2026-09-18T{hhmm}:00+05:30", "expiry": expiry,
        "spot": 100.0, "atm_strike": 100.0,
        "total_call_oi": level, "total_put_oi": 0.0,
        "total_call_oi_change": change, "total_put_oi_change": 0.0,
        "pcr_oi": 0.0, "pcr_volume": 0.0, "max_pain": 0.0,
    }


# --- BUG: pytz LMT made every stored bucket look missing -------------------

def test_replace_tzinfo_is_not_used_for_ist():
    """`dt.replace(tzinfo=IST)` yields Local Mean Time (+05:53), not +05:30.

    A 23-minute skew that silently breaks every timestamp comparison.
    """
    naive = datetime(2026, 9, 18, 9, 15)
    assert naive.replace(tzinfo=IST).utcoffset() != timedelta(hours=5, minutes=30)
    assert to_ist(naive).utcoffset() == timedelta(hours=5, minutes=30)


def test_stored_buckets_are_not_reported_missing():
    """Every stored bucket used to be judged missing, so synthesis appended a
    duplicate of each -- doubling row counts and inflating folded deltas."""
    start = to_ist(datetime(2026, 9, 18, 9, 15))
    stored = [
        {"bucket": (start + timedelta(minutes=5 * i)).isoformat(), "expiry": "X"}
        for i in range(12)
    ]
    req = HistoryRequest("NIFTY 50", None, time(9, 15), time(10, 10), False, [], 5)
    missing = _missing_buckets({"summary": stored}, req, to_ist(datetime(2026, 9, 18, 10, 12)))
    assert missing == [], f"{len(missing)} stored buckets wrongly flagged missing"


def test_genuinely_missing_buckets_are_still_detected():
    """The fix must not break real gap detection."""
    start = to_ist(datetime(2026, 9, 18, 9, 15))
    stored = [{"bucket": start.isoformat(), "expiry": "X"}]   # only 09:15
    req = HistoryRequest("NIFTY 50", None, time(9, 15), time(9, 30), False, [], 5)
    missing = _missing_buckets({"summary": stored}, req, to_ist(datetime(2026, 9, 18, 9, 32)))
    assert [m.strftime("%H:%M") for m in missing] == ["09:20", "09:25", "09:30"]


def test_bucket_match_survives_datetime_objects():
    """Rows may carry datetimes rather than ISO strings depending on the path."""
    start = to_ist(datetime(2026, 9, 18, 9, 15))
    stored = [{"bucket": start, "expiry": "X"}]
    req = HistoryRequest("NIFTY 50", None, time(9, 15), time(9, 15), False, [], 5)
    assert _missing_buckets({"summary": stored}, req, to_ist(datetime(2026, 9, 18, 9, 20))) == []


# --- BUG: folded change contradicted the level in its own row --------------

def test_folded_change_is_derived_from_levels():
    """Stored *_oi_change is a ~1-min poll delta, not a 5-min bucket delta
    (the collector overwrites it every cycle and writes only on rollover).
    Summing them recovered a fraction of the true move while the level column
    in the SAME row told the truth."""
    rows = [_summary("09:15", 1_000_000, 10_000),
            _summary("09:20", 1_050_000, 8_000),
            _summary("09:25", 1_080_000, 6_000)]
    folded = fold_summary(rows, 15)[0]
    assert folded["total_call_oi"] == 1_080_000          # level: last
    # true move = last level - level before the window = 1,080,000 - 990,000
    assert folded["total_call_oi_change"] == 90_000
    assert folded["total_call_oi_change"] != 24_000      # the old summed answer


def test_folded_change_matches_level_difference():
    """The invariant: change must equal the movement the levels describe."""
    rows = [_summary("09:15", 500.0, 100.0), _summary("09:25", 900.0, 50.0)]
    folded = fold_summary(rows, 15)[0]
    opening = rows[0]["total_call_oi"] - rows[0]["total_call_oi_change"]
    assert folded["total_call_oi_change"] == folded["total_call_oi"] - opening


def test_strike_fold_derives_change_but_still_sums_volume():
    """Levels -> derived, flows -> summed. Both in one row."""
    rows = [{"bucket": f"2026-09-18T{h}:00+05:30", "expiry": "X", "strike": 23000.0,
             "call_oi": lvl, "put_oi": 0.0, "call_oi_change": chg, "put_oi_change": 0.0,
             "call_ltp": 0, "put_ltp": 0, "call_volume": 5, "put_volume": 5}
            for h, lvl, chg in [("09:15", 100, 10), ("09:20", 150, 20), ("09:25", 180, 30)]]
    folded = fold_strikes(rows, 15)[0]
    assert folded["call_oi_change"] == 90       # 180 - (100 - 10)
    assert folded["call_volume"] == 15          # flows still add


# --- BUG: oi_change_pct divided by the post-change total -------------------

def test_oi_change_pct_uses_the_previous_total_as_base():
    """Dividing by the CURRENT total (which already contains the change)
    understates every move: +50% was reported as +33%."""
    payload = {"expiry": "X", "spot": 100.0, "atm_strike": 100.0, "strikes": [
        {"strike": 100.0, "call_oi": 1_500_000, "put_oi": 0,
         "call_oi_change": 500_000, "put_oi_change": 0,
         "call_ltp": 0, "put_ltp": 0, "call_volume": 0, "put_volume": 0}]}
    res = to_response(_build("X", payload, SOURCE_STORED, None))
    assert res["oi_change_pct"] == 50.0
    assert res["oi_change_pct"] != 33.33


def test_oi_change_pct_agrees_with_its_sibling_fields():
    """One payload must not carry two different answers to the same question."""
    payload = {"expiry": "X", "spot": 100.0, "atm_strike": 100.0, "strikes": [
        {"strike": 100.0, "call_oi": 1_500_000, "put_oi": 0,
         "call_oi_change": 500_000, "put_oi_change": 0,
         "call_ltp": 0, "put_ltp": 0, "call_volume": 0, "put_volume": 0}]}
    res = to_response(_build("X", payload, SOURCE_STORED, None))
    assert res["oi_change_pct"] == res["call_change_pct"]


def test_oi_change_pct_is_none_without_a_baseline():
    """`0.0%` and "undefined" are different facts."""
    empty = {"expiry": None, "spot": 0, "atm_strike": 0, "strikes": []}
    assert to_response(_build("X", empty, SOURCE_STORED, None))["oi_change_pct"] is None
