"""SENSEX option OI: NSE and BSE number their contracts separately, so one token can be two contracts."""
import asyncio
import threading
from types import SimpleNamespace

from app.data.angel_one import AngelOneDataSource
from app.data.angel_ws import EXCH_BSE_FO, EXCH_NSE_FO

EXPIRY = "31DEC2098"


def _option(token, name, strike, side):
    return {"token": token, "symbol": f"{name}{strike}{side}", "strike": strike * 100.0, "expiry": EXPIRY}


def _source():
    """NIFTY 25000 CE and SENSEX 71000 PE are both token 1001; the RELIANCE future and SENSEX 78200 CE are both 1002."""
    src = AngelOneDataSource.__new__(AngelOneDataSource)
    contracts = {
        ("NFO", "OPTIDX", "NIFTY"): {EXPIRY: [_option("1001", "NIFTY", 25000, "CE"), _option("1003", "NIFTY", 25000, "PE")]},
        ("BFO", "OPTIDX", "SENSEX"): {EXPIRY: [_option("1001", "SENSEX", 71000, "PE"), _option("1002", "SENSEX", 78200, "CE")]},
    }

    async def index_contracts():
        return contracts

    for name, value in dict(
        settings=SimpleNamespace(use_futures_prices=False), _index_contracts=index_contracts, _opt_chains=None, _opt_token_map={},
        _index_by_token={}, _live_opt_chain_cache={}, _opt_cache_lock=threading.Lock(), _opt_ws_last_update={},
        _stock_opt_ws_fresh={}, _opt_first_tick={}, _fut_token_symbol={"1002": "RELIANCE"}, _ws_fut={},
        _token_symbol={}, _last_price={}, _ws_threads_started=False,
    ).items():
        setattr(src, name, value)
    asyncio.run(src._ensure_option_index())
    return src


def _tick(exchange_type, token, oi):
    return {"token": token, "exchange_type": exchange_type, "last_traded_price": 1000, "open_interest": oi}


def test_a_token_used_on_both_exchanges_stays_two_contracts():
    src = _source()
    assert src._ws_option_tokens(100)[:2] == (["1001", "1003"], ["1001", "1002"])   # each exchange gets its own
    assert src._opt_expected_counts() == {("NIFTY 50", EXPIRY): 2, ("SENSEX", EXPIRY): 2}
    src._on_tick([_tick(EXCH_NSE_FO, "1001", 4_312_000), _tick(EXCH_BSE_FO, "1001", 20)])
    cache = src._live_opt_chain_cache
    assert cache[("NIFTY 50", EXPIRY, 25000.0)]["call_oi"] == 4_312_000
    assert cache[("SENSEX", EXPIRY, 71000.0)]["put_oi"] == 20


def test_a_stock_future_never_writes_into_a_sensex_strike():
    src = _source()
    src._on_tick([_tick(EXCH_NSE_FO, "1002", 5_000_000)])
    assert src._live_opt_chain_cache == {}
    assert src._ws_fut["RELIANCE"]["oi"] == 5_000_000
