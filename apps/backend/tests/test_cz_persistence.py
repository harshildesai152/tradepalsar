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
