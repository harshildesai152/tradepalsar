"""Stock-level OI math: per strike vs ONE reference, never summed bucket by bucket."""
from datetime import date, datetime, time

from app.engine.stock_oi_calc import IST, previous_session, range_summary, resolve_baseline, strike_changes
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


# --- previous close must be from the PREVIOUS session (Dec 4 2026 bug) -------
# ROWS are on Wed 2026-12-02, so the only valid close is Tue 2026-12-01.

def test_previous_session_skips_weekends_and_holidays():
    assert previous_session(date(2026, 12, 7), frozenset()) == date(2026, 12, 4)   # Mon -> Fri
    assert previous_session(date(2026, 12, 2), frozenset()) == date(2026, 12, 1)
    assert previous_session(date(2026, 12, 28), frozenset({date(2026, 12, 25)})) == date(2026, 12, 24)


def test_close_from_previous_session_is_used():
    prev, source = resolve_baseline({**BASE, "trade_date": date(2026, 12, 1)}, ROWS)
    assert source == "prev_close" and prev["100"][0] == 60


def test_stale_close_two_sessions_old_is_not_used():
    # Dec 1 close missing -> newest stored is Nov 30 (Mon). Using it would make every
    # change wrong while the totals still look right; fall back and flag instead.
    prev, source = resolve_baseline({**BASE, "trade_date": date(2026, 11, 30)}, ROWS)
    assert source == "first_snapshot" and prev["100"][0] == 70
    s = range_summary(ROWS, {**BASE, "trade_date": date(2026, 11, 30)}, time(9, 15), time(15, 30))
    assert s["baseline_source"] == "first_snapshot"
    assert s["call"]["totalOI"] == 110            # totals unaffected
    assert s["call"]["prevTotalOI"] == 110        # first snapshot (70 + 40) is the base
