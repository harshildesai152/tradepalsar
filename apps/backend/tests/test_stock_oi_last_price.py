"""Minutes rebuilt after 15:30 have OI but no share price (Dec 30 2026: the cards showed n/a)."""
import asyncio
from datetime import date, datetime, timedelta

from app.engine.stock_oi_calc import IST, last_price

T = datetime(2026, 12, 30, 15, 28, tzinfo=IST)


def _rows(*spots):
    return [{"bucket": T + timedelta(minutes=i), "spot": s} for i, s in enumerate(spots)]


def test_the_last_price_stands_for_minutes_without_a_trade():
    assert last_price(_rows(1220.0, 1220.7, *[0.0] * 15), "spot") == 1220.7
    assert last_price(_rows(1220.0, 1221.0), "spot") == 1221.0


def test_an_old_price_is_not_passed_off_as_the_latest():
    assert last_price(_rows(1220.7, *[0.0] * 25), "spot") == 0.0
    assert last_price(_rows(0.0, 0.0), "spot") == 0.0
    assert last_price([], "spot") == 0.0


def test_history_is_asked_until_the_close():
    from app.data.angel_one import AngelOneDataSource

    asked = []

    class Pool:
        async def execute(self, name, fn, **_):
            class Client:
                def __getattr__(self, _):
                    return lambda params: asked.append((name, params["todate"])) or {"status": True, "data": []}
            return fn(Client())

    src = AngelOneDataSource.__new__(AngelOneDataSource)
    src._stk_opt_chains = {"RELIANCE": {"expiry": "25JAN2027", "rows": [{"token": "1", "strike": 1200.0, "type": "CE"}]}}
    src._instruments = [type("I", (), {"symbol": "RELIANCE", "token": "2", "fut_token": "3"})()]
    src._general_pool = Pool()

    async def ready():
        return None

    src._ensure_stock_option_index, src._stk_opt_idle = ready, {}
    asyncio.run(src.fetch_stock_option_oi_history("RELIANCE", date(2026, 12, 30), 15 * 60 + 45))
    asyncio.run(src.fetch_futures_minutes("RELIANCE", date(2026, 12, 30), 15 * 60 + 45))
    assert [n for n, _ in asked] == ["getOIData", "getCandleData"]
    assert {t for _, t in asked} == {"2026-12-30 15:45"}


def _read(monkeypatch, last_minute, closes):
    from app.api.routes import stock_oi_analytics as api

    day = date(2026, 12, 30)
    rows = [{"bucket": datetime(2026, 12, 30, 15, m, tzinfo=IST), "spot": s, "fut": 2483.6}
            for m, s in ((20, 2508.0), (last_minute, 2435.0))]

    async def stored(*_):
        return rows

    async def official(asked):
        assert asked == day
        if isinstance(closes, Exception):
            raise closes
        return closes

    monkeypatch.setattr(api, "load_stock_option_oi_day_light", stored)
    monkeypatch.setattr(api.day_close, "load", official)
    got = asyncio.run(api._rows_for("TCS", day, []))[1]
    assert rows[-1]["spot"] == 2435.0 and got[-1]["fut"] == 2483.6   # stored rows and the future stay
    return [r["spot"] for r in got]


def test_the_sessions_last_price_is_the_official_close(monkeypatch):
    assert _read(monkeypatch, 45, {"TCS": 2432.4}) == [2508.0, 2432.4]


def test_without_an_official_close_the_stored_price_stays(monkeypatch):
    for closes in ({}, {"INFY": 1.0}, RuntimeError("db")):
        assert _read(monkeypatch, 45, closes) == [2508.0, 2435.0]
    # collected only until 15:25: that reading is not the close
    assert _read(monkeypatch, 25, {"TCS": 2432.4}) == [2508.0, 2435.0]
