"""Sectorial OI range math matches /api/stock-oi: only OI change inside [from, to] counts."""
from datetime import date, datetime, time

from app.api.routes.sectorial_oi import IST, STOCK_SECTOR_MAP, _build_metrics

SYM = next(iter(STOCK_SECTOR_MAP))
SEC = STOCK_SECTOR_MAP[SYM]
D = date(2026, 12, 2)


def _row(h, m, c, p):
    return {"symbol": SYM, "bucket": datetime(2026, 12, 2, h, m, tzinfo=IST), "call_oi": c, "put_oi": p}


ROWS = [_row(9, 15, 110, 200), _row(12, 0, 150, 260), _row(15, 30, 140, 300)]
BASES = {SYM: {"call_oi": 100, "put_oi": 200}}


def test_full_day_counts_from_previous_close():
    s = _build_metrics(D, time(9, 15), time(15, 40), ROWS, BASES)["sectors"][SEC]
    assert (s["callPrev"], s["callCur"], s["putCur"]) == (100, 140, 300)


def test_later_range_counts_only_change_inside_it():
    s = _build_metrics(D, time(13, 0), time(15, 40), ROWS, BASES)["sectors"][SEC]
    # 12:00 -> 15:30: call 150 -> 140, put 260 -> 300; prev stays the previous close
    assert (s["callPrev"], s["callCur"], s["putCur"]) == (100, 90, 240)
    assert (s["callUnwinding"], s["putBuildup"]) == (-10, 40)
