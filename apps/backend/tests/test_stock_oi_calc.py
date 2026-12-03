"""Stock-level OI math: per strike vs ONE reference, never summed bucket by bucket."""
from datetime import date, datetime, time

from app.engine.stock_oi_calc import IST, range_summary, resolve_baseline, strike_changes
from app.services.stock_oi_ingest import strikes_json

EXP = date(2026, 12, 29)


def _row(hh, mm, strikes, exp=EXP):
    return {
        "bucket": datetime(2026, 12, 2, hh, mm, tzinfo=IST),
        "call_oi": sum(v[0] for v in strikes.values()),
        "put_oi": sum(v[1] for v in strikes.values()),
        "strikes": strikes_json(strikes), "expiry": exp,
    }


BASE = {"strikes": strikes_json({"100": [60, 100, 0, 0], "110": [40, 100, 0, 0]}), "expiry": EXP}
ROWS = [
    _row(9, 15, {"100": [70, 100, 0, 0], "110": [40, 100, 0, 0]}),
    _row(10, 0, {"100": [90, 100, 0, 0], "110": [60, 90, 0, 0]}),
    _row(11, 0, {"100": [60, 120, 0, 0], "110": [40, 90, 0, 0]}),   # intraday noise reverts
    _row(12, 0, {"100": [80, 110, 0, 0], "110": [30, 95, 0, 0]}),
]


def test_full_day_per_strike_vs_previous_close():
    s = range_summary(ROWS, BASE, time(9, 15), time(15, 30))
    c = s["call"]
    assert c["prevTotalOI"] == 100 and c["totalOI"] == 110
    assert c["buildUp"] == 20 and c["unwinding"] == -10       # strike 100 +20, strike 110 -10
    assert c["net"] == c["buildUp"] + c["unwinding"] == c["totalOI"] - c["prevTotalOI"]
    assert abs(c["changePct"] - 10.0) < 1e-9
    assert s["baseline_source"] == "prev_close"
    assert s["as_of"].strftime("%H:%M") == "12:00"


def test_noise_is_not_counted_as_buildup():
    # Bucket-by-bucket summing would report call build-up 20+20+... ; per strike it is 20.
    s = range_summary(ROWS, BASE, time(9, 15), time(15, 30))
    assert s["call"]["buildUp"] == 20


def test_sub_range_starts_from_last_snapshot_before_it():
    s = range_summary(ROWS, BASE, time(10, 30), time(12, 0))
    c = s["call"]  # from 10:00 (90, 60) to 12:00 (80, 30)
    assert c["buildUp"] == 0 and c["unwinding"] == -40
    assert c["prevTotalOI"] == 100


def test_empty_range_returns_none():
    assert range_summary(ROWS, BASE, time(13, 0), time(13, 30)) is None


def test_expired_series_baseline_is_ignored():
    stale = {"strikes": BASE["strikes"], "expiry": date(2026, 11, 24)}
    prev, source = resolve_baseline(stale, ROWS)
    assert source == "first_snapshot" and prev["100"][0] == 70


def test_pcr_and_new_strike_counts_as_buildup():
    b, u = strike_changes({"100": [5, 0], "120": [7, 0]}, {"100": [5, 0]}, "call")
    assert (b, u) == (7, 0)
    s = range_summary(ROWS, BASE, time(9, 15), time(15, 30))
    assert abs(s["pcr"] - 205 / 110) < 1e-9
