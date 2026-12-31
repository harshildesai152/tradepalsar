"""/api/stock-series starts at 09:15 with the previous close until that minute has a reading."""
from __future__ import annotations

import asyncio
from datetime import date, datetime

import pytest

from app.api.routes import stock_oi_analytics as api
from app.core.timeframes import IST
from app.services.stock_oi_ingest import strikes_json

DAY, EXP = date(2026, 12, 30), date(2027, 1, 25)


def _row(h, m, call, put):
    return {"bucket": IST.localize(datetime(2026, 12, 30, h, m)), "call_oi": call, "put_oi": put, "expiry": EXP,
            "strikes": strikes_json({"100": [call, put, 1, 1]}), "spot": 100.0, "fut": 101.0, "spot_prev": 99.0, "fut_prev": 100.0}


@pytest.fixture
def series(monkeypatch):
    def ask(rows, baseline=True, since=None):
        async def rows_for(sym, day, exp):
            return DAY, rows

        async def base(sym, before):
            return {"strikes": strikes_json({"100": [1000, 500, 1, 1]}), "expiry": EXP, "trade_date": date(2026, 12, 29)} if baseline else None

        async def none(*a, **k):
            return None

        monkeypatch.setattr(api, "_rows_for", rows_for)
        monkeypatch.setattr(api, "load_stock_option_oi_baseline", base)
        monkeypatch.setattr(api, "_sector_day", none)
        monkeypatch.setattr(api, "_hydrate", none)
        monkeypatch.setattr(api, "_focus", lambda *a: None)
        return asyncio.run(api.get_stock_series(None, "TCS", since, None, "2026-12-30"))

    return ask


def test_a_day_read_from_0920_starts_at_the_previous_close(series):
    d = series([_row(9, 20, 1100, 560), _row(9, 26, 1200, 580)])
    assert [(p["t"], p["callOI"], p["putOI"], p["price"]) for p in d["points"]] == [
        ("09:15", 1000, 500, None), ("09:20", 1100, 560, 100.0), ("09:26", 1200, 580, 100.0)]
    assert d["snapshots"] == 2                              # stored readings only: the page counts with it
    assert [p["t"] for p in series([_row(9, 20, 1100, 560), _row(9, 26, 1200, 580)], since="09:20")["points"]] == ["09:26"]


def test_nothing_is_added_to_a_real_open_a_late_start_or_an_unknown_close(series):
    assert [p["t"] for p in series([_row(9, 15, 1001, 500)])["points"]] == ["09:15"]
    assert [p["t"] for p in series([_row(11, 50, 1100, 560)])["points"]] == ["11:50"]
    assert [p["t"] for p in series([_row(9, 20, 1100, 560)], baseline=False)["points"]] == ["09:20"]
