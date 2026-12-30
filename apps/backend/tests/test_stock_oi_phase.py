"""Phases of the Stock OI Overview: engine/stock_oi_phase.py."""
from datetime import datetime

import pytest

from app.engine.stock_oi_calc import IST
from app.engine.stock_oi_phase import PHASE_CONFIG, classify, phase_blocks, phase_minutes


def row(hhmm, call=1000.0, put=1000.0, fut=100.0, spot=99.0):
    h, m = map(int, hhmm.split(":"))
    return {"bucket": datetime(2026, 12, 30, h, m, tzinfo=IST), "call_oi": call, "put_oi": put, "fut": fut, "spot": spot}


@pytest.mark.parametrize("fut,call,put,phase", [
    (101, 1010, 1000, "CALL_BU"),
    (99, 990, 1000, "CALL_UW"),
    (99, 1000, 1010, "PUT_BU"),
    (101, 1000, 990, "PUT_UW"),
    (100, 1010, 1010, "NEUTRAL"),        # price flat
    (100.02, 1010, 1000, "NEUTRAL"),     # price move below the threshold
    (101, 1000.5, 1000, "NEUTRAL"),      # OI move below the threshold
    (101, 1000, 1010, "NEUTRAL"),        # price up with Put OI up has no name in the rule
    (99, 980, 1010, "CALL_UW"),          # both fit: the larger move wins
    (99, 988, 1010, "NEUTRAL"),          # both fit, about the same size
])
def test_rule(fut, call, put, phase):
    assert classify(row("09:15"), row("09:30", call, put, fut), PHASE_CONFIG)["phase"] == phase


def test_price_falls_back_to_the_stock_and_is_never_invented():
    a, b = row("09:15", fut=None, spot=100), row("09:30", call=1010, fut=101, spot=102)
    assert classify(a, b, PHASE_CONFIG)["price"] == 2.0            # both have a stock price, only one a futures price
    assert classify(row("09:15", fut=0, spot=0), b, PHASE_CONFIG) == {"phase": "NEUTRAL", "price": None, "call": 1.0, "put": 0.0}


def test_blocks_do_not_depend_on_how_often_a_stock_is_read():
    minute = [row(f"{m // 60:02d}:{m % 60:02d}", call=1000 + m - 555, fut=100 + (m - 555) / 100) for m in range(555, 616)]
    sparse = [r for i, r in enumerate(minute) if i % 5 == 0]
    a, b = phase_blocks(minute), phase_blocks(sparse)
    assert [(x["from"], x["to"], x["phase"]) for x in a] == [
        ("09:15", "09:30", "CALL_BU"), ("09:30", "09:45", "CALL_BU"), ("09:45", "10:00", "CALL_BU"), ("10:00", "10:15", "CALL_BU")]
    assert a == b
    assert not a[-1]["running"]
    assert phase_minutes(a) == {"CALL_BU": 60, "CALL_UW": 0, "PUT_BU": 0, "PUT_UW": 0, "NEUTRAL": 0}


def test_running_block_and_uneven_minutes():
    rows = [row("09:17"), row("09:22", call=1010, fut=101), row("09:33", call=1030, fut=102)]
    assert [(x["from"], x["to"], x["running"]) for x in phase_blocks(rows)] == [("09:17", "09:30", False), ("09:30", "09:33", True)]


def test_a_stopped_feed_leaves_a_hole():
    rows = [row("09:15"), row("09:29", call=1010, fut=101), row("11:05", call=1500, fut=90), row("11:14", call=1400, fut=89)]
    # nothing between 09:30 and 11:00, and the jump over the gap is not called a phase of 11:00
    assert [(x["from"], x["to"], x["phase"]) for x in phase_blocks(rows)] == [("09:15", "09:30", "CALL_BU"), ("11:05", "11:14", "CALL_UW")]
    assert phase_blocks(rows[:1]) == [] and phase_blocks([]) == []
