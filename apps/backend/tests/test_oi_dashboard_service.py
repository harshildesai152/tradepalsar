"""OI Analytics service: a day is read once, then only new buckets; one closing
reading per day; the live chain; a complete previous close."""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.timeframes import IST
from app.db import models, repository, session
from app.services import oi_dashboard as svc

INDEX, EXP = "NIFTY 50", "29DEC2026"
DAY, PREV = date(2026, 12, 23), date(2026, 12, 22)
KS = [25400.0, 25450.0, 25500.0, 25550.0, 25600.0]


def _at(h, m, s=0, d=DAY):
    return IST.localize(datetime(d.year, d.month, d.day, h, m, s))


def _chain(f, keep=KS, spot=25510.0, expiry=EXP):
    rows = [{"strike": k, "call_oi": (i + 1) * 100.0 * f, "put_oi": (5 - i) * 100.0 * f}
            for i, k in enumerate(KS) if k in keep]
    return {"expiry": expiry, "spot": spot, "atm_strike": 25500.0 if spot else min(keep), "strikes": rows,
            "total_call_oi": sum(r["call_oi"] for r in rows), "total_put_oi": sum(r["put_oi"] for r in rows)}


@pytest.fixture
async def db(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'oi.db'}")
    async with engine.begin() as conn:
        for m in (models.IndexOIStrike5m, models.IndexOISummary5m, models.SystemSetting):
            await conn.run_sync(lambda c, t=m.__table__: t.create(c))
    monkeypatch.setattr(session, "_engine", engine)
    monkeypatch.setattr(session, "_sessionmaker", async_sessionmaker(engine, expire_on_commit=False))
    repository._PREV_CLOSE_CACHE.clear()
    svc.reset()
    yield engine
    svc.reset()
    repository._PREV_CLOSE_CACHE.clear()
    await engine.dispose()


@pytest.fixture
def clock(monkeypatch):
    """Set the time the service and repository see."""
    class Clock(datetime):
        value = _at(16, 0)

        @classmethod
        def now(cls, tz=None):
            return cls.value

    monkeypatch.setattr(svc, "datetime", Clock)
    monkeypatch.setattr(repository, "_today_ist", lambda: Clock.value.date())
    return Clock


class Source:
    chain = None

    async def get_available_expiries(self, index):
        return [EXP, "05JAN2027", "12JAN2027", "19JAN2027"]

    def get_live_option_chain(self, index):
        return self.chain


def _app(source=None):
    return SimpleNamespace(state=SimpleNamespace(data_source=source or Source(), tasks=[]))


ORCH = SimpleNamespace(state=SimpleNamespace(oi_analytics={}), indices={})


async def _get(app=None, orch=ORCH, **kw):
    args = dict(expiries=None, to_time=None, strike_count=None)
    args.update(kw)
    return json.loads(await svc.load_dashboard_json(app or _app(), orch, INDEX, **args))


async def test_saving_a_bucket_twice_updates_it_in_place(db):
    b = _at(10, 0)
    assert await repository.save_index_oi_5m(b, {INDEX: _chain(1), f"{INDEX}:{EXP}": _chain(1)}) == 5
    assert await repository.save_index_oi_5m(b, {INDEX: _chain(2)}) == 5
    rows = await repository.load_index_oi_readings(INDEX, DAY, EXP)
    assert len(rows) == 1 and rows[0]["bucket"] == b
    assert rows[0]["strikes"] == KS and rows[0]["call_oi"] == [200.0, 400.0, 600.0, 800.0, 1000.0]
    assert (rows[0]["spot"], rows[0]["atm_strike"]) == (25510.0, 25500.0)


async def test_day_is_read_once_then_only_the_newest_buckets(db, clock, monkeypatch):
    for m in range(15, 40, 3):
        await repository.save_index_oi_5m(_at(9, m), {INDEX: _chain(1 + m / 100)})
    reads = []
    real = repository.load_index_oi_readings

    async def spy(*a, **kw):
        rows = await real(*a, **kw)
        reads.append(len(rows))
        return rows

    monkeypatch.setattr(repository, "load_index_oi_readings", spy)
    clock.value = _at(9, 40)
    first = await _get()
    assert first["has_data"] and first["end_time"] == "09:39" and reads == [9]
    await _get()
    await _get(to_time=time(9, 30))
    await _get(strike_count=1)
    assert reads == [9]                                    # served from memory

    await repository.save_index_oi_5m(_at(9, 42), {INDEX: _chain(3)})
    svc.schedule_rewarm(None, None, [INDEX])               # what the collector calls
    clock.value = _at(9, 42, 30)
    d = await _get()
    assert d["end_time"] == "09:42" and reads == [9, 3]    # last two re-read + the new one
    assert d["totals"]["call_oi"] == 4500


async def test_close_stored_twice_is_counted_once(db, clock):
    # 23 Dec 2026: 25500 CE showed 2.6 Cr at 15:40 instead of 1.3 Cr, PCR 0.78
    # instead of 0.85: the final chain (15:39 row) and a partial one (15:40 row)
    # were added up, and the partial one's ATM (spot 0) won.
    await repository.save_index_oi_5m(_at(9, 15), {INDEX: _chain(1)})
    await repository.save_index_oi_5m(_at(15, 36), {INDEX: _chain(3)})
    await repository.save_index_oi_5m(_at(15, 39), {INDEX: _chain(4)})                                  # final chain
    await repository.save_index_oi_5m(_at(15, 40), {INDEX: _chain(4, keep=[25500.0, 25550.0], spot=0)})  # partial
    clock.value = _at(17, 0)
    d = await _get(to_time=time(15, 40))
    assert d["end_time"] == "15:40" and d["as_of"].startswith("2026-12-23T15:40")
    assert d["totals"]["call_oi"] == d["totals"]["put_oi"] == 6000 and d["totals"]["pcr"] == 1.0
    assert d["atm_strike"] == 25500
    assert len((await _get(strike_count=1))["strikes"]) == 3


async def test_incomplete_reading_is_skipped(db, clock):
    await repository.save_index_oi_5m(_at(9, 15), {INDEX: _chain(1)})
    await repository.save_index_oi_5m(_at(13, 39), {INDEX: _chain(3)})
    await repository.save_index_oi_5m(_at(13, 45), {INDEX: _chain(3, keep=[25500.0])})   # right after a restart
    d = await _get(to_time=time(13, 45))
    assert d["end_time"] == "13:39" and d["totals"]["call_oi"] == 4500
    assert d["flow"]["call"]["unwinding"] == 0


async def test_previous_close_is_the_latest_complete_chain(db):
    # 22 Dec 2026: a 151-of-229-strike bucket at 15:40 became BANK NIFTY's baseline.
    await repository.save_index_oi_5m(_at(15, 30, d=PREV), {INDEX: _chain(2)})
    await repository.save_index_oi_5m(_at(15, 40, d=PREV), {INDEX: _chain(9, keep=[25500.0, 25550.0])})
    pc = await repository.load_index_prev_close_oi(INDEX, EXP, DAY)
    assert pc["bucket"].strftime("%H:%M") == "15:30" and len(pc["strikes"]) == 5


async def test_mid_day_chain_is_not_a_previous_close(db):
    await repository.save_index_oi_5m(_at(12, 0, d=PREV), {INDEX: _chain(2)})
    assert await repository.load_index_prev_close_oi(INDEX, EXP, DAY) is None


async def test_live_chain_is_shown_while_the_market_is_open(db, clock):
    await repository.save_index_oi_5m(_at(9, 15), {INDEX: _chain(1)})
    await repository.save_index_oi_5m(_at(10, 15), {INDEX: _chain(3)})
    clock.value = _at(10, 17, 20)
    src = Source()
    src.chain = {**_chain(4), "as_of": _at(10, 17, 18).isoformat()}
    orch = SimpleNamespace(state=SimpleNamespace(oi_analytics={}), indices={INDEX: {"ltp": 25585.0}})
    d = await _get(_app(src), orch, to_time=time(10, 15))
    assert d["live"] and d["session"] == "open" and d["as_of"] == "2026-12-23T10:17:18+05:30"
    assert d["totals"]["call_oi"] == 6000 and d["spot"] == 25585.0 and d["atm_strike"] == 25600
    assert d["baseline"] == "open" and d["flow"]["call"]["net"] == 4500

    svc._live.clear()
    src.chain = {**_chain(4, keep=[25500.0]), "as_of": _at(10, 17, 18).isoformat()}   # feed just reconnected
    d = await _get(_app(src), orch, to_time=time(10, 15))
    assert not d["live"] and d["totals"]["call_oi"] == 4500

    svc._live.clear()
    src.chain = {**_chain(4), "as_of": _at(10, 17, 18).isoformat()}
    clock.value = _at(16, 0)                                                         # closed: stored data only
    assert not (await _get(_app(src), orch))["live"]


async def test_first_minute_of_a_new_day_does_not_show_yesterday(db, clock):
    await repository.save_index_oi_5m(_at(15, 36, d=PREV), {INDEX: _chain(9)})
    src = Source()
    src.chain = {**_chain(2), "as_of": _at(9, 15, 6).isoformat()}
    clock.value = _at(9, 15, 8)
    d = await _get(_app(src), to_time=time(9, 15))
    assert d["trade_date"] == "2026-12-23" and d["live"] and d["totals"]["call_oi"] == 3000
    assert d["baseline"] == "prev_close" and d["flow"]["call"]["net"] == 3000 - 13500


async def test_last_session_is_served_when_the_market_is_closed(db, clock):
    await repository.save_index_oi_5m(_at(9, 15, d=PREV), {INDEX: _chain(1)})
    await repository.save_index_oi_5m(_at(15, 36, d=PREV), {INDEX: _chain(2)})
    clock.value = _at(8, 0)
    d = await _get(to_time=time(15, 40))
    assert d["trade_date"] == "2026-12-22" and d["session"] == "closed" and d["end_time"] == "15:36"


async def test_market_holiday_shows_the_last_real_session(db, clock):
    # On 25 Dec the market is shut but the collector stores the same chain every
    # 3 minutes: that is not a session with "0 change".
    holiday = date(2026, 12, 25)
    for i in range(35):
        b = _at(9, 15) + timedelta(minutes=3 * i)
        await repository.save_index_oi_5m(b, {INDEX: _chain(1 + i / 10)})
    static = _chain(4.4)
    src = Source()
    for i in range(6):
        t = _at(9, 15, d=holiday) + timedelta(minutes=3 * i)
        await repository.save_index_oi_5m(t, {INDEX: static})
        clock.value = t + timedelta(seconds=20)
        src.chain = {**static, "as_of": clock.value.isoformat()}
        svc._meta.clear()
        svc._live.clear()
        d = await _get(_app(src), to_time=time(15, 40))
    assert d["session"] == "idle" and not d["live"]
    assert d["trade_date"] == "2026-12-23" and d["end_time"] == "10:57"
    assert d["flow"]["call"]["net"] == 5100
    clock.value = _at(12, 0, d=date(2026, 12, 26))          # the weekend after it
    svc._meta.clear()
    d = await _get(to_time=time(15, 40))
    assert d["session"] == "closed" and d["trade_date"] == "2026-12-23"


async def test_database_hiccup_keeps_the_loaded_day(db, clock, monkeypatch):
    await repository.save_index_oi_5m(_at(9, 15), {INDEX: _chain(1)})
    await repository.save_index_oi_5m(_at(9, 18), {INDEX: _chain(2)})
    assert (await _get())["totals"]["call_oi"] == 3000

    async def down(*a, **kw):
        raise ConnectionError("db down")

    monkeypatch.setattr(repository, "load_index_oi_readings", down)
    monkeypatch.setattr(repository, "load_index_oi_sessions", down)
    svc.schedule_rewarm(None, None, [INDEX])
    for k, (_, v) in list(svc._meta.items()):
        svc._meta[k] = (0.0, v)
    assert (await _get())["totals"]["call_oi"] == 3000
    svc.reset()
    with pytest.raises(ConnectionError):       # nothing loaded: the route answers 503
        await _get()


async def test_window_before_the_first_reading_says_when_data_starts(db, clock):
    await repository.save_index_oi_5m(_at(10, 0), {INDEX: _chain(1)})
    d = await _get(to_time=time(9, 30))
    assert d["has_data"] is False and d["first_time"] == "10:00"
    assert [o["has_data"] for o in d["expiry_options"]] == [True, False, False]


def test_live_chain_carries_the_index_price_from_the_feed():
    import threading

    from app.data.angel_one import AngelOneDataSource

    src = AngelOneDataSource.__new__(AngelOneDataSource)
    src._opt_cache_lock = threading.Lock()
    src._last_price = {}
    src._ws_index = {INDEX: {"ltp": 25526.0}}
    src._live_opt_chain_cache = {(INDEX, "08DEC2098", 100.0): {"strike": 100.0, "call_oi": 1.0, "as_of": datetime.now(IST)}}
    chain = src.get_live_option_chain(INDEX)
    assert chain["spot"] == 25526.0          # not 0: that made the lowest strike the ATM


def test_index_board_seed_does_not_touch_market_direction():
    from app.engine.orchestrator import Orchestrator

    orch = Orchestrator()
    orch.seed_index_board({INDEX: {"ltp": 25526.0, "pct_change": -0.4, "high": 25610.0, "low": 25480.0}})
    assert orch.indices[INDEX]["high"] == 25610.0 and orch.index_pct == {}
    assert orch.indices_updated_at is not None
