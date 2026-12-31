"""Sector Flux grid: 5-minute slots, % vs previous close, forward fill, sector average."""
import json
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from app.engine.sector_flux import SLOTS, TIMES, build_sector_flux, slot_of

IST = ZoneInfo("Asia/Kolkata")
SECTOR = {"AAA": "IT", "BBB": "IT", "CCC": "BANK"}


def _t(h, m):
    return datetime(2026, 12, 4, h, m, tzinfo=IST)


def test_grid_labels_and_slots():
    assert len(TIMES) == SLOTS == 76 and TIMES[0] == "09:15" and TIMES[-1] == "15:30"
    assert slot_of(_t(9, 14)) is None
    assert slot_of(_t(9, 15)) == 0 and slot_of(_t(9, 19)) == 0 and slot_of(_t(9, 20)) == 1
    assert slot_of(_t(15, 29)) == 74 and slot_of(_t(15, 40)) == 75
    # the same instant given in UTC (as Postgres returns it) and as naive IST (SQLite)
    from datetime import UTC
    naive_ist = datetime(2026, 12, 4, 12, 7)  # noqa: DTZ001 -- SQLite hands back naive IST
    assert slot_of(_t(9, 20).astimezone(UTC)) == 1
    assert slot_of(_t(12, 7).astimezone(UTC)) == slot_of(naive_ist) == 34


def test_change_vs_prev_close_last_candle_wins_and_forward_fill():
    rows = [
        # given out of order on purpose: the 09:19 close must win slot 0
        ("AAA", _t(9, 19), 101, 102, 10),
        ("AAA", _t(9, 15), 100, 101, 5),
        ("AAA", _t(9, 31), 102, 99, 1),      # slot 3; slots 1-2 forward-fill 102
        ("BBB", _t(9, 26), 50, 51, 2),        # first reading in slot 2
        ("CCC", _t(9, 16), 10, 10, 0),
        ("ZZZ", _t(9, 16), 1, 1, 0),          # not a tracked symbol: ignored
    ]
    out = build_sector_flux(rows, {"AAA": 100, "BBB": 50, "CCC": 10}, SECTOR, avg_volume={"AAA": 1000})
    assert out["latest_slot"] == 3
    it = {s["symbol"]: s for s in out["stocks"]["IT"]}
    assert it["AAA"]["ltp"] == [102, 102, 102, 99]
    assert it["AAA"]["change"] == [2.0, 2.0, 2.0, -1.0]
    assert it["AAA"]["volume"] == [15, 15, 15, 16]            # cumulative
    assert it["AAA"]["avg_volume"] == 1000
    assert it["BBB"]["change"] == [None, None, 2.0, 2.0]       # nothing before its first candle
    sec = {s["name"]: s for s in out["sectors"]}
    # IT = average of the stocks that have a reading at that slot
    assert sec["IT"]["series"] == [2.0, 2.0, 2.0, 0.5]
    assert sec["IT"]["advancing"] == [1, 1, 2, 1] and sec["IT"]["declining"] == [0, 0, 0, 1]
    assert sec["BANK"]["series"] == [0.0, 0.0, 0.0, 0.0]
    assert [s["name"] for s in out["sectors"]] == ["IT", "BANK"]   # strongest first


def test_missing_prev_close_falls_back_to_the_open_and_empty_day():
    out = build_sector_flux([("CCC", _t(9, 15), 10, 11, 0)], {}, SECTOR)
    assert out["stocks"]["BANK"][0]["change"] == [10.0]
    empty = build_sector_flux([], {}, SECTOR)
    assert empty["latest_slot"] == -1 and empty["sectors"] == [] and empty["stocks"] == {}


def test_broken_points_and_untrusted_previous_close_are_ignored():
    rows = [
        ("AAA", _t(9, 15), 100, 101, 1),
        ("AAA", _t(9, 20), 101, 10100, 1),   # a price in paise: ignored
        ("AAA", _t(9, 25), 101, 102, 1),
        ("AAA", _t(9, 30), 102, 103, 1),
        # BBB: whole day in a different scale from its previous close -> run from the day's open
        ("BBB", _t(9, 15), 5000, 5050, 1),
        ("BBB", _t(9, 20), 5050, 5100, 1),
    ]
    out = build_sector_flux(rows, {"AAA": 100, "BBB": 50}, SECTOR)
    it = {s["symbol"]: s for s in out["stocks"]["IT"]}
    assert it["AAA"]["change"] == [1.0, 1.0, 2.0, 3.0]        # the paise point never shows
    assert it["BBB"]["prev_close"] == 5000 and it["BBB"]["change"] == [1.0, 2.0, 2.0, 2.0]
    assert max(abs(v) for s in out["sectors"] for v in s["series"]) < 10


def test_live_snapshot_continues_the_series_and_keeps_membership():
    from app.engine.sector_flux import live_snapshot

    bases = {"AAA": 100.0, "BBB": 50.0, "CCC": 10.0}
    last = {"AAA": (101.0, 1.0), "BBB": (50.5, 1.0), "CCC": (10.0, 0.0)}
    # AAA and CCC have fresh quotes; BBB has none and keeps its last reading;
    # ZZZ is not tracked; a mis-scaled CCC quote is ignored and CCC keeps its last one
    snap = live_snapshot({"AAA": 103.0, "CCC": 1000.0, "ZZZ": 5.0}, bases, SECTOR, last)
    assert snap["stocks"]["AAA"] == {"ltp": 103.0, "change": 3.0}
    assert snap["stocks"]["BBB"] == {"ltp": 50.5, "change": 1.0}
    assert snap["stocks"]["CCC"] == {"ltp": 10.0, "change": 0.0}
    assert "ZZZ" not in snap["stocks"]
    assert snap["sectors"]["IT"] == {"change": 2.0, "advancing": 2, "declining": 0, "count": 2}
    assert snap["sectors"]["BANK"]["count"] == 1


def test_session_phases_follow_the_closing_auction():
    from app.engine.sector_flux import session_phase

    got = [session_phase(_t(h, m)) for h, m in ((9, 14), (9, 15), (15, 15), (15, 29), (15, 30), (15, 44), (15, 45))]
    assert got == ["pre", "open", "open", "open", "auction", "auction", "closed"]


def test_closing_price_is_the_auction_price_unless_it_is_broken():
    from app.engine.sector_flux import closing_prices

    late = [(m, 100.0) for m in (10, 11, 12, 13, 14)]
    rows = [("AAA", _t(15, m), c) for m, c in late] + [("AAA", _t(15, 34), 101.5)]
    rows += [("BBB", _t(15, m), c) for m, c in late] + [("BBB", _t(15, 34), 10150.0)]   # paise
    assert closing_prices(reversed(rows)) == {"AAA": 101.5, "BBB": 100.0}


def test_pick_base_prefers_the_exchange_and_survives_a_split():
    from app.engine.sector_flux import pick_base

    assert pick_base(101, 100, 99.6) == 100        # the exchange's own close
    assert pick_base(101, None, 99.6) == 99.6      # none known: the stored one
    assert pick_base(505, 500, 1000) == 500        # 1:1 bonus: stored close is unadjusted
    assert pick_base(80, 78, 100) == 78            # demerger, inside the 35% guard
    assert pick_base(101, 10000, 99.6) == 99.6     # quote in paise
    assert pick_base(101, 108, 100) == 100         # stale quote, stored one is nearer the open
    assert pick_base(500, None, 1000) == 500       # nothing usable: the day's open


def test_volume_ratio_compares_with_the_same_time_of_day():
    from app.engine.sector_flux import volume_curve

    # a normal day: 60% by 09:19, 80% by 09:24, the rest at 15:30
    curve = volume_curve([(_t(9, 15), 60), (_t(9, 20), 20), (_t(15, 30), 20)])
    assert curve[0] == 0.6 and curve[1] == 0.8 and curve[-1] == 1.0
    rows = [("AAA", _t(9, m), 100, 100, 120) for m in range(15, 20)]       # 600 of 1000 by 09:19
    out = build_sector_flux(rows, {"AAA": 100}, SECTOR, avg_volume={"AAA": 1000}, curve=curve)
    assert out["stocks"]["IT"][0]["volume_ratio"] == [1.0]                 # normal, not 0.6x
    # the newest slot is one minute old: only a fifth of it is expected so far
    rows.append(("AAA", _t(9, 20), 100, 100, 40))
    out = build_sector_flux(rows, {"AAA": 100}, SECTOR, avg_volume={"AAA": 1000}, curve=curve)
    assert out["stocks"]["IT"][0]["volume_ratio"] == [1.0, 1.0]
    assert volume_curve([]) is None


# --- the routes, on a real (SQLite) database -----------------------------------------------


class _Book:
    def __init__(self, day, candles):
        self.trading_date, self._c = day, candles

    def minutes_after(self, t):
        return [c for c in self._c if c.end.time() > t]


@pytest.fixture
def flux_app(tmp_path, monkeypatch):
    """App with only the dashboard router: yesterday + this morning in the DB, one more
    minute in RAM, clock fixed at 09:26 on 4 Dec 2026."""
    import asyncio

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    import app.api.routes.dashboard as dash
    from app.db import models, repository
    from app.models.domain import Candle

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/t.db")
    sm = async_sessionmaker(engine, expire_on_commit=False)

    def row(day, h, m, close, vol=10.0):
        start = datetime(2026, 12, day, h, m)  # noqa: DTZ001 -- SQLite holds naive IST
        return models.Candle1m(symbol="AAA", trade_date=start.date(), start=start, open=close,
                               high=close, low=close, close=close, volume=vol)

    async def seed():
        async with engine.begin() as c:
            await c.run_sync(models.Base.metadata.create_all)
        async with sm() as s:
            s.add_all([row(3, 15, 14, 99.0), row(3, 15, 34, 100.0), row(4, 9, 15, 101.0), row(4, 9, 20, 102.0)])
            await s.commit()

    asyncio.run(seed())
    monkeypatch.setattr(dash, "get_sessionmaker", lambda: sm)
    monkeypatch.setattr(repository, "get_sessionmaker", lambda: sm)
    for name in ("_SF_RESP", "_SF_GRID", "_SF_LAST", "_SF_DAY", "_SF_OFFICIAL", "_SF_OFFICIAL_SAVED", "_SF_CLOSE",
                 "_SF_PREV_DAY"):
        monkeypatch.setattr(dash, name, {})
    monkeypatch.setattr(dash, "_SF_CLOSE_LOGGED", set())
    monkeypatch.setattr(dash, "_SF_LOCK", None)
    monkeypatch.setattr(dash, "_SF_REFRESH", None)

    clock = {"now": _t(9, 26)}

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock["now"]

    monkeypatch.setattr(dash, "datetime", Clock)
    ram = Candle(symbol="AAA", start=_t(9, 25), end=_t(9, 26), open=103, high=103, low=103, close=103, volume=10)
    quotes = {"AAA": {"ltp": 104.0, "close": 100.4, "as_of": _t(9, 26)}}
    app = FastAPI()
    app.include_router(dash.router, prefix="/api")
    app.state.orchestrator = SimpleNamespace(
        instruments=[SimpleNamespace(symbol="AAA", sector="IT", name="Aaa Ltd")],
        books={"AAA": _Book(_t(9, 25).date(), [ram])}, index_pct={"NIFTY 50": 0.5},
        state=SimpleNamespace(updated_at=_t(9, 26)), last_prices={}, last_candle_at=None)
    app.state.data_source = SimpleNamespace(
        live_stock_quotes=lambda: quotes, ws_health=lambda: {"stock_tick_lag_s": 12.0})
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, clock=clock, quotes=quotes, dash=dash, app=app)


def _restart(f):
    for name in ("_SF_RESP", "_SF_GRID", "_SF_LAST", "_SF_DAY", "_SF_OFFICIAL", "_SF_OFFICIAL_SAVED", "_SF_CLOSE",
                 "_SF_PREV_DAY"):
        getattr(f.dash, name).clear()


def test_history_uses_ram_minutes_official_close_and_etag(flux_app):
    r = flux_app.client.get("/api/sector-flux")
    body = r.json()
    st = body["stocks"]["IT"][0]
    assert body["latest_slot"] == 2 and st["ltp"] == [101, 102, 103]       # 09:25 is only in RAM
    assert st["prev_close"] == 100.4 and st["change"][-1] == 2.59
    assert body["phase"] == "open" and body["market_closed"] is False
    assert body["benchmark"] == {"name": "NIFTY 50", "d1": 0.5}
    again = flux_app.client.get("/api/sector-flux", headers={"If-None-Match": r.headers["etag"]})
    assert again.status_code == 304 and not again.content


def test_live_point_reports_the_exchange_time(flux_app):
    live = flux_app.client.get("/api/sector-flux/live").json()
    assert live["live"] and live["slot"] == 2 and live["delay_s"] == 12
    assert live["stocks"]["AAA"] == {"ltp": 104.0, "change": 3.59}
    assert live["benchmark"]["d1"] == 0.5


def test_the_base_survives_the_close_and_a_restart(flux_app):
    assert flux_app.client.get("/api/sector-flux").json()["stocks"]["IT"][0]["prev_close"] == 100.4
    _restart(flux_app)
    flux_app.quotes.clear()                       # evening: no quotes any more
    flux_app.clock["now"] = _t(18, 0)
    body = flux_app.client.get("/api/sector-flux").json()
    assert body["stocks"]["IT"][0]["prev_close"] == 100.4 and body["market_closed"] is True
    _restart(flux_app)                            # next morning, before the open
    flux_app.clock["now"] = datetime(2026, 12, 5, 8, 0, tzinfo=IST)
    body = flux_app.client.get("/api/sector-flux").json()
    assert body["trade_date"] == "2026-12-04" and body["stocks"]["IT"][0]["prev_close"] == 100.4


def test_a_quote_after_the_auction_never_becomes_the_base(flux_app):
    flux_app.clock["now"] = _t(15, 36)
    flux_app.quotes["AAA"]["close"] = 104.0       # the field now holds today's close
    live = flux_app.client.get("/api/sector-flux/live").json()
    assert live["live"] and live["slot"] == 75 and live["phase"] == "auction"
    assert live["stocks"]["AAA"]["change"] == 4.0          # vs 100.0, yesterday's auction price


def test_the_official_close_is_the_days_last_reading():
    """The auction's price replaces the last trade before it: in the 15:30 slot only."""
    rows = [("AAA", _t(9, 15), 100, 101, 5), ("AAA", _t(15, 29), 110, 110, 5), ("AAA", _t(15, 31), 110, 110, 0),
            ("BBB", _t(9, 15), 200, 202, 5), ("BBB", _t(15, 29), 204, 204, 5),
            ("CCC", _t(15, 29), 50, 50, 5)]
    prev, sec = {"AAA": 100.0, "BBB": 200.0, "CCC": 50.0}, {"AAA": "IT", "BBB": "IT", "CCC": "AUTO"}
    old = build_sector_flux(rows, prev, sec)
    new = build_sector_flux(rows, prev, sec, day_close={"AAA": 111.0, "BBB": 203.0, "CCC": 80.0, "ZZZ": 1.0})
    get = lambda out, s: next(x for lst in out["stocks"].values() for x in lst if x["symbol"] == s)  # noqa: E731
    it = lambda out: next(s for s in out["sectors"] if s["name"] == "IT")["series"]  # noqa: E731
    assert get(new, "AAA")["ltp"][-1] == 111.0 and get(new, "AAA")["change"][-1] == 11.0
    assert get(new, "BBB")["ltp"][-1] == 203.0 and get(new, "BBB")["change"][-1] == 1.5
    assert get(new, "CCC")["ltp"][-1] == 50.0                  # 60% away: a broken price, not a close
    assert it(old)[-1] == 6.0 and it(new)[-1] == 6.25
    assert it(old)[:75] == it(new)[:75] and get(old, "AAA")["volume"] == get(new, "AAA")["volume"]


class _Broker:
    """fetch_contract_quotes with a last trade of our choosing."""
    def __init__(self, ltp, at):
        self.ltp, self.at, self.calls = ltp, at, 0

    async def fetch_contract_quotes(self, refs):
        self.calls += 1
        return {r: {"ltp": self.ltp, "at": self.at} for r in refs}


def test_the_close_is_taken_after_the_auction_and_reaches_the_page(flux_app, caplog):
    import asyncio
    import logging

    from app.services.day_close import DayClose

    stocks = [SimpleNamespace(symbol="AAA", token="11")]
    taker, step = DayClose(), lambda b, h, m: asyncio.run(taker.step(b, stocks, _t(h, m)))
    flux_app.client.get("/api/sector-flux")                          # in market hours: the base is saved
    flux_app.clock["now"] = _t(15, 47)
    flux_app.dash._SF_RESP.clear()
    before = flux_app.client.get("/api/sector-flux").json()
    assert before["phase"] == "closed" and before["stocks"]["IT"][0]["ltp"][-1] == 103

    early = _Broker(103.5, _t(15, 29))
    assert step(early, 15, 40) is None and early.calls == 0          # the auction is still on
    assert step(early, 15, 46) is None and early.calls == 1          # last trade is from before it: not a close
    assert step(early, 15, 48) is None and early.calls == 1          # and not asked again every minute
    broker = _Broker(104.0, _t(15, 41))
    closes = step(broker, 15, 51)
    assert closes == {"AAA": 104.0}
    assert step(broker, 15, 55) is None and step(broker, 16, 5) == {"AAA": 104.0} and broker.calls == 2

    with caplog.at_level(logging.INFO):
        asyncio.run(flux_app.dash.show_day_close(flux_app.app, _t(15, 51).date(), closes))
    st = flux_app.client.get("/api/sector-flux").json()["stocks"]["IT"][0]
    assert st["ltp"][-1] == 104.0 and st["prev_close"] == 100.4 and st["change"][-1] == 3.59
    assert "changed 1 of 1 stocks" in caplog.text and "IT +2.59 > +3.59" in caplog.text

    _restart(flux_app)                                               # kept over a restart
    flux_app.clock["now"] = _t(20, 0)
    assert flux_app.client.get("/api/sector-flux").json()["stocks"]["IT"][0]["ltp"][-1] == 104.0


def test_no_close_is_asked_on_a_holiday():
    import asyncio

    from app.services.day_close import DayClose

    broker = _Broker(1.0, None)
    sunday = datetime(2026, 12, 6, 16, 0, tzinfo=IST)
    assert asyncio.run(DayClose().step(broker, [SimpleNamespace(symbol="AAA", token="1")], sunday)) is None
    assert broker.calls == 0


def test_starting_server_says_so_instead_of_an_empty_board(flux_app):
    flux_app.app.state.orchestrator.instruments = []
    assert flux_app.client.get("/api/sector-flux").status_code == 503
    assert flux_app.client.get("/api/sector-flux?date=nope").status_code == 400


# --- a stock that has just joined F&O ------------------------------------------------------


class _History:
    """The broker's daily volumes; `down` makes it fail."""

    def __init__(self, volumes):
        self.volumes, self.down, self.asked = volumes, False, []

    async def wait_for_rest_budget(self):
        return None

    async def fetch_day_volumes(self, symbol, first, last):
        self.asked.append((symbol, first.isoformat(), last.isoformat()))
        if self.down:
            raise RuntimeError("Access denied because of exceeding access rate")
        return self.volumes.get(symbol, {})


def test_only_sessions_most_stocks_have_are_looked_for():
    from datetime import date

    from app.services.day_volumes import missing

    mon, tue, wed = date(2026, 12, 28), date(2026, 12, 29), date(2026, 12, 30)
    files = {mon: {"AAA", "BBB", "CCC"}, tue: {"AAA", "BBB", "CCC", "NEW"}, wed: {"NEW"}}
    assert missing(files, {"AAA", "BBB", "CCC", "NEW"}) == {"NEW": [mon]}        # Wednesday is no session of ours
    assert missing({}, {"AAA"}) == {}


def test_a_stock_new_in_fno_is_compared_with_its_own_earlier_days(flux_app):
    import asyncio
    from datetime import date

    from app.db.models import Candle1m
    from app.models.domain import Candle
    from app.services.day_volumes import DayVolumes

    f, orch = flux_app, flux_app.app.state.orchestrator
    thu, fri = date(2026, 12, 3), date(2026, 12, 4)

    async def half_the_volume_early():
        async with f.dash.get_sessionmaker()() as s:
            s.add(Candle1m(symbol="AAA", trade_date=thu, start=datetime(2026, 12, 3, 9, 16),  # noqa: DTZ001
                           open=99, high=99, low=99, close=99, volume=20.0))
            await s.commit()

    asyncio.run(half_the_volume_early())
    orch.instruments = [*orch.instruments, SimpleNamespace(symbol="NEW", sector="IT", name="New Ltd")]
    orch.books["NEW"] = _Book(fri, [Candle(symbol="NEW", start=_t(9, 25), end=_t(9, 26), open=77, high=77,
                                           low=77, close=77, volume=30)])
    f.quotes["NEW"] = {"ltp": 77.0, "close": 100.0, "as_of": _t(9, 26)}
    rows = lambda: {s["symbol"]: s for s in f.client.get("/api/sector-flux").json()["stocks"]["IT"]}  # noqa: E731
    before = rows()
    assert before["NEW"]["change"][-1] == -23.0 and "volume_ratio" not in before["NEW"]     # the CUPID case

    broker, taker = _History({"NEW": {thu: 40.0}}), DayVolumes()
    step = lambda h, m: asyncio.run(taker.step(broker, orch.instruments, _t(h, m)))         # noqa: E731
    broker.down = True
    assert step(9, 26) is None and step(9, 27) is None and len(broker.asked) == 1           # failed; not every minute
    broker.down = False
    assert step(9, 32) == fri and broker.asked[-1] == ("NEW", "2026-12-03", "2026-12-03")
    assert step(9, 40) is None and len(broker.asked) == 2                                   # known now

    asyncio.run(f.dash.show_day_volumes(f.app, fri))
    after = rows()
    assert after["AAA"] == before["AAA"]                                                    # nobody else moves
    # 30 shares by 09:26, when 40 a day x ~50% are normal
    assert after["NEW"]["avg_volume"] == 40 and after["NEW"]["volume_ratio"][-1] == 1.5
    assert {k: v for k, v in after["NEW"].items() if k not in ("avg_volume", "volume_ratio")} == before["NEW"]

    _restart(f)                                                                             # kept over a restart
    assert rows()["NEW"]["avg_volume"] == 40
    fresh = _History({})
    assert asyncio.run(DayVolumes().step(fresh, orch.instruments, _t(9, 50))) is None and not fresh.asked


def test_a_day_the_stock_did_not_trade_is_asked_only_once(flux_app):
    import asyncio

    from app.services.day_volumes import DayVolumes

    stocks = [*flux_app.app.state.orchestrator.instruments, SimpleNamespace(symbol="IPO", sector="IT", name="Ipo Ltd")]
    broker, taker = _History({}), DayVolumes()
    assert asyncio.run(taker.step(broker, stocks, _t(8, 50))) == _t(8, 50).date()           # before the open
    assert asyncio.run(taker.step(broker, stocks, _t(9, 0))) is None and len(broker.asked) == 1
    flux_app.client.get("/api/sector-flux")
    assert "IPO" not in flux_app.dash._SF_DAY[_t(9, 0).date()][1]                           # still no normal volume


def test_a_gap_in_our_candles_does_not_flood_the_broker(monkeypatch):
    import asyncio

    from app.services import day_volumes

    names = [f"X{i}" for i in range(2 * day_volumes.MOST + 2)]           # half of them have the day, the rest do not

    async def on_file(_day):
        return {_t(9, 0).date().replace(day=3): set(names[::2])}

    async def nothing(_day):
        return {}

    monkeypatch.setattr(day_volumes, "sessions_on_file", on_file)
    monkeypatch.setattr(day_volumes, "load", nothing)
    taker, broker = day_volumes.DayVolumes(), _History({})
    for minute in (0, 10):
        assert asyncio.run(taker.step(broker, [SimpleNamespace(symbol=n) for n in names], _t(9, minute))) is None
    assert not broker.asked


def test_the_broker_minutes_are_added_up_per_day():
    import asyncio
    from datetime import date

    from app.data.angel_one import AngelOneDataSource

    seen = []

    class Pool:
        async def execute(self, _op, fn):
            return fn(SimpleNamespace(getCandleData=lambda p: seen.append(p) or {"status": True, "data": [
                ["2026-12-28T09:15:00+05:30", 1, 1, 1, 1, 100], ["2026-12-28T15:29:00+05:30", 1, 1, 1, 1, 50],
                ["2026-12-29T09:15:00+05:30", 1, 1, 1, 1, 7]]}))

    source = SimpleNamespace(settings=SimpleNamespace(use_futures_prices=False), _general_pool=Pool(),
                             _instruments=[SimpleNamespace(symbol="CUPID", token="123", fut_token="9")])
    ask = lambda s: asyncio.run(AngelOneDataSource.fetch_day_volumes(                       # noqa: E731
        source, s, date(2026, 12, 28), date(2026, 12, 29)))
    assert ask("CUPID") == {date(2026, 12, 28): 150.0, date(2026, 12, 29): 7.0}
    assert seen == [{"exchange": "NSE", "symboltoken": "123", "interval": "ONE_MINUTE",
                     "fromdate": "2026-12-28 09:15", "todate": "2026-12-29 15:40"}]
    assert ask("UNKNOWN") == {} and len(seen) == 1


# --- how the sectors closed on the day before ----------------------------------------------


def test_a_sector_close_is_the_average_of_its_stocks():
    from app.engine.sector_flux import closing_change

    sector_of = {"A": "IT", "B": "IT", "C": "IT", "D": "AUTO", "E": "AUTO", "F": "AUTO"}
    closes = {"A": 101.0, "B": 98.0, "C": 50.0, "D": 110.0}
    bases = {"A": 100.0, "B": 100.0, "D": 100.0, "E": 100.0}
    assert closing_change(closes, bases, sector_of) == {"IT": -0.5}          # one of three AUTO stocks is not enough


def test_the_answer_says_how_the_sectors_closed_the_day_before(flux_app):
    import asyncio

    from app.db import repository

    f = flux_app
    ask = lambda: f.client.get("/api/sector-flux").json()                    # noqa: E731
    before = ask()
    assert before["prev_day"] is None                                        # nothing saved for that day: said so

    put = lambda k, v: asyncio.run(repository.set_system_setting(k, json.dumps(v)))     # noqa: E731
    put("sfprev:2026-12-03", {"AAA": 100.0})
    _restart(f)
    from_todays_quotes = ask()["prev_day"]                                   # today's previous close = that day's close
    put("sfclose:2026-12-03", {"AAA": 103.5})
    _restart(f)
    after = ask()
    assert after["prev_day"] == {"date": "2026-12-03", "change": {"IT": 3.5}}
    assert from_todays_quotes is None or from_todays_quotes["date"] == "2026-12-03"
    same = ("sectors", "stocks", "latest_slot", "phase", "benchmark")
    assert {k: after[k] for k in same} == {k: before[k] for k in same}       # nothing else moves


# --- the strength of a sector ----------------------------------------------------------------


def test_strength_says_which_way_and_how_much():
    from app.engine.sector_flux import sector_strength

    many = lambda up, down, v_up, v_down: [(1.0, v_up)] * up + [(-1.0, v_down)] * down       # noqa: E731
    s = sector_strength({
        "BULL": (1.5, many(15, 1, 1.0, 1.0)),
        "SAME": (0.6, many(14, 2, 1.0, 1.0)),
        "FEW": (0.6, many(6, 10, 1.0, 1.0)),           # up on the average, but most of its stocks are down
        "BEAR": (-0.6, many(2, 14, 1.0, 1.0)),
    })
    assert s["BULL"]["strength"] == 92 and s["BULL"]["rising"] == 15 and s["BULL"]["volume_up"] == 94
    assert s["SAME"]["strength"] == 61 and s["BEAR"]["strength"] == -61       # both ways measured alike
    assert abs(s["FEW"]["strength"]) < 10                                      # the signs disagree: neutral


def test_strength_on_a_quiet_day_and_without_volumes():
    from app.engine.sector_flux import sector_strength

    quiet = sector_strength({"A": (0.1, [(0.1, None), (0.0, None)]), "B": (0.0, [(0.0, None)] * 2)})
    assert quiet["A"] == {"strength": round((40 * 0.1 + 30 * 0.5) / 70 * 100), "rising": 1, "volume_up": None}
    assert quiet["B"]["strength"] == 0
    assert sector_strength({"A": (0.0, [])})["A"]["strength"] == 0


def test_one_stock_with_a_huge_volume_does_not_decide():
    from app.engine.sector_flux import sector_strength

    crowd = [(-0.5, 1.0)] * 9
    normal, huge = (sector_strength({"X": (-0.4, [(9.0, v), *crowd])})["X"] for v in (3.0, 33.0))
    assert normal == huge and huge["volume_up"] == 25 and huge["strength"] < -40


def test_the_live_strength_continues_the_history(flux_app):
    from datetime import date

    from app.engine.sector_flux import live_snapshot

    f = flux_app
    hist = f.client.get("/api/sector-flux").json()
    sec = hist["sectors"][0]
    assert sec["strength"][0] == 0 and len(sec["strength"]) == hist["latest_slot"] + 1 == len(sec["volume_up"])
    last = f.dash._SF_LAST
    assert last["trade_date"] == date(2026, 12, 4)
    prices = {s: v[0] for s, v in last["last"].items()}
    now = live_snapshot(prices, last["bases"], {"AAA": "IT"}, last["last"], last["opening"])["sectors"]["IT"]
    assert {k: now[k] for k in ("strength", "rising", "volume_up")} == {
        k: sec[k][-1] for k in ("strength", "rising", "volume_up")}
    assert "strength" not in live_snapshot(prices, last["bases"], {"AAA": "IT"}, last["last"])["sectors"]["IT"]


def test_a_stock_names_the_1530_price_when_the_auction_moved_its_close():
    from app.engine.sector_flux import last_trades

    # HINDZINC, 30 Dec 2026: 517 at 15:30, then the auction set the official close to 522
    late = [("AAA", _t(15, 28), 516.0), ("AAA", _t(15, 29), 517.0), ("AAA", _t(15, 39), 522.0),
            ("BBB", _t(15, 29), 50.0), ("BBB", _t(15, 39), 50.02), ("CCC", _t(15, 27), 20.0)]
    trades = last_trades(late)
    assert trades == {"AAA": 517.0, "BBB": 50.0, "CCC": 20.0}
    rows = [("AAA", _t(9, 15), 526.95, 525.0, 10), ("BBB", _t(9, 15), 50, 51, 10), ("CCC", _t(9, 15), 10, 11, 10)]
    out = build_sector_flux(rows, {}, SECTOR, official={"AAA": 522.0, "BBB": 50.02, "CCC": 10.0}, last_trade=trades)
    st = {x["symbol"]: x for lst in out["stocks"].values() for x in lst}
    assert (st["AAA"]["prev_close"], st["AAA"]["last_trade"], st["AAA"]["change"]) == (522.0, 517.0, [0.57])
    assert "last_trade" not in st["BBB"]              # the auction hardly moved it
    assert "last_trade" not in st["CCC"]              # a 2:1 split, not an auction
    same = build_sector_flux(rows, {}, SECTOR, official={"AAA": 522.0, "BBB": 50.02, "CCC": 10.0})
    assert same["sectors"] == out["sectors"]          # nothing else depends on it
