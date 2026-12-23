"""The previous-day price must never be today's close (safeguard for post-close quotes),
and the sector build may load per-strike blobs only for the rows it reads."""
import copy
from datetime import date, datetime, time

import pytest

from app.engine.sector_oi_calc import build_metrics, strike_rows_needed
from app.engine.stock_oi_calc import IST, previous_close
from app.services.stock_oi_ingest import strikes_json

EXP = date(2026, 12, 29)
MAP = {"AAA": "IT", "BBB": "IT"}


def _row(sym, h, m, call, put, spot, prev, val=1.0):
    return {"symbol": sym, "bucket": datetime(2026, 12, 23, h, m, tzinfo=IST),
            "call_oi": call, "put_oi": put, "strikes": strikes_json({"100": [call, put, 1, 1]}),
            "expiry": EXP, "spot": spot, "spot_prev": prev, "fut": spot, "call_val": val, "put_val": val}


# 15:30 is written by the closing pass; here its quote already carries today's close.
DAY = [
    _row("AAA", 9, 15, 1000, 500, 101, 100),
    _row("AAA", 12, 0, 1100, 700, 102, 100),
    _row("AAA", 14, 0, 1200, 800, 103, 100),
    _row("AAA", 15, 30, 1300, 900, 104, 104),
]
BASE = {"AAA": {"strikes": strikes_json({"100": [1000, 500, 0, 0]}), "expiry": EXP}}


def test_closing_row_does_not_replace_the_previous_close():
    assert previous_close(DAY, "spot_prev") == 100


def test_one_odd_quote_is_outvoted():
    rows = copy.deepcopy(DAY)
    rows[0]["spot_prev"] = 97
    assert previous_close(rows, "spot_prev") == 100


def test_rebuilt_rows_do_not_outvote_live_ones():
    rebuilt = [_row("AAA", 10, m, 1, 1, 101, 104, val=0.0) for m in range(30)]
    assert previous_close(DAY + rebuilt, "spot_prev") == 100
    assert previous_close(rebuilt, "spot_prev") == 104


def test_unavailable_rather_than_todays_close():
    assert previous_close(DAY[-1:], "spot_prev") is None
    assert previous_close([], "spot_prev") is None


def test_sector_price_move_and_bias_survive_the_close():
    s = build_metrics(copy.deepcopy(DAY), BASE, time(9, 15), time(15, 30), MAP)["sectors"]["IT"]
    assert s["priceChgPct"] == pytest.approx(4.0)
    assert s["bias"] == "LONG"  # put +80 % vs call +30 %, price up; was NEUTRAL at 0 %


@pytest.mark.parametrize("t_from,t_to", [
    (time(9, 15), time(15, 30)), (time(12, 30), time(15, 30)),
    (time(12, 30), time(13, 0)), (time(9, 20), time(9, 30)), (time(9, 15), time(9, 16)),
])
@pytest.mark.parametrize("bases", [BASE, {}])
def test_build_is_identical_with_only_the_needed_blobs(t_from, t_to, bases):
    full = copy.deepcopy(DAY) + [
        _row("BBB", 9, 40, 50, 60, 10, 11), _row("BBB", 13, 0, 70, 40, 12, 11), _row("ZZZ", 13, 0, 7, 4, 12, 11)]
    light = copy.deepcopy(full)
    need = {(r["symbol"], r["bucket"]) for r in strike_rows_needed(light, t_from, t_to, MAP)}
    assert ("ZZZ", light[-1]["bucket"]) not in need
    for r in light:
        if (r["symbol"], r["bucket"]) not in need:
            r["strikes"] = None
    assert build_metrics(light, bases, t_from, t_to, MAP) == build_metrics(full, bases, t_from, t_to, MAP)
