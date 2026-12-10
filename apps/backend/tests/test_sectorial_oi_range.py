"""Sector OI = sum of its stocks' per-strike OI change, in SHARES (what the Stock OI page shows)."""
from datetime import date, datetime, time

from app.engine.sector_oi_calc import build_metrics, classify_bias, intraday_points
from app.engine.stock_oi_calc import IST
from app.services.stock_oi_ingest import strikes_json

MAP = {"AAA": "IT", "BBB": "IT", "CCC": "BANK"}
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
    _row("AAA", 9, 15, {"100": [1050, 500, 0, 0]}, 100),
    _row("AAA", 15, 30, {"100": [1100, 500, 0, 0]}, 100, 101),
    _row("BBB", 9, 15, {"1000": [100, 120, 0, 0]}, 1000),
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
    s = build_metrics(rows, {"CCC": _base({"500": [100, 100, 10, 10]})}, time(9, 15), time(15, 30), MAP)["sectors"]["BANK"]
    assert s["putPct"] == 0 and s["callPct"] == 0


# --- the API loads per-strike JSON only for the rows build_metrics reads ------

def _light(rows, keep_ids):
    out = []
    for i, r in enumerate(rows):
        d = dict(r, id=i)
        if i not in keep_ids:
            d["strikes"] = None  # what load_stock_option_oi_light returns
        out.append(d)
    return out


def test_light_rows_give_identical_metrics():
    from app.engine.sector_oi_calc import needed_strike_rows

    for t_from, t_to in ((time(9, 15), time(15, 30)), (time(9, 31), time(15, 30)), (time(9, 15), time(9, 35))):
        full = build_metrics([dict(r, id=i) for i, r in enumerate(ROWS)], BASES, t_from, t_to, MAP)
        ids = set(needed_strike_rows([dict(r, id=i) for i, r in enumerate(ROWS)], t_from, t_to))
        light = build_metrics(_light(ROWS, ids), BASES, t_from, t_to, MAP)
        assert light["sectors"]["IT"] == full["sectors"]["IT"]
        assert light["series"] == full["series"]
        assert len(ids) < len(ROWS) or len(ROWS) <= 3 * 2
