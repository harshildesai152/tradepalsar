"""save_cz_events: a committed break survives a later ACTIVE save for the SAME
zone, but is replaced when the CZ number now describes a DIFFERENT base."""
from __future__ import annotations

from datetime import datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.timeframes import IST
from app.db import models, repository, session
from app.engine.cz_engine import CZEvent
from app.models.domain import CZSignal, CZStatus


@pytest.fixture
async def db(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'cz.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: models.CZEventRow.__table__.create(c))
    monkeypatch.setattr(session, "_engine", engine)
    monkeypatch.setattr(repository, "_cz_written", {})
    monkeypatch.setattr(session, "_sessionmaker", async_sessionmaker(engine, expire_on_commit=False))
    yield engine
    await engine.dispose()


def _ev(hi, status, brk=None):
    t = IST.localize(datetime(2026, 12, 11, 11, 15))
    sig = {CZStatus.ACTIVE: CZSignal.FORMATION, CZStatus.BREAKOUT: CZSignal.BREAKOUT,
           CZStatus.BREAKDOWN: CZSignal.BREAKDOWN}[status]
    return CZEvent(symbol="ABC", sector="S", cz_number=1, base_high=hi, base_low=100.0,
                   cz_range=1.0, formation_time=t, last_seen_time=t,
                   breakout_time=t.replace(minute=40) if brk else None,
                   status=status, signal=sig)


async def _row():
    async with session.get_sessionmaker()() as s:
        return (await s.execute(select(models.CZEventRow))).scalars().one()


async def test_same_zone_break_is_kept(db):
    await repository.save_cz_events({"ABC": [_ev(110.0, CZStatus.BREAKOUT, brk=True)]})
    await repository.save_cz_events({"ABC": [_ev(110.0, CZStatus.ACTIVE)]})
    row = await _row()
    assert row.status == "BREAKOUT" and row.breakout_time is not None


async def test_different_zone_replaces_stale_break(db):
    await repository.save_cz_events({"ABC": [_ev(110.0, CZStatus.BREAKOUT, brk=True)]})
    await repository.save_cz_events({"ABC": [_ev(120.0, CZStatus.ACTIVE)]})
    row = await _row()
    assert (row.base_high, row.status, row.breakout_time) == (120.0, "ACTIVE", None)


async def test_terminal_save_overwrites(db):
    await repository.save_cz_events({"ABC": [_ev(110.0, CZStatus.BREAKOUT, brk=True)]})
    await repository.save_cz_events({"ABC": [_ev(110.0, CZStatus.BREAKDOWN, brk=True)]})
    assert (await _row()).status == "BREAKDOWN"


async def _rows():
    async with session.get_sessionmaker()() as s:
        return {r.symbol: r for r in (await s.execute(select(models.CZEventRow))).scalars()}


async def test_only_changed_rows_are_written(db):
    a, b = _ev(110.0, CZStatus.ACTIVE), _ev(120.0, CZStatus.ACTIVE).model_copy(update={"symbol": "XYZ"})
    assert await repository.save_cz_events({"ABC": [a], "XYZ": [b]}) == 2
    assert await repository.save_cz_events({"ABC": [a], "XYZ": [b]}) == 0
    broken = _ev(110.0, CZStatus.BREAKOUT, brk=True)
    assert await repository.save_cz_events({"ABC": [broken], "XYZ": [b]}) == 1
    assert (await _rows())["ABC"].status == "BREAKOUT"


def _on(day, status, brk=None):
    """An event of `day`: corrections apply to today's rows only."""
    e = _ev(110.0, status, brk)
    move = {k: getattr(e, k).replace(year=day.year, month=day.month, day=day.day)
            for k in ("formation_time", "last_seen_time", "breakout_time") if getattr(e, k)}
    return e.model_copy(update=move)


async def test_withdrawn_break_is_cleared(db):
    today = datetime.now(IST).date()
    await repository.save_cz_events({"ABC": [_on(today, CZStatus.BREAKOUT, brk=True)]})
    active = _on(today, CZStatus.ACTIVE)
    await repository.save_cz_events({"ABC": [active]}, {("ABC", 1): active})
    row = await _row()
    assert (row.status, row.signal, row.breakout_time) == ("ACTIVE", "FORMATION", None)


async def test_removed_zone_is_kept_as_expired_and_not_loaded_again(db):
    today = datetime.now(IST).date()
    xyz = _on(today, CZStatus.ACTIVE).model_copy(update={"symbol": "XYZ"})
    await repository.save_cz_events({"ABC": [_on(today, CZStatus.BREAKOUT, brk=True)], "XYZ": [xyz]})
    await repository.save_cz_events({"XYZ": [xyz]}, {("ABC", 1): None})
    row = (await _rows())["ABC"]
    assert (row.status, row.breakout_time) == ("EXPIRED", None)
    assert set(await repository.load_cz_events()) == {"XYZ"}
    # and it can come back
    await repository.save_cz_events({"ABC": [_on(today, CZStatus.ACTIVE)], "XYZ": [xyz]})
    assert (await _rows())["ABC"].status == "ACTIVE"
