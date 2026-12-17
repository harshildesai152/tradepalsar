"""save_candles_bulk inserts in bounded chunks so the event loop stays free.

One statement for a whole sweep compiled for ~4s of synchronous CPU on the
event loop (measured), which is what tripped Render's 5s /api/health timeout
and had the service killed every few minutes on 2026-12-17. Chunking must not
change a single thing about what ends up in the table.
"""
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


def _many(n: int):
    """n distinct candles spread over symbols and minutes."""
    out = []
    for i in range(n):
        out.append(minute_candle(f"SYM{i // 300}", 9 + (i % 300) // 60, (i % 300) % 60,
                                 100 + i, 101 + i, 99 + i, 100.5 + i))
    return out


async def test_a_batch_larger_than_one_chunk_is_fully_written(db):
    """Spanning several chunks must store every row -- an off-by-one in the
    range() would silently drop the tail, losing candles SP and CZ read."""
    n = repository._CANDLE_INSERT_CHUNK * 2 + 7      # deliberately not a multiple
    candles = _many(n)
    written = await repository.save_candles_bulk(candles)
    assert written == n
    async with session.get_sessionmaker()() as s:
        stored = (await s.execute(select(models.Candle1m))).scalars().all()
    assert len(stored) == n
    # SQLite gives the timestamps back without tzinfo, so compare on the same
    # footing rather than on tz-aware vs naive datetimes.
    def key(sym, start):
        return (sym, start.replace(tzinfo=None) if start.tzinfo is None
                else start.astimezone(tz=None).replace(tzinfo=None))
    assert len({key(c.symbol, c.start) for c in candles}) == n
    assert len({(r.symbol, r.start) for r in stored}) == n


async def test_chunking_preserves_last_piece_wins_across_chunk_edges(db):
    """The de-dupe that keeps the LAST piece of a repeated minute runs before
    chunking, so a minute repeated in two different chunks still collapses to
    the later value rather than the earlier one winning by insert order."""
    filler = _many(repository._CANDLE_INSERT_CHUNK)
    first = minute_candle("AUBANK", 10, 40, 950, 951, 949, 950)
    merged = minute_candle("AUBANK", 10, 40, 950, 951, 948.4, 949)
    # first and merged land either side of a chunk boundary
    n = await repository.save_candles_bulk([first, *filler, merged], overwrite=True)
    assert n == repository._CANDLE_INSERT_CHUNK + 1
    async with session.get_sessionmaker()() as s:
        row = (await s.execute(
            select(models.Candle1m).where(models.Candle1m.symbol == "AUBANK")
        )).scalars().one()
    assert (row.low, row.close) == (948.4, 949)


async def test_overwrite_false_still_does_not_clobber_across_chunks(db):
    """The live flush must never overwrite a stored candle, chunked or not."""
    original = minute_candle("AUBANK", 10, 40, 950, 951, 949, 950)
    await repository.save_candles_bulk([original])
    later = minute_candle("AUBANK", 10, 40, 1, 1, 1, 1)
    await repository.save_candles_bulk([later, *_many(repository._CANDLE_INSERT_CHUNK + 5)])
    async with session.get_sessionmaker()() as s:
        row = (await s.execute(
            select(models.Candle1m).where(models.Candle1m.symbol == "AUBANK")
        )).scalars().one()
    assert (row.open, row.close) == (950, 950)   # untouched


async def test_empty_and_single_row_batches_still_work(db):
    assert await repository.save_candles_bulk([]) == 0
    assert await repository.save_candles_bulk([minute_candle("X", 9, 20, 1, 2, 0.5, 1.5)]) == 1
