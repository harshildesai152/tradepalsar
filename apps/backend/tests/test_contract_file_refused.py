"""Angel refuses its contract file now and then: the site then runs on the saved stock list."""
import asyncio
from types import SimpleNamespace

import httpx
import pytest

from app import main
from app.data import angel_one
from app.data.angel_one import AngelOneDataSource
from app.db import repository
from app.models.domain import Instrument

SAVED = [Instrument(symbol="SBIN", name="SBIN", sector="BANK", token="3045"),
         Instrument(symbol="OLDCO", name="OLDCO", sector="AUTO", token="9")]


@pytest.fixture
def refused(monkeypatch):
    """Every request for the file is answered 403; returns the list of requests made."""
    asked = []

    class Client:
        def __init__(self, **_kw): ...
        async def __aenter__(self): return self
        async def __aexit__(self, *_a): return False

        async def get(self, url):
            asked.append(url)
            return httpx.Response(403, request=httpx.Request("GET", url))
    monkeypatch.setattr(angel_one.httpx, "AsyncClient", Client)
    return asked


def test_the_saved_list_is_used_with_todays_sector_names(refused, monkeypatch):
    async def saved():
        return SAVED
    monkeypatch.setattr(repository, "load_instruments", saved)
    source = AngelOneDataSource()
    out = asyncio.run(main._stock_list(source, SimpleNamespace(persistence_enabled=True)))
    assert [(i.symbol, i.sector, i.is_nifty) for i in out] == [("SBIN", "BANKING", True), ("OLDCO", "AUTO", False)]
    assert source.contracts_missing and source._token_symbol == {"3045": "SBIN", "9": "OLDCO"}


def test_after_a_refusal_nobody_asks_again_for_a_while(refused):
    source = AngelOneDataSource()

    async def twice():
        for error in (httpx.HTTPStatusError, RuntimeError):
            with pytest.raises(error):
                await source._get_scrip_master()
    asyncio.run(twice())
    assert len(refused) == 1


def test_a_refused_refresh_keeps_the_file_we_have(refused):
    source = AngelOneDataSource()
    source._scrip_cache = ("day", ["rows"])
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(source.load_instruments(fresh=True))
    assert source._scrip_cache == ("day", ["rows"])


def test_the_live_feed_waits_for_the_file_and_then_loads_it(monkeypatch):
    source = AngelOneDataSource()
    source.use_saved_instruments(SAVED)
    tries, waits = [], []

    async def load(fresh=False):
        tries.append(1)
        if len(tries) < 3:
            raise RuntimeError("403")
        source.contracts_missing = False

    async def sleep(seconds):
        waits.append(seconds)

    async def stop():
        raise ZeroDivisionError      # the step after the wait
    monkeypatch.setattr(source, "load_instruments", load)
    monkeypatch.setattr(angel_one.asyncio, "sleep", sleep)
    monkeypatch.setattr(source, "_ensure_option_index", stop)

    async def go():
        async for _ in source.stream_minute_candles():
            pass
    with pytest.raises(ZeroDivisionError):
        asyncio.run(go())
    assert len(tries) == 3 and waits == [source.SCRIP_RETRY_SECONDS] * 2
