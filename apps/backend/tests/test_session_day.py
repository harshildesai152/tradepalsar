"""A market holiday: every page stays on the last session until the next one opens.

25 Dec 2026 (Friday, Christmas) was treated as a new trading day: the boards went blank,
the collectors stored the standing OI again, and the next clean-up deleted the real session.
"""
from __future__ import annotations

import json
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core import timeframes as tf
from app.core.timeframes import IST
from app.db import models, repository, session
from app.services import market_calendar as mc
from app.services import oi_buildup
from app.services.saved_feed import SavedFeed

WED, THU, FRI, SAT, SUN, MON = (date(2026, 12, d) for d in range(23, 29))


def at(day: date, h: int, m: int) -> datetime:
    return IST.localize(datetime(day.year, day.month, day.day, h, m))


@pytest.fixture(autouse=True)
def _christmas(monkeypatch):
    monkeypatch.setattr(SavedFeed, "_stored", staticmethod(lambda: False))
    mc.HOLIDAYS.rows = [mc._holiday_row(FRI, "Christmas", {"Equity", "F&O"}, "Upstox")]
    mc.HOLIDAYS._on_rows()
    yield
    mc.forget()


@pytest.fixture
async def db(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'days.db'}")
    async with engine.begin() as conn:
        for m in (models.StockOptionOI, models.IndexOISummary5m, models.IndexOIStrike5m, models.SystemSetting):
            await conn.run_sync(lambda c, t=m.__table__: t.create(c))
    monkeypatch.setattr(session, "_engine", engine)
    monkeypatch.setattr(session, "_sessionmaker", async_sessionmaker(engine, expire_on_commit=False))
    monkeypatch.setattr(oi_buildup, "_closes", {})
    yield
    await engine.dispose()


@pytest.mark.parametrize("now, shown", [
    (at(THU, 9, 14), WED), (at(THU, 9, 15), THU), (at(THU, 23, 0), THU),
    (at(FRI, 8, 0), THU), (at(FRI, 11, 0), THU), (at(FRI, 23, 0), THU),
    (at(SUN, 12, 0), THU), (at(MON, 9, 14), THU), (at(MON, 9, 15), MON),
])
def test_the_last_session_stays_until_the_next_one_opens(now, shown):
    assert tf.session_day(now) == shown
    assert tf.is_market_open(now) == (now in (at(THU, 9, 15), at(MON, 9, 15)))


def test_a_day_without_trading_asked_by_a_page_gives_the_session_before_it():
    now = at(MON, 11, 0)
    assert [tf.session_day(now, asked=d) for d in (WED, FRI, SUN, MON)] == [WED, THU, THU, MON]
    assert tf.session_day(now, asked=date(2026, 12, 31)) == MON         # not here yet
    assert tf.session_day(at(FRI, 11, 0), asked=FRI) == THU


def test_without_a_list_every_weekday_trades():
    mc.forget()
    assert tf.is_trading_day(FRI) and tf.is_market_open(at(FRI, 11, 0))


async def test_rows_left_behind_on_a_holiday_neither_hide_nor_push_out_the_session(db, monkeypatch):
    async with session.get_sessionmaker()() as s:
        for day in (WED, THU, FRI):
            s.add(models.StockOptionOI(symbol="TCS", trade_date=day, bucket=at(day, 15, 30), strikes="{}"))
            for i in range(40):
                s.add(models.IndexOISummary5m(index_name="NIFTY 50", trade_date=day, expiry="29DEC2026",
                                              bucket=at(day, 10 + i // 20, i % 20 * 3), total_call_oi=1.0))
        await s.commit()
    monkeypatch.setattr(repository, "_today_ist", lambda: SAT)
    assert await repository.latest_stock_option_oi_date("TCS") == THU
    assert await repository.latest_index_oi_date("NIFTY 50") == THU
    await repository.cleanup_stock_option_oi()          # the 09:20 job kept only the holiday's rows
    async with session.get_sessionmaker()() as s:
        assert THU in (await s.execute(select(models.StockOptionOI.trade_date))).scalars().all()


def test_the_scheduled_scans_rest_on_a_holiday(monkeypatch):
    from app.engine.orchestrator import Orchestrator
    from app.scheduler import schedule

    orch, ran = Orchestrator(), []
    monkeypatch.setattr(orch, "run_mpi", lambda: ran.append("mpi"))
    run = schedule.build_scheduler(orch).get_job("mpi").func
    monkeypatch.setattr(schedule, "datetime", SimpleNamespace(now=lambda tz: at(FRI, 11, 0)))
    run()
    assert ran == []
    monkeypatch.setattr(schedule, "datetime", SimpleNamespace(now=lambda tz: at(THU, 11, 0)))
    run()
    assert ran == ["mpi"]


async def test_the_closing_index_board_is_measured_from_the_close_before(db):
    """After the close a quote's own "close" is already that day's: the cards read 0.00 %."""
    from app.engine.orchestrator import Orchestrator
    from app.main import _closing_index_board

    async def fetch_indices():
        return {"NIFTY 50": {"ltp": 25250.0, "change": 0.0, "pct_change": 0.0, "high": 25300.0, "low": 25010.0}}

    source, orch = SimpleNamespace(fetch_indices=fetch_indices), Orchestrator()
    assert (await _closing_index_board(orch, source, THU, True))[1] is False      # nothing to measure from
    oi_buildup._closes.clear()
    await repository.set_system_setting(f"oibprev:{THU}", json.dumps({"NIFTY 50": {"spot": 25000.0, "fut": {}}}))
    board, certain = await _closing_index_board(orch, source, THU, True)
    assert certain and (board["NIFTY 50"]["change"], board["NIFTY 50"]["pct_change"]) == (250.0, 1.0)

    # the board we saw at the close is kept for a restart on the holiday
    orch.indices = await fetch_indices()
    await _closing_index_board(orch, source, THU, True)
    again, certain = await _closing_index_board(Orchestrator(), SimpleNamespace(), THU, True)
    assert certain and again["NIFTY 50"]["pct_change"] == 1.0 and again["NIFTY 50"]["high"] == 25300.0


async def test_a_holiday_the_exchange_moved_is_a_normal_session(monkeypatch):
    """The list still says holiday, but stocks trade: they must not be left out all day."""
    from app.data import angel_one

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return at(FRI, 9, 16)

    monkeypatch.setattr(angel_one, "datetime", Clock)
    src = object.__new__(angel_one.AngelOneDataSource)
    for name, value in dict(_index_by_token={}, _idx_fut_token_map={}, _opt_token_map={}, _fut_token_symbol={},
                            _token_symbol={"13": "ABB"}, holiday_trades=set(),
                            settings=SimpleNamespace(use_futures_prices=False)).items():
        setattr(src, name, value)

    def tick(last_trade: datetime) -> set:
        src._on_tick([{"token": "13", "exchange_type": angel_one.EXCH_NSE_CM, "last_traded_price": 747200,
                       "exchange_timestamp": int(at(FRI, 9, 16).timestamp() * 1000),
                       "last_traded_timestamp": int(last_trade.timestamp())}])
        return src.holiday_trades

    assert tick(at(THU, 15, 29)) == set()       # a real holiday: the last session's trade, sent again
    assert tick(at(FRI, 9, 15)) == {"ABB"}

    await mc.not_a_holiday(FRI)
    assert tf.is_trading_day(FRI) and mc.closed_days() == {}
