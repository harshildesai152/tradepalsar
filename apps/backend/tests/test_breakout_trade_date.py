"""save_breakouts files a row under the date of the candle that produced it.

Regression: after a restart a book can still hold only yesterday's minutes.
A scan over those was filed under TODAY, so yesterday's breaks appeared on
today's board -- and since this writer only upserts, they stayed all session.
"""
import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

from app.core.timeframes import IST
from app.db import repository as repo


def _entry(symbol, when):
    return SimpleNamespace(
        symbol=symbol, sector="IT", direction="BREAKOUT",
        one_hour_sp=55.0, one_hour_high=110.0, one_hour_low=100.0,
        breakout_price=112.0, breakout_time=when, rank=1,
    )


def test_row_is_filed_under_its_candles_date(monkeypatch):
    written = []

    class _Session:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def execute(self, stmt):
            written.append(stmt.compile().params)
        async def commit(self): pass

    monkeypatch.setattr(repo, "get_sessionmaker", lambda: (lambda: _Session()))
    monkeypatch.setattr(repo, "_breakout_written", {})

    today = datetime.now(IST).replace(hour=10, minute=30, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)

    n = asyncio.run(repo.save_breakouts([_entry("FRESH", today), _entry("STALE", yesterday)]))
    assert n == 2
    by_symbol = {p["symbol"]: p["trade_date"] for p in written}
    assert by_symbol["FRESH"] == today.date()
    # the whole point: NOT today
    assert by_symbol["STALE"] == yesterday.date()


def test_unchanged_rows_are_not_rewritten(monkeypatch):
    calls = []

    class _Session:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def execute(self, stmt): calls.append(1)
        async def commit(self): pass

    monkeypatch.setattr(repo, "get_sessionmaker", lambda: (lambda: _Session()))
    monkeypatch.setattr(repo, "_breakout_written", {})

    when = datetime.now(IST).replace(hour=10, minute=30, second=0, microsecond=0)
    assert asyncio.run(repo.save_breakouts([_entry("A", when)])) == 1
    assert asyncio.run(repo.save_breakouts([_entry("A", when)])) == 0  # no second write
    assert len(calls) == 1
