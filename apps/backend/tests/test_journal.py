"""Journal: P&L is booked on the exit day, partial exits, options expiring at 0, setups."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app.api.routes import journal
from app.core.security import create_access_token
from app.db import models
from app.db.session import dispose_engine, get_sessionmaker, init_models
from app.main import app

UID, EMAIL = 871, "journal@example.com"


@pytest.fixture
async def call():
    from app.api.routes.auth import get_current_user
    saved = app.dependency_overrides.pop(get_current_user, None)
    await init_models()
    async with get_sessionmaker()() as s:
        for t in (models.JournalLeg, models.JournalTrade, models.JournalSetup, models.JournalStore):
            await s.execute(delete(t))
        await s.execute(delete(models.User).where(models.User.id == UID))
        s.add(models.User(id=UID, email=EMAIL, name="J", password_hash="x", is_active=True,
                          created_at=datetime.now(timezone.utc) - timedelta(days=30)))
        await s.commit()
    hdr = {"Authorization": f"Bearer {create_access_token(UID, EMAIL)}"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=hdr) as c:
        async def req(method, path, status=200, **kw):
            r = await c.request(method, "/api/journal" + path, **kw)
            assert r.status_code == status, r.text
            return r.json().get("data")
        yield req
    if saved:
        app.dependency_overrides[get_current_user] = saved
    await dispose_engine()


def leg(action, when, qty, price, fee=0):
    return {"action": action, "datetime": f"{when}:00+05:30", "qty": qty, "price": price, "fee": fee}


def body(symbol, legs, direction="LONG", market="OPTION", **kw):
    return {"market": market, "symbol": symbol, "direction": direction, "legs": legs, **kw}


async def test_stats_use_the_day_a_trade_was_closed(call):
    # logged today, taken in November: created_at must not decide the day
    await call("POST", "/trades", 201, json=body("A", [leg("BUY", "2026-11-16T10:00", 100, 10), leg("SELL", "2026-11-18T11:00", 100, 40, 50)], stopLoss=5, tags=["ORB"]))
    await call("POST", "/trades", 201, json=body("B", [leg("SELL", "2026-11-18T10:00", 50, 20), leg("BUY", "2026-11-18T12:00", 50, 30)], "SHORT", mistakes=["FOMO entry"], tags=["ORB"]))
    await call("POST", "/trades", 201, json=body("C", [leg("BUY", "2026-11-19T10:00", 10, 20), leg("SELL", "2026-11-19T10:30", 10, 20)]))
    await call("POST", "/trades", 201, json=body("D", [leg("BUY", "2026-11-20T10:00", 10, 20)], tags=["ORB"]))
    d = await call("GET", "/stats")
    s = d["summary"]
    assert d["dailyPnl"] == [{"date": "2026-11-18", "pnl": 2450.0}, {"date": "2026-11-19", "pnl": 0.0}]
    assert (s["wins"], s["losses"], s["flat"], s["openPositions"], s["totalTrades"]) == (1, 1, 1, 1, 4)
    assert s["netPnl"] == 2450 and s["winRate"] == 33.33 and s["profitFactor"] == 5.9
    assert s["expectancy"] == 816.67            # net / closed trades
    assert s["avgRR"] == 5.9                    # 2950 / (5 x 100); trades without a stop do not count
    assert s["disciplineScore"] == 66.67 and s["bestStreak"] == 1
    orb = next(x for x in d["strategyPerformance"] if x["strategy"] == "ORB")
    assert (orb["trades"], orb["winRate"]) == (3, 50.0)      # the open trade does not lower the win rate
    one = await call("GET", "/stats", params={"from": "2026-11-18", "to": "2026-11-18"})
    assert one["summary"]["totalTrades"] == 2
    listed = await call("GET", "/trades", params={"from": "2026-11-19"})
    assert [t["symbol"] for t in listed["trades"]] == ["D", "C"]
    await call("GET", "/stats", 422, params={"from": "yesterday"})


def test_partly_closed_trade_books_the_closed_part():
    at = datetime(2026, 11, 18, 5, tzinfo=timezone.utc)
    L = lambda a, q, p, f=0: SimpleNamespace(action=a, qty=q, price=p, fee=f, occurred_at=at)
    t = SimpleNamespace(direction="LONG", stop_loss=90, created_at=at)
    assert journal._realised(t, [L("BUY", 100, 100), L("SELL", 40, 110, 10)]) == (390.0, 390 / 400)
    assert journal._realised(t, [L("BUY", 100, 100)]) == (None, None)


async def test_option_can_expire_at_zero(call):
    expired = [leg("BUY", "2026-11-18T10:00", 75, 12), leg("SELL", "2026-11-18T15:30", 75, 0)]
    t = (await call("POST", "/trades", 201, json=body("NIFTY 26000 CE", expired)))["trade"]
    assert (t["status"], t["pnl"]) == ("LOSS", -900.0)
    short = [leg("SELL", "2026-11-18T10:00", 75, 12), leg("BUY", "2026-11-18T15:30", 75, 0)]
    t = (await call("POST", "/trades", 201, json=body("NIFTY 26000 CE", short, "SHORT")))["trade"]
    assert (t["status"], t["pnl"]) == ("WIN", 900.0)
    await call("POST", "/trades", 422, json=body("SBIN", expired, market="STOCK"))
    await call("POST", "/trades", 422, json=body("NIFTY 26000 CE", [leg("BUY", "2026-11-18T10:00", 75, 0)]))


async def test_setup_name_with_a_slash_can_be_deleted(call):
    await call("POST", "/setups", 201, json={"name": "VWAP/EMA"})
    left = await call("DELETE", "/setups/VWAP%2FEMA")
    assert left["setups"] == journal.DEFAULT_SETUPS
