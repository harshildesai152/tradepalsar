"""Sector OI = sum of its stocks' per-strike OI change, in SHARES (what the Stock OI page shows)."""
from datetime import date, datetime, time

from app.engine.sector_oi_calc import build_metrics, classify_bias, intraday_points
from app.engine.stock_oi_calc import IST
from app.services.stock_oi_ingest import strikes_json

MAP = {"AAA": "IT", "BBB": "IT", "CCC": "BANKING"}
D = date(2026, 12, 2)
EXP = date(2026, 12, 29)


def _row(sym, h, m, strikes, spot, spot_prev=None):
    c = sum(v[0] for v in strikes.values())
    p = sum(v[1] for v in strikes.values())
    return {
        "symbol": sym, "bucket": datetime(2026, 12, 2, h, m, tzinfo=IST),
        "call_oi": c, "put_oi": p, "strikes": strikes_json(strikes), "expiry": EXP,
        "spot": spot, "spot_prev": spot_prev or spot, "fut": spot,
    }


def _base(strikes):
    return {"strikes": strikes_json(strikes), "expiry": EXP}


# AAA: price 100. Prev: call 1000, put 500. Now: call 1100 (+10%), put 500.
# BBB: price 1000. Prev: call 100, put 100.  Now: call 100, put 150 (+50% in shares).
ROWS = [
    _row("AAA", 9, 15, {"100": [1050, 500, 0, 0]}, 100, 101),
    _row("AAA", 15, 30, {"100": [1100, 500, 0, 0]}, 100, 101),
    _row("BBB", 9, 15, {"1000": [100, 120, 0, 0]}, 1000, 990),
    _row("BBB", 15, 30, {"1000": [100, 150, 0, 0]}, 1000, 990),
]
BASES = {"AAA": _base({"100": [1000, 500, 0, 0]}), "BBB": _base({"1000": [100, 100, 0, 0]})}


def test_sector_is_sum_of_stock_oi_in_shares_not_average_of_pcts():
    s = build_metrics(ROWS, BASES, time(9, 15), time(15, 30), MAP)["sectors"]["IT"]
    # totals are the plain sum of the stocks' OI (no price multiplier)
    assert s["callPrev"] == 1000 + 100 and s["callCur"] == 1100 + 100
    assert s["putPrev"] == 500 + 100 and s["putCur"] == 500 + 150
    # call: +100 / 1100 = 9.09 %   (average of stock % would be (10 + 0) / 2 = 5 %)
    assert abs(s["callPct"] - 100 / 11) < 1e-9
    # put: +50 / 600 = 8.33 %      (average of stock % would be (0 + 50) / 2 = 25 %)
    assert abs(s["putPct"] - 50 / 6) < 1e-9
    assert s["stocks"] == 2 and s["baselineFallback"] == []


def test_sector_price_change_still_uses_prices():
    s = build_metrics(ROWS, BASES, time(9, 15), time(15, 30), MAP)["sectors"]["IT"]
    # AAA at 100 vs prev close 101, BBB at 1000 vs 990; weights = price x prev OI shares
    w_a, w_b = 100 * 1500, 1000 * 200
    exp = (w_a * (100 / 101 - 1) + w_b * (1000 / 990 - 1)) * 100 / (w_a + w_b)
    assert abs(s["priceChgPct"] - exp) < 1e-9


def test_later_range_counts_only_change_inside_it():
    s = build_metrics(ROWS, BASES, time(12, 0), time(15, 30), MAP)["sectors"]["IT"]
    # 09:15 -> 15:30 only: AAA call +50 shares
    assert s["callBuildup"] == 50 and s["callUnwinding"] == 0
    assert s["callPrev"] == 1000 + 100  # % base stays the previous close


def test_intraday_last_point_equals_net_and_stocks_forward_fill():
    m = build_metrics(ROWS, BASES, time(9, 15), time(15, 30), MAP)
    pts = intraday_points(m, "IT", D, time(9, 15), time(15, 30), step=3)
    s = m["sectors"]["IT"]
    assert pts[-1]["call"] == round(s["callBuildup"] + s["callUnwinding"], 2)
    # 09:18: no new row -> each stock keeps its 09:15 value (rows are stamped at
    # the minute they arrived, so stocks never share one bucket)
    assert pts[1]["put"] == pts[0]["put"] and pts[1]["put"] is not None
    assert pts[-1]["t"] == "15:30"


def test_intraday_null_only_before_first_row_and_ends_on_newest_row():
    rows = [
        _row("AAA", 9, 31, {"100": [1050, 500, 0, 0]}, 100),
        _row("BBB", 9, 44, {"1000": [100, 150, 0, 0]}, 1000),
    ]
    m = build_metrics(rows, BASES, time(9, 15), time(15, 30), MAP)
    pts = intraday_points(m, "IT", D, time(9, 15), time(15, 30), step=5)
    by_t = {p["t"]: p for p in pts}
    assert by_t["09:30"]["call"] is None          # nobody reported yet
    assert by_t["09:35"]["call"] == 50             # AAA from 09:31, BBB still at start
    assert pts[-1]["t"] == "09:44"                 # newest row, not a padded grid point
    assert pts[-1]["put"] == 50


def test_the_day_opens_at_the_previous_close():
    def points(minute, t_from=time(9, 15)):
        rows = [_row("AAA", 9, minute, {"100": [1050, 500, 0, 0]}, 100)]
        return intraday_points(build_metrics(rows, BASES, t_from, time(15, 30), MAP), "IT", D, t_from, time(15, 30), step=5)

    assert [(p["t"], p["call"]) for p in points(19)] == [("09:15", 0.0), ("09:19", 50)]
    assert points(45)[0]["call"] is None                    # nothing until 09:45: that is a gap, not a flat line
    assert points(28, time(9, 20))[0]["call"] is None       # a later range does not start at the previous close


def test_bias_needs_price_agreement():
    assert classify_bias(5, 1, 0.5) == "LONG"
    assert classify_bias(5, 1, -0.5) == "NEUTRAL"   # put build-up while falling: mixed
    assert classify_bias(1, 6, -0.4) == "SHORT"
    assert classify_bias(0.5, 0.2, 1.0) == "NEUTRAL"  # OI gap too small
    assert classify_bias(None, 1, 1) == "NEUTRAL"


def test_premium_rise_alone_is_not_oi_change():
    # Same OI, put premium doubles on a falling day: the old INR-premium math
    # showed this as Put build-up; OI in shares must show 0 change.
    rows = [
        _row("CCC", 9, 15, {"500": [100, 100, 10, 10]}, 500),
        _row("CCC", 15, 30, {"500": [100, 100, 5, 20]}, 490, 500),
    ]
    s = build_metrics(rows, {"CCC": _base({"500": [100, 100, 10, 10]})}, time(9, 15), time(15, 30), MAP)["sectors"]["BANKING"]
    assert s["putPct"] == 0 and s["callPct"] == 0


# ---------------------------------------------------------------------------
# Custom (short) time ranges. The all-stocks sweep stamps each stock at the
# minute ITS quotes arrived, so a "Last 5 / 10 / 15 mins" window holds a row for
# only some of them. Every stock must still count, on its full previous-close
# base; a stock that did not report simply did not move.
# ---------------------------------------------------------------------------

STAGGER_MAP = {"AAA": "IT", "BBB": "IT", "CCC": "IT"}


def _stagger_rows():
    """AAA reports at :02, BBB at :07, CCC at :12 - never in the same bucket."""
    plan = [
        (9, 15, (1000, 1000), (2000, 2000), (3000, 3000)),
        (9, 45, (1020, 1050), (2010, 2100), (3050, 3150)),
        (10, 2, (1040, 1100), None, None),
        (10, 7, (1040, 1100), (2030, 2200), None),
        (10, 12, None, (2030, 2200), (3100, 3300)),
        (10, 27, (1060, 1180), (2040, 2260), (3140, 3420)),
    ]
    out = []
    for h, m, *vals in plan:
        for sym, v in zip(("AAA", "BBB", "CCC"), vals):
            if v:
                out.append(_row(sym, h, m, {"100": [v[0], v[1], 0, 0]}, 100))
    out.sort(key=lambda r: r["bucket"])
    return out


STAGGER_BASES = {
    "AAA": _base({"100": [1000, 1000, 0, 0]}),
    "BBB": _base({"100": [2000, 2000, 0, 0]}),
    "CCC": _base({"100": [3000, 3000, 0, 0]}),
}
STAGGER_PUT_BASE = 1000 + 2000 + 3000


def test_short_range_keeps_every_stock_and_its_full_pct_base():
    # 10:00-10:10 holds a row for AAA (10:02, 10:07) and BBB (10:07) but not CCC.
    s = build_metrics(_stagger_rows(), STAGGER_BASES, time(10, 0), time(10, 10), STAGGER_MAP)["sectors"]["IT"]
    assert s["stocks"] == 3                      # CCC is not dropped
    assert s["putPrev"] == STAGGER_PUT_BASE      # ... so the % base is the whole sector
    # AAA 1050 -> 1100 (+50), BBB 2100 -> 2200 (+100), CCC did not report (0)
    assert s["putBuildup"] == 150 and s["putUnwinding"] == 0
    assert abs(s["putPct"] - 150 / 6000 * 100) < 1e-9


def test_range_with_no_snapshot_is_flat_not_empty():
    # 10:13-10:20 straddles no sweep at all: the sector is unchanged, not missing.
    s = build_metrics(_stagger_rows(), STAGGER_BASES, time(10, 13), time(10, 20), STAGGER_MAP)["sectors"]["IT"]
    assert s["stocks"] == 3
    assert s["putPrev"] == STAGGER_PUT_BASE and s["callPrev"] == STAGGER_PUT_BASE
    assert s["putBuildup"] == 0 and s["putUnwinding"] == 0
    assert s["putPct"] == 0 and s["callPct"] == 0


def test_each_range_reports_only_its_own_movement():
    rows = _stagger_rows()
    day = build_metrics(rows, STAGGER_BASES, time(9, 15), time(15, 30), STAGGER_MAP)["sectors"]["IT"]
    win = build_metrics(rows, STAGGER_BASES, time(10, 0), time(10, 30), STAGGER_MAP)["sectors"]["IT"]
    # whole day: 1180 + 2260 + 3420 - 6000 = +860
    assert day["putBuildup"] + day["putUnwinding"] == 860
    # 10:00 onwards starts from the 09:45 snapshot: 6300 -> 6860 = +560
    assert win["putBuildup"] + win["putUnwinding"] == 560
    assert win["putPrev"] == day["putPrev"] == STAGGER_PUT_BASE  # same base, different numerator


def test_price_change_is_measured_over_the_selected_range():
    rows = [
        _row("AAA", 9, 15, {"100": [1000, 1000, 0, 0]}, 100, 100),
        _row("AAA", 10, 0, {"100": [1000, 1000, 0, 0]}, 110, 100),
        _row("AAA", 10, 30, {"100": [1000, 1000, 0, 0]}, 121, 100),
    ]
    bases = {"AAA": _base({"100": [1000, 1000, 0, 0]})}
    day = build_metrics(rows, bases, time(9, 15), time(15, 30), {"AAA": "IT"})["sectors"]["IT"]
    win = build_metrics(rows, bases, time(10, 15), time(15, 30), {"AAA": "IT"})["sectors"]["IT"]
    assert abs(day["priceChgPct"] - 21.0) < 1e-9   # 121 vs the previous close, 100
    assert abs(win["priceChgPct"] - 10.0) < 1e-9   # 121 vs 110, the 10:00 snapshot


def test_intraday_chart_matches_the_overview_on_a_short_range():
    m = build_metrics(_stagger_rows(), STAGGER_BASES, time(10, 0), time(10, 30), STAGGER_MAP)
    pts = intraday_points(m, "IT", date(2026, 12, 2), time(10, 0), time(10, 30), step=5)
    s = m["sectors"]["IT"]
    assert pts[-1]["put"] == round(s["putBuildup"] + s["putUnwinding"], 2)
    assert pts[-1]["call"] == round(s["callBuildup"] + s["callUnwinding"], 2)


def test_intraday_chart_is_empty_when_no_snapshot_falls_in_the_range():
    m = build_metrics(_stagger_rows(), STAGGER_BASES, time(10, 13), time(10, 20), STAGGER_MAP)
    assert intraday_points(m, "IT", date(2026, 12, 2), time(10, 13), time(10, 20), step=5) == []


def test_latest_is_the_days_newest_snapshot_whatever_range_is_asked():
    """The page's timeline ends at `latest`. With as_of (which follows `to`) an end moved
    back to 10:50 could never be moved forward again."""
    full = build_metrics(ROWS, BASES, time(9, 15), time(15, 30), MAP)
    early = build_metrics(ROWS, BASES, time(9, 15), time(10, 50), MAP)
    assert full["latest"] == full["as_of"] == early["latest"]
    assert early["as_of"].astimezone(IST).strftime("%H:%M") == "09:15"
