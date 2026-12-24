"""CZ page: right zones on tick-built candles, no false breaks, and an honest answer
while the server starts, on a holiday and after a restart (24 Dec 2026 review).

That day the 11:15 zones went from 80 stocks to 59 at a restart: the hours were folded
from sampled ticks, and the repairs that correct them were waiting for a sweep that
held their lock for over an hour.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.engine.orchestrator as orch_mod
import app.scheduler.schedule as sched_mod
from app.api.payloads import build_cz_payload, cz_status
from app.core.timeframes import IST
from app.db import models, persistence, repository, session
from app.engine.aggregator import SymbolCandleBook
from app.engine.cz_engine import evaluate_symbol_cz, latest_cz_per_number
from app.engine.orchestrator import Orchestrator
from app.engine.sp_live import SpTracker
from app.models.domain import Candle, CZStatus, Instrument

DAY = datetime(2026, 12, 23)
S = "ABC"


def at(h, m=0, s=0, day=DAY):
    return IST.localize(day.replace(hour=h, minute=m, second=s))


def bar(start, price, high=None, low=None):
    return Candle(symbol=S, start=start, end=start + timedelta(minutes=1), open=price,
                  high=high or price, low=low or price, close=price)


def ticks(*hours, upto=None, day=DAY):
    """A book built from our own ticks. One (high, low) per 1H candle, flat in between."""
    book = SymbolCandleBook(S)
    for i, (hi, lo) in enumerate(hours):
        mid = round((hi + lo) / 2, 2)
        for m in range(60):
            start = at(9, 15, day=day) + timedelta(hours=i, minutes=m)
            if upto is not None and start >= upto:
                return book
            book.add_minute(bar(start, mid, hi if m == 20 else None, lo if m == 30 else None), live=True)
    return book


def zones(book, **kw):
    return latest_cz_per_number(evaluate_symbol_cz(S, "IT", book, **kw))


# --- the hour candles ----------------------------------------------------------------

def test_a_high_our_ticks_missed_does_not_make_a_zone():
    book = ticks((110, 100), (109.9, 101), upto=at(11, 16))
    assert len(zones(book)) == 1                                     # looks inside
    # The exchange's day high moved from 110 to 110.4 in that hour: it was not.
    assert zones(book, day_marks=[(110, 100), (110.4, 100), None, None, None, None]) == []


def test_the_base_is_the_exchange_first_hour():
    book = ticks((109.5, 100.5), (109.8, 100.2), upto=at(11, 16))    # first hour sampled too narrow
    assert zones(book) == []
    (cz1,) = zones(book, day_marks=[(110, 100), (110, 100), None, None, None, None])
    assert (cz1.base_high, cz1.base_low, cz1.cz_range) == (110, 100, 9.09)


def test_a_rolling_base_takes_the_new_day_high():
    # 2nd hour breaks the range (true high 112, sampled 111), the 3rd stays below 112.
    book = ticks((110, 100), (111, 101), (111.5, 102), upto=at(12, 16))
    assert zones(book) == []
    (cz1,) = zones(book, day_marks=[(110, 100), (112, 100), (112, 100), None, None, None])
    assert (cz1.base_high, cz1.base_low) == (112, 101)
    assert cz1.formation_time == at(12, 15)


def test_broker_minutes_are_taken_as_they_are():
    book = ticks((110, 100), (109.9, 101), upto=at(11, 16))
    for c in book.day_minutes():
        book.add_minute(c)                                           # the broker's own
    assert len(zones(book, day_marks=[(110, 100), (110.4, 100), None, None, None, None])) == 1


def test_zone_forms_at_the_hour_even_without_a_trade_in_its_last_minute():
    book = ticks((110, 100), (109, 101), upto=at(11, 13))
    book.add_minute(bar(at(11, 16), 105), live=True)
    assert zones(book)[0].formation_time == at(11, 15)


# --- complete minutes only -----------------------------------------------------------

def test_a_half_finished_minute_is_neither_a_break_nor_the_end_of_the_hour():
    book = ticks((110, 100), (109, 101), upto=at(11, 15))
    lag = (at(11, 14, 30), at(11, 14, 35))                           # processing is 30 s behind
    assert zones(book, reach=lag) == []                              # 11:14 is still being filled
    assert len(zones(book, reach=(at(11, 15, 2), at(11, 15, 8)))) == 1

    book.add_minute(bar(at(11, 15), 110.5), live=True)               # outside, so far
    (cz1,) = zones(book, reach=(at(11, 15, 40), at(11, 15, 42)))
    assert cz1.status is CZStatus.ACTIVE
    (cz1,) = zones(book, reach=(at(11, 16, 1), at(11, 16, 3)))
    assert cz1.status is CZStatus.BREAKOUT and cz1.breakout_time == at(11, 16)


# --- the exchange's hour marks -------------------------------------------------------

def _feed(tracker, when, high, low, price=105.0, sym=S):
    tracker.on_quote(sym, when, price, 104.0, high, low)


def test_hour_mark_is_the_day_range_of_the_last_trade_before_the_close():
    t = SpTracker()
    _feed(t, at(10, 14, 58), 110, 100)
    _feed(t, at(10, 15, 1), 111, 100)
    _feed(t, at(10, 14, 59), 110.5, 100)      # processed late, still before the close
    assert t.hour_mark(S, 0) == (110.5, 100)
    assert t.hour_mark(S, 1) is None          # 11:15 not reached


def test_no_mark_when_the_feed_was_down_at_the_close():
    t = SpTracker()
    _feed(t, at(11, 10), 110, 100)            # then silence until
    _feed(t, at(11, 40), 112, 100)
    assert t.hour_mark(S, 1) is None
    _feed(t, at(11, 14, 55), 110, 100, sym="OTHER")
    assert t.hour_mark(S, 1) == (110, 100)    # the feed was up, this stock just did not trade


# --- the scan ------------------------------------------------------------------------

@pytest.fixture
def clock(monkeypatch):
    class Clock(datetime):
        current = at(11, 30)

        @classmethod
        def now(cls, tz=None):
            return cls.current.astimezone(tz) if tz else cls.current.replace(tzinfo=None)

    for mod in (orch_mod, repository):
        monkeypatch.setattr(mod, "datetime", Clock)
    return Clock


def engine(book):
    o = Orchestrator()
    o.instruments = [Instrument(symbol=S, token="1", sector="IT", is_nifty=True)]
    o.books = {S: book}
    return o


def state(o):
    return [(e.cz_number, e.status.value) for e in o.state.cz_events.get(S, [])]


def test_scan_uses_the_marks_and_keeps_them_over_a_restart(clock):
    o = engine(ticks((110, 100), (109.9, 101), upto=at(11, 16)))
    _feed(o.sp_tracker, at(10, 14, 58), 110, 100)
    _feed(o.sp_tracker, at(11, 14, 58), 110.4, 100)
    clock.current = at(11, 15, 40)
    _feed(o.sp_tracker, at(11, 15, 30), 110.4, 100)
    _feed(o.sp_tracker, at(11, 16, 20), 110.4, 100)
    clock.current = at(11, 16, 25)
    o.run_cz()
    assert state(o) == []
    day, raw = o.dump_cz_marks()
    assert o.dump_cz_marks() is None          # nothing new

    again = engine(ticks((110, 100), (109.9, 101), upto=at(11, 16)))
    again.run_cz()
    assert state(again) == [(1, "ACTIVE")]    # without them
    again = engine(ticks((110, 100), (109.9, 101), upto=at(11, 16)))
    assert again.load_cz_marks(day, raw) == 1
    again.run_cz()
    assert state(again) == []


def test_nothing_is_scanned_or_changed_while_the_server_starts(clock):
    o = engine(ticks((110, 100), (109, 101), upto=at(11, 20)))
    o.restoring = True
    o.run_cz()
    assert state(o) == [] and o.cz_changed is False
    assert cz_status(o, at(11, 30))["ready"] is False
    o.run_cz(force=True)
    o.restoring = False
    assert state(o) == [(1, "ACTIVE")]
    assert cz_status(o, at(11, 30))["ready"] is True


def test_a_holiday_keeps_the_last_session(clock):
    o = engine(ticks((110, 100), (109, 101), upto=at(11, 20)))
    o.run_cz()
    clock.current = at(11, 30, day=DAY + timedelta(days=2))          # no candle of that day
    o.run_cz()
    assert state(o) == [(1, "ACTIVE")] and o.cz_changed is False
    status = cz_status(o, clock.current)
    assert (status["trade_date"], status["session_date"]) == ("2026-12-25", "2026-12-23")
    # ... and a trading day does not.
    o.books[S].add_minute(bar(at(9, 15, day=DAY + timedelta(days=2)), 105), live=True)
    o.run_cz()
    assert state(o) == []


def test_the_last_hour_closes_by_the_clock(clock):
    """No trade follows the 15:15 close: the auction begins."""
    o = engine(ticks((120, 90), (125, 91), (130, 92), (135, 93), (140, 94), (139, 95)))
    _feed(o.sp_tracker, at(15, 14, 58), 140, 90)
    clock.current = at(15, 15, 40)
    o.run_cz()
    assert state(o) == []
    clock.current = at(15, 17, 10)
    o.run_cz()
    assert state(o) == [(1, "ACTIVE")]


def test_unconfirmed_zones_are_the_ones_to_ask_the_broker_about(clock):
    book = ticks((110, 100), (109, 101), upto=at(11, 15))
    o = engine(book)
    book.add_minute(bar(at(11, 15), 110.05), live=True)              # 5 paise past the edge
    o.run_cz()
    o.last_prices[S] = 105.0
    assert state(o) == [(1, "BREAKOUT")] and o.cz_unconfirmed() == [S]
    book.add_minute(bar(at(11, 15), 109.95))                         # the broker's candle
    o.run_cz()
    assert state(o) == [(1, "ACTIVE")]                               # there was no break
    assert o.cz_unconfirmed() == []


def test_a_break_right_after_a_gap_is_checked(clock):
    book = ticks((110, 100), (109, 101), upto=at(11, 18))
    book.add_minute(bar(at(11, 20), 112), live=True)                 # 11:18 and 11:19 were lost
    o = engine(book)
    o.run_cz()
    o.last_prices[S] = 112
    assert state(o) == [(1, "BREAKOUT")] and o.cz_unconfirmed() == [S]
    for m, price in ((18, 105), (19, 111), (20, 112)):
        book.add_minute(bar(at(11, m), price))
    o.run_cz()
    assert o.state.cz_events[S][0].breakout_time == at(11, 20)       # the true minute
    assert o.cz_unconfirmed() == []


# --- database ------------------------------------------------------------------------

@pytest.fixture
async def db(tmp_path, monkeypatch):
    engine_ = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'cz.db'}")
    async with engine_.begin() as conn:
        await conn.run_sync(lambda c: [m.__table__.create(c) for m in (models.CZEventRow, models.SystemSetting)])
    monkeypatch.setattr(session, "_engine", engine_)
    monkeypatch.setattr(session, "_sessionmaker", async_sessionmaker(engine_, expire_on_commit=False))
    monkeypatch.setattr(repository, "_cz_written", {})
    yield
    await engine_.dispose()


def _today_book(*hours, minutes):
    """Candles of the real today: the DB helpers use the real date."""
    now = datetime.now(IST)
    day = datetime(now.year, now.month, now.day)
    book = SymbolCandleBook(S)
    for c in ticks(*hours, upto=at(9, 15, day=day) + timedelta(minutes=minutes), day=day).day_minutes():
        book.add_minute(c, live=True)
    return book, day


async def test_restart_joins_the_stored_zones(db):
    book, day = _today_book((110, 100), (109, 101), minutes=125)
    o = engine(book)
    o.run_cz()
    (cz1,) = o.state.cz_events[S]
    broken = cz1.model_copy(update={"status": CZStatus.BREAKOUT, "breakout_time": at(11, 25, day=day)})
    ghost = cz1.model_copy(update={"symbol": "GHOST"})
    ahead = cz1.model_copy(update={"symbol": "AHEAD", "formation_time": at(14, 15, day=day)})
    await repository.save_cz_events({S: [broken], "GHOST": [ghost], "AHEAD": [ahead]})

    fresh = engine(book)
    fresh.books |= {"GHOST": book, "AHEAD": book}
    fresh.run_cz()
    await persistence.restore_cz(fresh)
    zones_now = fresh.state.cz_events
    assert zones_now[S][0].breakout_time == at(11, 25, day=day)      # recorded after the last candle
    assert "AHEAD" in zones_now                                      # the engine cannot know it yet
    assert "GHOST" not in zones_now                                  # it can, and there is none
    await persistence._save_cz(fresh)
    assert set(await repository.load_cz_events()) == {S, "AHEAD"}


def test_the_closest_call_is_checked_first(clock):
    o = engine(ticks((110, 100), (109.95, 101), upto=at(11, 20)))       # 0.05 % from the edge
    near = ticks((110, 100), (109.99, 101), upto=at(11, 20))             # 0.01 %
    clear = ticks((110, 100), (109, 101), upto=at(11, 20))
    for sym, book in (("NEAR", near), ("CLEAR", clear)):
        o.instruments.append(Instrument(symbol=sym, token=sym, sector="IT"))
        o.books[sym] = book
    assert o.cz_close_calls() == ["NEAR", S]


def test_the_quick_look_reports_only_a_change(clock):
    told = []
    o = engine(ticks((110, 100), (109, 101), upto=at(11, 20)))
    job = sched_mod.build_scheduler(o, on_update=told.append).get_job("cz_quick").func
    job()
    job()
    assert told == ["cz"]
    o.books[S].add_minute(bar(at(11, 20), 111), live=True)
    job()
    assert told == ["cz", "cz"] and state(o) == [(1, "BREAKOUT")]


async def test_a_restart_does_not_write_what_is_stored(db):
    book, _day = _today_book((110, 100), (109, 101), minutes=125)
    o = engine(book)
    o.run_cz()
    assert await persistence._save_cz(o) == 1
    repository._cz_written.clear()                                   # the new process
    fresh = engine(book)
    fresh.run_cz()
    await persistence.restore_cz(fresh)
    assert await persistence._save_cz(fresh) == 0


async def test_a_failed_save_keeps_the_corrections(monkeypatch):
    async def broken(*_a):
        raise OSError("db away")

    o = engine(SymbolCandleBook(S))
    o.cz_corrections = {(S, 1): None}
    monkeypatch.setattr(repository, "save_cz_events", broken)
    with pytest.raises(OSError):
        await persistence._save_cz(o)
    assert o.cz_corrections == {(S, 1): None}


async def test_rest_rows_carry_category_and_session(clock):
    o = engine(ticks((110, 100), (109, 101), upto=at(11, 20)))
    o.run_cz()
    (row,) = await build_cz_payload(o)
    assert (row["symbol"], row["category"], row["cz_range"]) == (S, "NIFTY", 9.09)


def test_the_route_answers_with_rows_filters_and_status(clock):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.routes.dashboard import router
    from app.core.jsonresponse import ISTJSONResponse

    o = engine(ticks((110, 100), (109, 101), upto=at(11, 20)))
    o.run_cz()
    api = FastAPI(default_response_class=ISTJSONResponse)
    api.include_router(router, prefix="/api")
    api.state.orchestrator = o
    with TestClient(api) as client:
        body = client.get("/api/cz?cz=1,2&status=ACTIVE").json()
        assert body["count"] == 1 and body["cz"][0]["formation_time"] == "2026-12-23T11:15:00+05:30"
        assert body["status"]["ready"] is True and body["status"]["session_date"] == "2026-12-23"
        assert body["updated_at"]
        assert client.get("/api/cz?status=BREAKOUT,BREAKDOWN").json()["cz"] == []


# --- the repairs ---------------------------------------------------------------------

class _Source:
    """A broker so slow that the whole universe never fits the budget."""

    def __init__(self):
        self.failed_candle_fetches, self.asked, self.stall = [], [], False

    async def fetch_historical_candles(self, frm, to, symbols=None, on_candles=None, pace=0):
        self.asked.append((frm.strftime("%H:%M"), list(symbols)))
        on_candles([Candle(symbol=s, start=frm, end=frm + timedelta(minutes=1), open=1, high=1, low=1, close=1)
                    for s in symbols])
        if self.stall and len(self.asked) >= 2:
            await asyncio.sleep(3600)
        return len(symbols)

    async def fetch_day_high_low(self):
        return {}


def _freeze(monkeypatch, when):
    import datetime as dt

    class Clock(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return when

    monkeypatch.setattr(dt, "datetime", Clock)


async def test_a_price_the_broker_does_not_have_is_asked_for_once(monkeypatch):
    _freeze(monkeypatch, at(12, 0))

    async def save(*_a, **_k):
        return None

    monkeypatch.setattr(repository, "save_candles_bulk", save)
    o = engine(ticks((110, 100), (109, 101), upto=at(12, 0)))
    src = _Source()
    day = {S: (111.0, 100.0)}                                             # 111 traded before 09:15

    async def ranges():
        return dict(day)

    src.fetch_day_high_low = ranges
    job = sched_mod.build_scheduler(o, source=src).get_job("hl_detector").func
    for _ in range(4):
        await job()
    assert len(src.asked) == 1                                            # seen twice, asked once
    day[S] = (112.0, 100.0)                                               # a new high our ticks missed
    await job()
    await job()
    assert len(src.asked) == 2


async def test_the_hourly_sweep_gives_up_in_time_and_goes_on_where_it_stopped(monkeypatch):
    _freeze(monkeypatch, at(10, 8))
    saved = []

    async def save(candles, overwrite=False):
        saved.extend(candles)

    monkeypatch.setattr(repository, "save_candles_bulk", save)
    real_wait = asyncio.wait_for
    budgets = []

    async def wait_for(aw, timeout):
        budgets.append(timeout)
        return await real_wait(aw, 0.05)

    monkeypatch.setattr(sched_mod.asyncio, "wait_for", wait_for)

    o = Orchestrator()
    o.set_instruments([Instrument(symbol=f"S{i:02}", token=str(i), sector="IT") for i in range(40)])
    src = _Source()
    src.stall = True
    job = sched_mod.build_scheduler(o, source=src).get_job("pre_sweep").func
    await job()
    assert 359 < budgets[0] <= 360
    first = [s for _f, batch in src.asked for s in batch]
    assert len(first) == 30 and {c.symbol for c in saved} == set(first)   # nothing is lost

    src.asked.clear()
    src.stall = False
    await job()
    assert src.asked[0][0] == "09:15"                                     # not finished: from the open again
    assert set(src.asked[0][1]) >= {f"S{i:02}" for i in range(30, 40)}    # the ones it never reached first
