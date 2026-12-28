"""Angel refuses its contract file now and then: the site then runs on the saved stock list."""
import asyncio
import json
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


def answer(monkeypatch, status, body=b""):
    """Every request for the file gets this answer; returns the list of requests made."""
    asked, real = [], httpx.AsyncClient

    def reply(request):
        asked.append(str(request.url))
        return httpx.Response(status, content=body)
    monkeypatch.setattr(angel_one.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(reply), **kw))
    return asked


@pytest.fixture
def refused(monkeypatch):
    return answer(monkeypatch, 403)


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


ROWS = [{"token": "3045", "symbol": "SBIN-EQ", "name": "SBIN", "expiry": "", "strike": "-1.000000",
         "lotsize": "1", "instrumenttype": "", "exch_seg": "NSE", "tick_size": "5.000000"},
        {"token": "77", "symbol": "ODD}, {NAME", "name": "Caf\u00e9 [x]", "expiry": "29DEC2026", "strike": "100",
         "lotsize": "750", "instrumenttype": "FUTSTK", "exch_seg": "NFO", "tick_size": "5.000000"}]


@pytest.mark.parametrize("indent", [None, 2])
@pytest.mark.parametrize("size", [1, 7, 100_000])
def test_the_rows_are_the_same_wherever_the_download_is_cut(size, indent):
    body = json.dumps(ROWS, ensure_ascii=False, indent=indent).encode()
    reader = angel_one._ScripReader()
    for at in range(0, len(body), size):
        reader.feed(body[at:at + size])
    assert [{k: row[k] for k in row.__slots__} for row in reader.finish()] == [
        {k: v for k, v in row.items() if k != "tick_size"} for row in ROWS]


@pytest.mark.parametrize("body", [json.dumps(ROWS).encode()[:-40], b"[]", b"", b"<html>Bad gateway</html>"])
def test_an_unreadable_file_counts_as_refused_and_keeps_the_old_one(monkeypatch, body):
    asked = answer(monkeypatch, 200, body)
    source = AngelOneDataSource()
    source._scrip_cache = ("day", ["rows"])

    async def twice():
        for error in (ValueError, RuntimeError):
            with pytest.raises(error):
                await source.load_instruments(fresh=True)
    asyncio.run(twice())
    assert source._scrip_cache == ("day", ["rows"]) and len(asked) == 1


def test_callers_at_the_same_moment_share_one_download(monkeypatch):
    asked = answer(monkeypatch, 200, json.dumps(ROWS).encode())
    source = AngelOneDataSource()

    async def three():
        return await asyncio.gather(*(source._get_scrip_master() for _ in range(3)))
    a, b, c = asyncio.run(three())
    assert a is b is c and [r.symbol for r in a] == ["SBIN-EQ", "ODD}, {NAME"] and len(asked) == 1
