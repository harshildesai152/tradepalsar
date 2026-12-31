"""The option contracts of each stock follow the broker's newest contract file.

31 Dec 2026: the list was made on the evening before and kept while the server ran, the
exchange changed the strikes overnight, and 186 of 224 stocks were dropped from every pass.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from app.data.angel_one import AngelOneDataSource
from tests.test_stock_oi_rollover import _scrip


def _file(*strikes):
    return [_scrip("TCS", "25JAN2099", k, side, f"{k}{side}") for k in strikes for side in ("CE", "PE")]


def _source(files):
    """A source whose contract file is the next of `files` each time it is read anew."""
    s = AngelOneDataSource()
    s._instruments = [SimpleNamespace(symbol="TCS")]
    s.reads = 0

    async def of_today():
        if s._scrip_cache is None:
            f = files[min(s.reads, len(files) - 1)]
            s.reads += 1
            if isinstance(f, Exception):
                raise f
            s._scrip_cache = ("day", f)
            s._scrip_no += 1
        return s._scrip_cache[1]

    s._scrip_master_of_today = of_today
    return s


def _strikes(s):
    return sorted({r["strike"] for r in s._stk_opt_chains["TCS"]["rows"]})


def test_the_list_is_made_again_from_each_new_file():
    s = _source([_file(3000, 3100), _file(3100, 3200)])

    async def run():
        await s._ensure_stock_option_index()
        first = s._stk_opt_chains
        await s._ensure_stock_option_index()
        assert s._stk_opt_chains is first and _strikes(s) == [3000, 3100]      # same file: kept
        s._scrip_cache = None                                                  # the file of the next morning
        await s._ensure_stock_option_index()
        assert _strikes(s) == [3100, 3200]

    asyncio.run(run())


def test_a_refused_file_keeps_the_list_of_before():
    s = _source([_file(3000), RuntimeError("refused")])

    async def run():
        await s._ensure_stock_option_index()
        s._scrip_cache = None
        await s._ensure_stock_option_index()
        assert _strikes(s) == [3000]

    asyncio.run(run())


def _sweep(s, dead):
    """One pass in which the broker does not know the `dead` tokens."""
    async def quote(pool, name, call, retry_on_rate_limit=True):
        asked = call(SimpleNamespace(getMarketData=lambda mode, exchangeTokens: exchangeTokens["NFO"]))
        return {"data": {"fetched": [{"symbolToken": t, "opnInterest": 10, "ltp": 1} for t in asked if t not in dead]}}

    async def prices(symbols):
        return {}

    s._execute_retry_once, s._spot_and_futures_quotes, s._general_pool = quote, prices, None
    return s.fetch_stock_option_oi()


def test_a_pass_with_many_incomplete_stocks_reads_the_file_again():
    names = [f"S{i}" for i in range(8)]

    def file(*strikes):
        return [_scrip(n, "25JAN2099", k, side, f"{n}{k}{side}") for n in names for k in strikes for side in ("CE", "PE")]

    s = _source([file(3000, 3100), file(3100, 3200)])
    s._instruments = [SimpleNamespace(symbol=n) for n in names]
    dead = {f"{n}3000{side}" for n in names for side in ("CE", "PE")}

    async def run():
        assert await _sweep(s, dead) == {}                      # the dropped strike is still asked
        assert s.reads == 2
        assert set(await _sweep(s, dead)) == set(names)          # the next pass is complete
        await _sweep(s, {t["token"] for t in file(3100, 3200)})
        assert s.reads == 2                                      # not again within 30 minutes

    asyncio.run(run())
