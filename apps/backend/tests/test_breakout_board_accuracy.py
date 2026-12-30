"""Sector Scope breakout board: right stocks, right SP, right price, honest status."""
import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.api.payloads as payloads
import app.engine.orchestrator as orch_mod
from app.core.jsonresponse import to_ist_jsonable
from app.core.timeframes import IST
from app.db import models, persistence, repository, session
from app.engine.breakout_filter import build_breakout_filter, detect_breakout
from app.engine.orchestrator import Orchestrator
from app.engine.prev_close import PrevCloses
from app.models.domain import Candle, Instrument
from app.services.breakout_board import BoardFeed

DAY = date(2026, 12, 23)          # a Wednesday
ZONE = (103.0, 97.0, 102.4)       # high, low, close of 09:15-10:15


def at(h, m, s=0, day=DAY):
    return IST.localize(datetime(day.year, day.month, day.day, h, m, s))


def candle(sym, h, m, close, high=None, low=None):
    start = at(h, m)
    return Candle(symbol=sym, start=start, end=start + timedelta(minutes=1), open=close,
                  high=high or close, low=low or close, close=close, volume=1.0)


@pytest.fixture
def clock(monkeypatch):
    """Freeze "now" for the engine and the payloads: clock.now = at(...)."""
    c = SimpleNamespace(now=at(10, 30))

    class _DT(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromtimestamp(c.now.timestamp(), tz or IST)

    monkeypatch.setattr(orch_mod, "datetime", _DT)
    monkeypatch.setattr(payloads, "datetime", _DT)
    return c


def engine(*symbols, first_hour=True):
    """An engine with a plain first hour (97-103, close 102.4) for each stock."""
    o = Orchestrator()
    o.set_instruments([Instrument(symbol=s, name=s, sector="IT", token=s) for s in symbols])
    for s in symbols:
        for i in range(60 if first_hour else 0):
            t = at(9, 15) + timedelta(minutes=i)
            o.ingest_minute(candle(s, t.hour, t.minute, 102.4 if i == 59 else 100.0))
    return o


def tick(o, sym, ts, price, high=103.0, low=97.0):
    o.sp_tracker.on_quote(sym, ts, price, 100.0, max(high, price), min(low, price))


# --- 1H SP in the direction of the break ---------------------------------------


@pytest.mark.parametrize("close,direction,sp", [
    (103.5, "BREAKOUT", 90.0),      # (102.4 - 97) / 6 = 90
    (96.5, "BREAKDOWN", 10.0),      # (103 - 102.4) / 6 = 10
])
def test_sp_follows_the_break(close, direction, sp):
    o = engine("TCS")
    o.ingest_minute(candle("TCS", 10, 20, close))
    for sector_bearish in (False, True):
        e = detect_breakout("TCS", "IT", o.books["TCS"], sector_bearish, zone=ZONE)
        assert (e.direction, e.one_hour_sp) == (direction, sp)


# --- a minute counts only when it is complete -----------------------------------


def upto(h, m, s):
    """The feed has got to h:m:s, and so has every stock."""
    return lambda _symbol: (at(h, m, s), at(h, m, s))


def scan(o, cache, settled):
    return [(e.symbol, e.breakout_time.strftime("%H:%M")) for e in build_breakout_filter(
        [("TCS", "IT", False)], o.books, cache=cache, trading_date=DAY,
        zones={"TCS": ZONE}, require_exact_zone=True, settled=settled)]


def test_unfinished_minute_is_not_judged_and_the_answer_is_not_cached():
    o = engine("TCS")
    o.ingest_minute(candle("TCS", 10, 36, 103.5))       # closed early: ticks only to 10:36:40
    cache = {}
    assert scan(o, cache, upto(10, 36, 40)) == []
    # same candles, the feed has now passed the minute: it was a real break
    assert scan(o, cache, upto(10, 37, 1)) == [("TCS", "10:37")]


def test_late_ticks_that_bring_the_close_back_leave_no_false_break():
    o = engine("TCS")
    o.ingest_minute(candle("TCS", 10, 36, 103.5))
    cache = {}
    assert scan(o, cache, upto(10, 36, 40)) == []
    o.ingest_minute(candle("TCS", 10, 36, 102.8))       # the rest of the minute, merged
    assert scan(o, cache, upto(10, 37, 1)) == []


def test_broker_minutes_need_no_waiting():
    o = engine("TCS")
    o.ingest_minute(candle("TCS", 10, 36, 103.5), source="reconcile")
    assert scan(o, {}, upto(10, 36, 40)) == [("TCS", "10:37")]


def test_settled_time_follows_the_feed(clock):
    o = engine("TCS", "RARE")
    clock.now = at(10, 37, 5)
    assert o._settled(clock.now) is None                 # just restarted: no tick yet

    def complete(symbol, now):
        return o._settled(now)(symbol)[0]

    tick(o, "TCS", at(10, 36, 58), 102.0)
    assert complete("TCS", clock.now) < at(10, 37) and complete("RARE", clock.now) < at(10, 37)
    tick(o, "TCS", at(10, 37, 3), 102.0)                 # TCS is past the minute, the feed only just
    assert complete("TCS", clock.now) >= at(10, 37) > complete("RARE", clock.now)
    # no trades at all for a minute (closing auction, feed down): nothing to wait for
    assert complete("RARE", at(10, 38, 0)) < at(10, 37) <= complete("RARE", at(10, 38, 6))
    tick(o, "TCS", at(10, 38, 7), 102.0)
    assert complete("RARE", at(10, 38, 8)) >= at(10, 38)


def test_the_minute_the_feed_died_in_waits_for_the_broker(clock):
    o = engine("TCS")
    for ts in (at(10, 14, 59), at(10, 16, 1), at(10, 30, 20)):
        tick(o, "TCS", ts, 102.4)
    o.ingest_minute(candle("TCS", 10, 30, 103.5))        # 20 of its 60 seconds, then silence

    def board(now):
        clock.now = now
        o.run_breakout_filter()
        return [(e.symbol, e.breakout_time.strftime("%H:%M")) for e in o.state.breakout_filter]

    assert board(at(10, 31, 10)) == board(at(10, 33, 0)) == []
    o.ingest_minute(candle("TCS", 10, 33, 103.2), source="rest_fallback")    # REST prices took over
    assert board(at(10, 34, 5)) == [("TCS", "10:34")]
    o.ingest_minute(candle("TCS", 10, 31, 102.0), source="reconcile")        # a repair in between
    assert board(at(10, 34, 20)) == [("TCS", "10:34")]
    o.ingest_minute(candle("TCS", 10, 30, 103.1), source="reconcile")        # the whole minute: a real break
    assert board(at(10, 34, 35)) == [("TCS", "10:31")]


# --- restarts --------------------------------------------------------------------


def test_zones_survive_a_restart_and_a_withdrawn_break_stays_out(clock):
    o = engine("TCS", "INFY")
    for s in ("TCS", "INFY"):
        tick(o, s, at(10, 14, 59), 102.4)
        tick(o, s, at(10, 16, 1), 102.4)
    o.ingest_minute(candle("TCS", 10, 20, 103.5), source="reconcile")
    o.ingest_minute(candle("INFY", 10, 20, 102.0), source="reconcile")
    o.run_breakout_filter()
    assert [e.symbol for e in o.state.breakout_filter] == ["TCS"]
    day, raw = o.dump_breakout_zones()
    assert day == DAY and json.loads(raw)["TCS"] == [103.0, 97.0, 102.4]
    assert o.dump_breakout_zones() is None               # nothing new: nothing written

    after = engine("TCS", "INFY")                        # new process, stored candles, no tick yet
    after.ingest_minute(candle("TCS", 10, 20, 103.5))
    after.ingest_minute(candle("INFY", 10, 20, 102.0))
    after.run_breakout_filter()
    assert after.state.breakout_filter == [] and not after.breakout_judged("TCS", DAY)
    assert after.load_breakout_zones(DAY, raw) == 2
    after.run_breakout_filter()
    assert [e.symbol for e in after.state.breakout_filter] == ["TCS"]
    assert after.breakout_judged("INFY", DAY)            # judged: a stored INFY row is a withdrawn one


def test_evening_restart_uses_the_slot_saved_in_the_morning(clock):
    o = engine("TCS")
    tick(o, "TCS", at(10, 14, 59), 102.4)
    _day, saved = o.sp_tracker.dump()
    evening = engine("TCS")
    evening.sp_tracker.load(DAY, saved)
    clock.now = at(14, 0)
    assert evening._exact_first_hour_zones(clock.now) == {}          # a tick will still come
    clock.now = at(17, 15)
    assert evening._exact_first_hour_zones(clock.now) == {"TCS": (103.0, 97.0, 102.4)}


def test_evening_restart_refuses_a_slot_the_feed_never_finished(clock):
    o = engine("TCS")
    tick(o, "TCS", at(10, 12, 0), 101.0)                             # feed was minutes behind
    _day, saved = o.sp_tracker.dump()
    evening = engine("TCS", first_hour=False)
    evening.sp_tracker.load(DAY, saved)
    clock.now = at(17, 15)
    assert evening._exact_first_hour_zones(clock.now) == {}


# --- price and day % ---------------------------------------------------------------


def test_price_is_the_newest_trade_not_the_last_finished_minute():
    o = engine("TCS")
    o.ingest_minute(candle("TCS", 10, 20, 103.5))
    assert o.newest_price("TCS") == (103.5, None)
    tick(o, "TCS", at(10, 21, 40), 104.2)
    assert o.newest_price("TCS") == (104.2, at(10, 21, 40))
    o.feed_source, o.last_prices["TCS"] = "rest_fallback", 104.9
    assert o.newest_price("TCS")[0] == 104.9


def test_day_change_is_against_the_previous_close():
    p = PrevCloses()
    p.start_day(DAY, {}, {"TCS": 98.0, "BOSCHLTD": 55_000.0})
    assert p.change_pct("TCS", 102.9, 100.0, DAY) == 5.0             # stored close until quotes arrive
    assert p.note_quotes(at(10, 0), {"TCS": {"close": 98.0}, "BOSCHLTD": {"close": 2_750.0}})
    assert not p.note_quotes(at(10, 1), {"TCS": {"close": 98.0}})
    assert p.change_pct("BOSCHLTD", 3_270.0, 2_815.0, DAY) == 18.91  # split day: the adjusted close
    assert p.change_pct("NEWCO", 100.0, 99.0, DAY) is None           # unknown, never 0.00
    p.official.pop("BOSCHLTD")                                       # split day, exchange's close not seen
    assert p.change_pct("BOSCHLTD", 3_270.0, 2_815.0, DAY) is None   # not the change since the open
    assert p.change_pct("TCS", 102.9, 100.0, DAY + timedelta(days=1)) is None


def test_quotes_after_the_close_do_not_replace_the_previous_close():
    p = PrevCloses()
    p.start_day(DAY, {"TCS": 98.0}, {})
    assert not p.note_quotes(at(15, 45), {"TCS": {"close": 104.0}})
    assert p.official == {"TCS": 98.0}


def test_day_open_is_known_after_a_restart():
    o = engine("TCS")
    assert o.day_open("TCS", DAY) == 100.0                           # first stored candle
    tick(o, "TCS", at(10, 21), 104.2)
    assert o.day_open("TCS", DAY) == 100.0
    late = engine("TCS", first_hour=False)
    late.ingest_minute(candle("TCS", 11, 0, 103.0))
    assert late.day_open("TCS", DAY) is None                         # 11:00 is not an open


# --- what the page is told ------------------------------------------------------------


def test_board_status_reports_delay_only_while_trading():
    o = engine("TCS")
    tick(o, "TCS", at(10, 29, 0), 102.0)
    live = payloads.board_status(o, at(10, 31, 30))
    assert (live["phase"], live["delay_s"], live["judged"], live["tracked"]) == ("open", 150, 0, 1)
    assert live["as_of"] == "2026-12-23T10:29:00+05:30"
    assert payloads.board_status(o, at(15, 20))["phase"] == "open"
    assert payloads.board_status(o, at(15, 35))["phase"] == "auction"
    closed = payloads.board_status(o, at(17, 0))
    assert (closed["phase"], closed["delay_s"]) == ("closed", None)
    saturday = payloads.board_status(o, at(11, 0, day=date(2026, 12, 26)))
    assert (saturday["phase"], saturday["as_of"]) == ("closed", None)


def test_after_a_restart_the_status_is_dated_by_the_stored_candles():
    o = engine("TCS")
    assert payloads.board_status(o, at(17, 0))["as_of"] == "2026-12-23T10:15:00+05:30"


@pytest.mark.asyncio
async def test_payload_and_price_frame_agree(clock):
    o = engine("TCS", "LATE")
    o.prev_closes.start_day(DAY, {"TCS": 98.0, "LATE": 98.0}, {})
    for s in ("TCS", "LATE"):
        tick(o, s, at(10, 14, 59), 102.4)
        tick(o, s, at(10, 16, 1), 102.4)
    o.ingest_minute(candle("TCS", 10, 20, 103.5), source="reconcile")
    o.ingest_minute(candle("LATE", 11, 40, 96.0), source="reconcile")   # outside 10:15-11:15
    tick(o, "TCS", at(11, 41), 102.9)
    clock.now = at(11, 41, 2)
    o.run_breakout_filter()

    body = await payloads.build_stocks_payload(o)
    row = {r["symbol"]: r for r in body["stocks"]}
    assert (row["TCS"]["live_price"], row["TCS"]["day_change_pct"]) == (102.9, 5.0)
    assert (row["TCS"]["one_hour_sp"], row["TCS"]["breakout_time"]) == (90.0, "10:21 AM")
    assert row["LATE"]["breakdown_time"] == "11:41 AM" and not row["LATE"]["sp_panel_eligible"]
    assert (body["board"]["judged"], body["board"]["delay_s"]) == (2, 2)

    # sent without the generic encoder, so it must already be what that would produce
    assert json.dumps(body) == json.dumps(to_ist_jsonable(body))

    frame = payloads.build_board_prices(o, clock.now)
    assert frame["prices"] == {"TCS": [102.9, 5.0]}      # only stocks on the board
    json.dumps(frame)                                    # goes out as is


@pytest.mark.asyncio
async def test_price_frames_go_out_only_when_a_price_moved():
    sent = []

    class _Manager:
        def wanted(self, event):
            return event == "board_prices"

        async def broadcast(self, msg):
            sent.append(msg)

    o = engine("TCS")
    for ts in (at(10, 14, 59), at(10, 16, 1)):
        tick(o, "TCS", ts, 102.4)
    o.ingest_minute(candle("TCS", 10, 20, 103.5), source="reconcile")
    o._breakout_zones["TCS"] = (DAY, *ZONE)
    o.state.breakout_filter = build_breakout_filter(
        [("TCS", "IT", False)], o.books, zones={"TCS": ZONE}, require_exact_zone=True)
    source = SimpleNamespace(live_stock_quotes=lambda: {"TCS": {"close": 98.0}})
    feed = BoardFeed(o, source, _Manager(), persistence=False)

    await feed.step(at(10, 30))
    await feed.step(at(10, 30, 3))
    assert len(sent) == 1 and sent[0]["prices"]["TCS"][1] == 4.49      # 102.4 against 98
    tick(o, "TCS", at(10, 30, 5), 102.9)
    await feed.step(at(10, 30, 6))
    assert len(sent) == 2 and sent[1]["prices"] == {"TCS": [102.9, 5.0]}
    await feed.step(at(16, 0))                                         # market closed
    assert len(sent) == 2


# --- what is kept in the database ------------------------------------------------------


@pytest.fixture
async def db(tmp_path, monkeypatch):
    engine_ = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'board.db'}")
    async with engine_.begin() as conn:
        for m in (models.SystemSetting, models.Candle1m):
            await conn.run_sync(lambda c, t=m.__table__: t.create(c))
    monkeypatch.setattr(session, "_engine", engine_)
    monkeypatch.setattr(session, "_sessionmaker", async_sessionmaker(engine_, expire_on_commit=False))
    yield engine_
    await engine_.dispose()


@pytest.mark.asyncio
async def test_zones_round_trip_through_the_database(db):
    o = engine("TCS")
    o._breakout_zones["TCS"], o._zones_unsaved = (DAY, *ZONE), True
    await persistence.save_breakout_zones(o)
    fresh = engine("TCS")
    assert await persistence.load_breakout_zones(fresh, DAY) == 1
    assert fresh._breakout_zones == {"TCS": (DAY, *ZONE)}
    assert await persistence.load_breakout_zones(engine("TCS"), DAY + timedelta(days=1)) == 0


@pytest.mark.asyncio
async def test_zones_are_saved_again_after_a_database_error(monkeypatch):
    async def _down(*_a):
        raise RuntimeError("db down")

    monkeypatch.setattr(repository, "set_system_setting", _down)
    o = engine("TCS")
    o._breakout_zones["TCS"], o._zones_unsaved = (DAY, *ZONE), True
    await persistence.save_breakout_zones(o)
    assert o.dump_breakout_zones() is not None


@pytest.mark.asyncio
async def test_previous_closes_are_read_once_and_saved_for_the_day(db, monkeypatch):
    prev = date(2026, 12, 22)
    async with session.get_sessionmaker()() as s:
        for m, close in ((5, 97.0), (6, 97.4), (7, 97.8), (8, 98.1), (9, 98.0)):
            s.add(models.Candle1m(symbol="TCS", trade_date=prev, start=at(15, m, day=prev),
                                  open=close, high=close, low=close, close=close, volume=1.0))
        s.add(models.Candle1m(symbol="TCS", trade_date=prev, start=at(11, 0, day=prev),
                              open=90.0, high=90.0, low=90.0, close=90.0, volume=1.0))
        await s.commit()
    assert await repository.load_prev_session_closes(DAY) == {"TCS": 98.0}

    o = engine("TCS")
    source = SimpleNamespace(live_stock_quotes=lambda: {"TCS": {"close": 98.05}})
    feed = BoardFeed(o, source, SimpleNamespace(wanted=lambda event: False), persistence=True)
    await feed.step(at(10, 30))
    assert o.prev_closes.stored == {"TCS": 98.0} and o.prev_closes.official == {"TCS": 98.05}
    saved = await repository.get_system_setting("sfprev:2026-12-23")
    assert json.loads(saved) == {"TCS": 98.05}           # the key Sector Scope & Stocks reads

    restarted = engine("TCS")                            # evening: no live quotes any more
    feed = BoardFeed(restarted, SimpleNamespace(), SimpleNamespace(wanted=lambda event: False), persistence=True)
    await feed.step(at(17, 0))
    assert restarted.prev_closes.official == {"TCS": 98.05}
