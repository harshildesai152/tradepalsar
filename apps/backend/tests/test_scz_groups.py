"""The three stock groups of the SCZ page: NON NIFTY holds the liquid ones too, and the
liquid list follows the traded value of our own sessions."""
import asyncio
import json
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.routes import dashboard
from app.core.sector_map import load_sector_map
from app.core.timeframes import IST, set_holidays
from app.db import models, repository
from app.models.domain import Instrument
from app.services import scz_groups


def _inst(symbol, nifty=False):
    return Instrument(symbol=symbol, name=symbol, sector="IT", token=symbol, is_nifty=nifty, is_liquid=True)


def _orch(liquid=(), events=None):
    return SimpleNamespace(
        instruments=[_inst("TCS", True), _inst("COFORGE"), _inst("SAGILITY")],
        scz_liquid=frozenset(liquid), state=SimpleNamespace(cz_events=events or {}, updated_at=None))


def test_a_stock_outside_nifty_is_liquid_only_when_it_is_on_todays_list():
    assert scz_groups.categories(_orch({"COFORGE"})) == {
        "TCS": "NIFTY", "COFORGE": "NON_NIFTY_LIQUID", "SAGILITY": "NON_NIFTY"}


def test_most_traded_leaves_nifty_out_and_keeps_the_count():
    avg = {"TCS": 900.0, "COFORGE": 500.0, "SAGILITY": 100.0}
    assert scz_groups.most_traded(avg, _orch().instruments, 1) == {"COFORGE"}


def test_one_session_moves_the_average_by_a_twentieth():
    out = scz_groups.add_session({"A": 100.0, "B": 50.0}, {"A": 300.0, "C": 40.0})
    assert out == {"A": 110.0, "B": 50.0, "C": 40.0}


def test_the_starting_figures_cover_every_stock_of_the_list():
    crore = json.loads(scz_groups.SEED_FILE.read_text())["crore"]
    assert set(crore) == set(load_sector_map()) and min(crore.values()) > 0


@pytest.fixture
def db(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/t.db")
    maker = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(repository, "get_sessionmaker", lambda: maker)
    monkeypatch.setattr(repository, "get_engine", lambda: engine)

    async def make():
        async with engine.begin() as c:
            await c.run_sync(models.Base.metadata.create_all)
    asyncio.run(make())
    yield maker
    set_holidays([])


def _candle(symbol, day, crore):
    start = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    return models.Candle1m(symbol=symbol, trade_date=day, start=start,
                           open=100, high=100, low=100, close=100, volume=crore * 1e5)


def test_each_finished_session_is_added_once_and_a_holiday_never(db, tmp_path, monkeypatch):
    seed = tmp_path / "seed.json"
    seed.write_text(json.dumps({"day": "2026-12-23", "crore": {"TCS": 900, "COFORGE": 100, "SAGILITY": 90}}))
    monkeypatch.setattr(scz_groups, "SEED_FILE", seed)
    monkeypatch.setattr(scz_groups, "LIQUID_COUNT", 1)
    set_holidays([date(2026, 12, 25)])
    today = date(2026, 12, 29)
    monkeypatch.setattr(scz_groups, "datetime", SimpleNamespace(now=lambda _tz: datetime(2026, 12, 29, 9, 2)))

    async def go():
        async with db() as s:
            s.add_all([_candle("COFORGE", date(2026, 12, 24), 100), _candle("SAGILITY", date(2026, 12, 24), 1000),
                       _candle("COFORGE", date(2026, 12, 25), 9000), _candle("COFORGE", today, 9000)])
            await s.commit()
        orch, states = _orch(), []
        for _ in range(2):
            await scz_groups.refresh(orch)
            states.append(json.loads(await repository.get_system_setting(scz_groups.SETTING)))
        return orch, states

    orch, (first, second) = asyncio.run(go())
    assert first == second
    assert first["crore"]["SAGILITY"] == 135.5 and first["day"] == "2026-12-24"
    assert orch.scz_liquid == {"SAGILITY"}


def test_without_a_database_the_starting_figures_are_used(monkeypatch):
    async def broken(*_a, **_k):
        raise RuntimeError("no database")
    monkeypatch.setattr(repository, "get_system_setting", broken)
    orch = _orch()
    asyncio.run(scz_groups.refresh(orch))
    assert orch.scz_liquid == {"COFORGE", "SAGILITY"}


def test_non_nifty_answers_with_the_liquid_ones_too(monkeypatch):
    rows = [{"symbol": s, "sector": "IT", "cz_number": 1, "status": "ACTIVE", "category": c}
            for s, c in (("TCS", "NIFTY"), ("COFORGE", "NON_NIFTY_LIQUID"), ("SAGILITY", "NON_NIFTY"))]

    async def payload(_orch):
        return rows
    monkeypatch.setattr(dashboard, "build_cz_payload", payload)
    monkeypatch.setattr(dashboard, "cz_status", lambda *_a: {})
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(orchestrator=_orch())))

    def symbols(category):
        return [r["symbol"] for r in asyncio.run(dashboard.cz_overall(request, category=category))["cz"]]
    assert symbols("NON_NIFTY") == ["COFORGE", "SAGILITY"]
    assert symbols("NON_NIFTY_LIQUID") == ["COFORGE"] and symbols("NIFTY") == ["TCS"]
