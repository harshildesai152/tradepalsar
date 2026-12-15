"""The three Sectorial OI endpoints must share one build of the day.

A page visit asks for the sector list, the selected sector's detail and its
intraday series at the same time, and the page re-polls while it is open. Each
of those used to load EVERY stock's snapshots for the whole trading day and
rebuild every sector; by the afternoon that is ~21k rows with a full option
chain each, and three copies at once pushed the 512 MB instance out of memory.
The request then died with no response and the page showed "Network Error".
"""
import asyncio
from datetime import date, time

import pytest

import app.api.routes.sectorial_oi as R

D = date(2026, 12, 15)
EXP = date(2026, 12, 29)
ARGS = (D, time(9, 15), time(14, 26), [EXP])


@pytest.fixture(autouse=True)
def _clear_cache():
    R._METRICS_CACHE.clear()
    yield
    R._METRICS_CACHE.clear()


def _stub(monkeypatch, loads, rows=None):
    async def fake_rows(d, expiries=None):
        loads.append(d)
        await asyncio.sleep(0)  # a real load yields; the burst must still share one
        return [{"symbol": "X"}] if rows is None else rows

    async def fake_bases(expiries=None, before=None):
        return {}

    monkeypatch.setattr(R, "load_stock_option_oi_all", fake_rows)
    monkeypatch.setattr(R, "load_stock_option_oi_baselines", fake_bases)
    monkeypatch.setattr(R, "build_metrics", lambda *a, **k: {"sectors": {}, "as_of": None})


@pytest.mark.asyncio
async def test_concurrent_calls_load_the_day_once(monkeypatch):
    loads = []
    _stub(monkeypatch, loads)
    out = await asyncio.gather(*(R._metrics(*ARGS) for _ in range(3)))
    assert len(loads) == 1, "the page's three requests must not each load the day"
    assert out[0] is out[1] is out[2]


@pytest.mark.asyncio
async def test_repeat_call_is_served_from_the_shared_build(monkeypatch):
    loads = []
    _stub(monkeypatch, loads)
    first = await R._metrics(*ARGS)
    assert await R._metrics(*ARGS) is first
    assert len(loads) == 1


@pytest.mark.asyncio
async def test_a_different_range_is_built_separately(monkeypatch):
    loads = []
    _stub(monkeypatch, loads)
    a = await R._metrics(D, time(9, 15), time(14, 26), [EXP])
    b = await R._metrics(D, time(14, 0), time(14, 26), [EXP])
    assert len(loads) == 2 and a is not b


@pytest.mark.asyncio
async def test_expiry_order_is_not_a_different_range(monkeypatch):
    loads = []
    _stub(monkeypatch, loads)
    e2 = date(2027, 1, 27)
    await R._metrics(D, time(9, 15), time(14, 26), [EXP, e2])
    await R._metrics(D, time(9, 15), time(14, 26), [e2, EXP])
    assert len(loads) == 1


@pytest.mark.asyncio
async def test_the_build_is_dropped_once_it_goes_stale(monkeypatch):
    loads = []
    _stub(monkeypatch, loads)
    monkeypatch.setattr(R, "_metrics_ttl", lambda: 0.01)
    await R._metrics(*ARGS)
    await asyncio.sleep(0.05)
    await R._metrics(*ARGS)
    assert len(loads) == 2, "a stale build must be rebuilt, not served forever"


@pytest.mark.asyncio
async def test_only_a_couple_of_days_are_held_at_a_time(monkeypatch):
    loads = []
    _stub(monkeypatch, loads)
    for h in range(R._METRICS_CACHE_MAX + 3):
        await R._metrics(D, time(9, 15), time(10 + h, 0), [EXP])
    assert len(R._METRICS_CACHE) <= R._METRICS_CACHE_MAX


@pytest.mark.asyncio
async def test_an_empty_day_is_remembered_as_empty(monkeypatch):
    loads = []
    _stub(monkeypatch, loads, rows=[])
    assert await R._metrics(*ARGS) is None
    assert await R._metrics(*ARGS) is None
    assert len(loads) == 1
