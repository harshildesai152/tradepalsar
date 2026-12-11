"""save_candles_bulk(overwrite=True) with the same minute twice in one batch:
the last piece wins and nothing is refused (Postgres refused the whole batch)."""
from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db import models, repository, session
from tests.conftest import minute_candle


@pytest.fixture
async def db(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'c.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: models.Candle1m.__table__.create(c))
    monkeypatch.setattr(session, "_engine", engine)
    monkeypatch.setattr(session, "_sessionmaker", async_sessionmaker(engine, expire_on_commit=False))
    yield engine
    await engine.dispose()


async def test_same_minute_twice_last_piece_wins(db):
    first = minute_candle("AUBANK", 10, 40, 950, 951, 949, 950)
    merged = minute_candle("AUBANK", 10, 40, 950, 951, 948.4, 949)   # completed later
    other = minute_candle("AUBANK", 10, 41, 949, 950, 948.9, 949.5)
    n = await repository.save_candles_bulk([first, other, merged], overwrite=True)
    assert n == 2
    async with session.get_sessionmaker()() as s:
        rows = (await s.execute(select(models.Candle1m).order_by(models.Candle1m.start))).scalars().all()
    assert [(r.low, r.close) for r in rows] == [(948.4, 949), (948.9, 949.5)]
