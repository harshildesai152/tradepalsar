"""Stock OI page API: build-up / unwinding are counted only inside [from, to]."""
import asyncio
from datetime import date, datetime, timedelta

from app.api.routes import stock_oi_analytics as api
from app.core.timeframes import IST

D = date(2026, 12, 2)


def _row(hh, mm, call, put, exp=date(2026, 12, 29)):
    b = IST.localize(datetime(2026, 12, 2, hh, mm))
    return {"bucket": b, "call_oi": call, "put_oi": put, "call_val": 0, "put_val": 0, "expiry": exp}


ROWS = [_row(9, 15, 110, 200), _row(10, 0, 150, 190), _row(11, 0, 120, 210), _row(12, 0, 130, 205)]


def _run(monkeypatch, frm, to, baseline):
    async def day(sym, td, exps):
        return ROWS

    async def base(sym, before=None):
        return baseline

    monkeypatch.setattr(api, "load_stock_option_oi_day", day)
    monkeypatch.setattr(api, "load_stock_option_oi_baseline", base)
    return asyncio.run(api.get_stock_oi(None, symbol="X", date=D.isoformat(), from_time=frm, to=to, expiries=None))


def test_full_day_counts_opening_gap(monkeypatch):
    r = _run(monkeypatch, "09:15", "15:40", {"call_oi": 100, "put_oi": 200, "expiry": date(2026, 12, 29)})
    c = r["call"]
    assert c["prevTotalOI"] == 100 and c["totalOI"] == 130
    assert c["buildUp"] + c["unwinding"] == 130 - 100  # net = end - previous close
    assert c["buildUp"] == 10 + 40 + 10 and c["unwinding"] == -30


def test_sub_range_counts_only_inside_range(monkeypatch):
    r = _run(monkeypatch, "10:30", "12:00", {"call_oi": 100, "put_oi": 200, "expiry": date(2026, 12, 29)})
    c = r["call"]
    # starts from the 10:00 observation (150), not from the previous close (100)
    assert c["buildUp"] == 10 and c["unwinding"] == -30
    assert c["prevTotalOI"] == 100  # % base stays the previous close


def test_empty_range_is_zero_change_not_whole_day(monkeypatch):
    r = _run(monkeypatch, "13:00", "13:30", {"call_oi": 100, "put_oi": 200, "expiry": date(2026, 12, 29)})
    assert r["call"]["buildUp"] == 0 and r["call"]["unwinding"] == 0
    assert r["call"]["totalOI"] == 130  # OI still as of the last observation


def test_baseline_of_expired_series_is_ignored(monkeypatch):
    r = _run(monkeypatch, "09:15", "15:40", {"call_oi": 9999, "put_oi": 9999, "expiry": date(2026, 11, 24)})
    assert r["call"]["prevTotalOI"] == 110  # day's first observation, not the expired month


def test_fut_prev_close_from_day_change():
    assert abs(api._fut_prev_close([{"ltp": 0}, {"ltp": 110.0, "price_change_pct": 10.0}]) - 100.0) < 1e-9
    assert api._fut_prev_close([]) == 0.0
