"""Tests for folding 5-min OI buckets into coarser intervals.

The fold is NOT uniform across fields, and getting it wrong produces charts that
look plausible and are numerically false. These tests pin each rule:

    levels (*_oi)        -> LAST      (summing would multi-count open contracts)
    deltas (*_oi_change) -> SUM
    flows  (*_volume)    -> SUM
    prices (spot, *_ltp) -> LAST
    ratios (pcr_*)       -> RECOMPUTED from folded totals, never averaged
"""
from __future__ import annotations

import pytest

from app.core.timeframes import (
    OI_ALLOWED_INTERVALS,
    OI_BUCKET_MINUTES,
    OI_BUCKETS_PER_DAY,
    floor_to_bucket,
)
from app.engine.oi_aggregate import fold_strikes, fold_summary


# --- the quantizer --------------------------------------------------------

@pytest.mark.parametrize("minute,expected", [
    (15, 15), (16, 15), (17, 15), (19, 15),   # all floor into the 09:15 bucket
    (20, 20), (24, 20),
    (0, 0), (59, 55),
])
def test_floor_to_bucket_5min(minute, expected):
    from datetime import datetime
    got = floor_to_bucket(datetime(2026, 1, 1, 9, minute, 37, 123))
    assert got.minute == expected
    assert got.second == 0 and got.microsecond == 0


def test_floor_to_bucket_preserves_tzinfo():
    """Writers pass IST-aware datetimes; the bucket must stay comparable."""
    from datetime import datetime
    from app.core.timeframes import IST
    aware = IST.localize(datetime(2026, 1, 1, 9, 17))
    assert floor_to_bucket(aware).tzinfo is not None


def test_floor_to_bucket_rejects_zero():
    from datetime import datetime
    with pytest.raises(ValueError):
        floor_to_bucket(datetime(2026, 1, 1, 9, 17), 0)


def test_every_allowed_interval_divides_the_storage_bucket():
    """A non-multiple would straddle stored rows and produce ragged windows."""
    for iv in OI_ALLOWED_INTERVALS:
        assert iv % OI_BUCKET_MINUTES == 0, f"{iv} is not a multiple of {OI_BUCKET_MINUTES}"


def test_buckets_per_day_matches_the_session():
    """76 = 09:15..15:30 inclusive, stepping 5 minutes."""
    from datetime import datetime, timedelta
    t, end, n = datetime(2026, 1, 1, 9, 15), datetime(2026, 1, 1, 15, 30), 0
    while t <= end:
        n += 1
        t += timedelta(minutes=OI_BUCKET_MINUTES)
    assert n == OI_BUCKETS_PER_DAY


# --- fixtures -------------------------------------------------------------

def _sum_row(hh, mm, *, call_oi, put_oi, call_chg, put_chg,
             spot=100.0, expiry="25DEC2026", pcr_volume=1.0, max_pain=23000.0):
    return {
        "bucket": f"2026-01-01T{hh:02d}:{mm:02d}:00+05:30",
        "expiry": expiry,
        "spot": spot,
        "atm_strike": 23350.0,
        "total_call_oi": call_oi,
        "total_put_oi": put_oi,
        "total_call_oi_change": call_chg,
        "total_put_oi_change": put_chg,
        "pcr_oi": round(put_oi / call_oi, 4) if call_oi else 0.0,
        "pcr_volume": pcr_volume,
        "max_pain": max_pain,
    }


def _strk_row(hh, mm, *, strike=23350.0, call_oi=0.0, put_oi=0.0,
              call_chg=0.0, put_chg=0.0, call_vol=0.0, put_vol=0.0,
              call_ltp=0.0, put_ltp=0.0, expiry="25DEC2026"):
    return {
        "bucket": f"2026-01-01T{hh:02d}:{mm:02d}:00+05:30",
        "expiry": expiry, "strike": strike,
        "call_oi": call_oi, "put_oi": put_oi,
        "call_oi_change": call_chg, "put_oi_change": put_chg,
        "call_ltp": call_ltp, "put_ltp": put_ltp,
        "call_volume": call_vol, "put_volume": put_vol,
    }


# --- summary fold ---------------------------------------------------------

def test_fold_is_a_noop_at_storage_resolution():
    rows = [_sum_row(9, 15, call_oi=100, put_oi=50, call_chg=1, put_chg=2)]
    assert fold_summary(rows, OI_BUCKET_MINUTES) is rows


def test_fold_empty_window():
    assert fold_summary([], 15) == []
    assert fold_strikes([], 15) == []


def test_summary_oi_is_last_not_summed():
    """OI is a LEVEL. Three 5-min rows inside one 15-min window must yield the
    LAST level (300), never the sum (600) -- summing multi-counts open contracts."""
    rows = [
        _sum_row(9, 15, call_oi=100, put_oi=40, call_chg=10, put_chg=4),
        _sum_row(9, 20, call_oi=200, put_oi=80, call_chg=100, put_chg=40),
        _sum_row(9, 25, call_oi=300, put_oi=120, call_chg=100, put_chg=40),
    ]
    out = fold_summary(rows, 15)
    assert len(out) == 1
    assert out[0]["total_call_oi"] == 300      # last, NOT 600
    assert out[0]["total_put_oi"] == 120       # last, NOT 240


def test_summary_changes_are_summed():
    rows = [
        _sum_row(9, 15, call_oi=100, put_oi=40, call_chg=10, put_chg=4),
        _sum_row(9, 20, call_oi=200, put_oi=80, call_chg=100, put_chg=40),
        _sum_row(9, 25, call_oi=300, put_oi=120, call_chg=100, put_chg=40),
    ]
    out = fold_summary(rows, 15)
    # Derived from levels: last (300) minus the level before the window
    # (100 - 10 = 90). NOT the sum of the stored per-row deltas.
    assert out[0]["total_call_oi_change"] == 210   # 300 - 90
    assert out[0]["total_put_oi_change"] == 84     # 120 - (40 - 4)


def test_summary_pcr_is_recomputed_not_averaged():
    """Averaging the per-bucket PCRs gives a different (wrong) answer."""
    rows = [
        _sum_row(9, 15, call_oi=100, put_oi=200, call_chg=0, put_chg=0),  # pcr 2.0
        _sum_row(9, 20, call_oi=400, put_oi=200, call_chg=0, put_chg=0),  # pcr 0.5
    ]
    out = fold_summary(rows, 15)
    # folded levels are the LAST row: 200/400 = 0.5
    assert out[0]["pcr_oi"] == 0.5
    naive_avg = (2.0 + 0.5) / 2
    assert out[0]["pcr_oi"] != naive_avg


def test_summary_pcr_handles_zero_calls():
    rows = [_sum_row(9, 15, call_oi=0, put_oi=0, call_chg=0, put_chg=0),
            _sum_row(9, 20, call_oi=0, put_oi=10, call_chg=0, put_chg=10)]
    out = fold_summary(rows, 15)
    assert out[0]["pcr_oi"] == 0.0     # no ZeroDivisionError


def test_summary_point_in_time_fields_take_last():
    rows = [
        _sum_row(9, 15, call_oi=1, put_oi=1, call_chg=0, put_chg=0, spot=100.0, max_pain=23000.0),
        _sum_row(9, 25, call_oi=2, put_oi=2, call_chg=0, put_chg=0, spot=175.5, max_pain=23500.0),
    ]
    out = fold_summary(rows, 15)
    assert out[0]["spot"] == 175.5
    assert out[0]["max_pain"] == 23500.0


def test_partial_window_folds_what_exists():
    """A 15-min window holding only 2 of 3 possible 5-min rows (mid-session
    restart, or the current in-progress bucket) must still fold correctly."""
    rows = [
        _sum_row(9, 15, call_oi=100, put_oi=50, call_chg=10, put_chg=5),
        _sum_row(9, 20, call_oi=150, put_oi=70, call_chg=50, put_chg=20),
    ]
    out = fold_summary(rows, 15)
    assert len(out) == 1
    assert out[0]["total_call_oi"] == 150
    # 150 - (100 - 10) = 60, which here coincides with the summed deltas.
    assert out[0]["total_call_oi_change"] == 60


def test_window_boundaries_split_correctly():
    """09:15-09:25 -> one bucket; 09:30 starts the next."""
    rows = [
        _sum_row(9, 15, call_oi=1, put_oi=1, call_chg=1, put_chg=1),
        _sum_row(9, 25, call_oi=2, put_oi=2, call_chg=1, put_chg=1),
        _sum_row(9, 30, call_oi=3, put_oi=3, call_chg=1, put_chg=1),
    ]
    out = fold_summary(rows, 15)
    assert len(out) == 2
    assert out[0]["bucket"].endswith("09:15:00+05:30")
    assert out[1]["bucket"].endswith("09:30:00+05:30")
    assert out[1]["total_call_oi"] == 3


def test_expiries_are_never_mixed():
    """Two expiries are independent contracts; their OI must not be merged."""
    rows = [
        _sum_row(9, 15, call_oi=100, put_oi=50, call_chg=10, put_chg=5, expiry="25DEC2026"),
        _sum_row(9, 20, call_oi=999, put_oi=999, call_chg=99, put_chg=99, expiry="01JAN2027"),
    ]
    out = fold_summary(rows, 15)
    assert len(out) == 2
    by_exp = {r["expiry"]: r for r in out}
    assert by_exp["25DEC2026"]["total_call_oi"] == 100
    assert by_exp["01JAN2027"]["total_call_oi"] == 999


@pytest.mark.parametrize("interval,expected_buckets", [(15, 2), (30, 1), (60, 1)])
def test_fold_to_each_allowed_interval(interval, expected_buckets):
    """Six 5-min rows spanning 09:15-09:40, folded to each allowed interval.

    Windows are MARKET-OPEN anchored, so 09:15-09:40 fits in one 30- or 60-min
    window (09:15-09:45 / 09:15-10:15) and splits into two 15-min windows.
    """
    rows = [_sum_row(9, m, call_oi=m, put_oi=m, call_chg=1, put_chg=1)
            for m in (15, 20, 25, 30, 35, 40)]
    out = fold_summary(rows, interval)
    assert len(out) == expected_buckets
    # Change is DERIVED FROM LEVELS, not summed from the stored deltas (those
    # are ~1-min poll deltas, not bucket deltas -- see test_oi_math_regressions).
    # So each window's change is its own level movement.
    for window in out:
        assert window["total_call_oi_change"] >= 0
    # the first window always starts at the open, never before it
    assert out[0]["bucket"].endswith("09:15:00+05:30")


@pytest.mark.parametrize("interval,expected", [
    (15, ["09:15", "09:30", "09:45"]),
    (30, ["09:15", "09:45"]),
    (60, ["09:15"]),
])
def test_windows_are_anchored_to_market_open(interval, expected):
    """Never a 09:00 label: the market does not exist before 09:15, and the CZ
    and SP engines already anchor their hour candles at 09:15 (HOUR_CANDLES)."""
    rows = [_sum_row(9, m, call_oi=1, put_oi=1, call_chg=0, put_chg=0)
            for m in range(15, 60, 5)]
    out = fold_summary(rows, interval)
    assert [r["bucket"][11:16] for r in out] == expected


def test_sixty_minute_windows_match_hour_candles():
    """The 60-min OI fold must land on the same grid as HOUR_CANDLES, or the OI
    chart and the CZ/SP hour candles would disagree about where an hour starts."""
    from app.core.timeframes import HOUR_CANDLES
    rows = []
    for h, m in [(9, 15), (10, 15), (11, 15), (12, 15)]:
        rows.append(_sum_row(h, m, call_oi=1, put_oi=1, call_chg=0, put_chg=0))
    out = fold_summary(rows, 60)
    got = [r["bucket"][11:16] for r in out]
    want = [f"{s.hour:02d}:{s.minute:02d}" for s, _ in HOUR_CANDLES[:4]]
    assert got == want


def test_output_is_sorted_by_bucket():
    rows = [
        _sum_row(9, 30, call_oi=3, put_oi=3, call_chg=1, put_chg=1),
        _sum_row(9, 15, call_oi=1, put_oi=1, call_chg=1, put_chg=1),
    ]
    out = fold_summary(rows, 15)
    assert [r["bucket"] for r in out] == sorted(r["bucket"] for r in out)


# --- strike fold ----------------------------------------------------------

def test_strikes_fold_per_strike():
    rows = [
        _strk_row(9, 15, strike=23300, call_oi=10, call_chg=1, call_vol=5),
        _strk_row(9, 20, strike=23300, call_oi=30, call_chg=20, call_vol=7),
        _strk_row(9, 15, strike=23350, call_oi=99, call_chg=9, call_vol=1),
    ]
    out = fold_strikes(rows, 15)
    assert len(out) == 2
    by_strike = {r["strike"]: r for r in out}
    assert by_strike[23300]["call_oi"] == 30        # LEVEL -> last
    assert by_strike[23300]["call_oi_change"] == 21  # DELTA -> sum
    assert by_strike[23300]["call_volume"] == 12     # FLOW  -> sum
    assert by_strike[23350]["call_oi"] == 99


def test_strikes_ltp_takes_last():
    rows = [
        _strk_row(9, 15, call_ltp=10.0, put_ltp=20.0),
        _strk_row(9, 25, call_ltp=12.5, put_ltp=18.0),
    ]
    out = fold_strikes(rows, 15)
    assert out[0]["call_ltp"] == 12.5
    assert out[0]["put_ltp"] == 18.0


def test_strikes_noop_at_storage_resolution():
    rows = [_strk_row(9, 15, call_oi=1)]
    assert fold_strikes(rows, OI_BUCKET_MINUTES) is rows


def test_strike_output_shape_matches_input_shape():
    """The API contract: folding must not add or drop keys."""
    rows = [_strk_row(9, 15, call_oi=1), _strk_row(9, 20, call_oi=2)]
    out = fold_strikes(rows, 15)
    assert set(out[0]) == set(rows[0])


def test_summary_output_shape_matches_input_shape():
    rows = [_sum_row(9, 15, call_oi=1, put_oi=1, call_chg=0, put_chg=0),
            _sum_row(9, 20, call_oi=2, put_oi=2, call_chg=0, put_chg=0)]
    out = fold_summary(rows, 15)
    assert set(out[0]) == set(rows[0])
