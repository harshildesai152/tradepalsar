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
        async def execute(self, name, fn):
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

    async def low(threshold=0):
        return False

    src._ensure_stock_option_index, src.rest_budget_low = ready, low
    asyncio.run(src.fetch_stock_option_oi_history("RELIANCE", date(2026, 12, 30), 15 * 60 + 45))
    assert [n for n, _ in asked] == ["getOIData", "getCandleData", "getCandleData"]
    assert {t for _, t in asked} == {"2026-12-30 15:45"}
