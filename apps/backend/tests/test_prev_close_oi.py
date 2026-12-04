"""OI change is measured against the previous day's close, never our own last poll."""
from datetime import datetime, timedelta

from app.core.timeframes import IST
from app.data.angel_one import AngelOneDataSource
from app.engine.orchestrator import Orchestrator


def _chain(call, put):
    return {"expiry": "08DEC2026", "spot": 25590.0,
            "strikes": [{"strike": 25600.0, "call_oi": call, "put_oi": put}]}


def test_change_is_vs_prev_close_and_stable_across_polls():
    orch = Orchestrator()
    orch.prev_close_oi["NIFTY 50:08DEC2026"] = {25600.0: {"call_oi": 447135.0, "put_oi": 100.0}}
    orch.update_oi_analytics("NIFTY 50", _chain(6635200.0, 50.0))
    orch.update_oi_analytics("NIFTY 50", _chain(6635200.0, 50.0))  # second poll: same answer
    a = orch.state.oi_analytics["NIFTY 50"]
    assert a["change_basis"] == "prev_close"
    assert a["total_call_oi_change"] == 6635200.0 - 447135.0
    assert a["put_unwinding"] == -50.0 and a["put_unwinding_pct"] < 0
    assert a["call_buildup"] + a["call_unwinding"] == a["total_call_oi_change"]


def test_no_baseline_reports_unavailable_not_fake_change():
    orch = Orchestrator()
    orch.update_oi_analytics("NIFTY 50", _chain(100.0, 200.0))
    orch.update_oi_analytics("NIFTY 50", _chain(150.0, 200.0))
    a = orch.state.oi_analytics["NIFTY 50"]
    assert a["change_basis"] == "unavailable"
    assert a["total_call_oi_change"] == 0.0


def test_live_chain_picks_nearest_expiry_by_date_and_drops_stale():
    src = AngelOneDataSource.__new__(AngelOneDataSource)
    import threading
    src._opt_cache_lock = threading.Lock()
    src._last_price = {}
    now = datetime.now(IST)
    fresh = {"strike": 100.0, "call_oi": 1.0, "as_of": now}
    src._live_opt_chain_cache = {
        ("NIFTY 50", "05JAN2099", 100.0): dict(fresh),
        ("NIFTY 50", "08DEC2098", 100.0): dict(fresh),
        ("NIFTY 50", "01JAN2020", 100.0): dict(fresh),  # expired: dropped
    }
    assert src.get_live_option_chain("NIFTY 50")["expiry"] == "08DEC2098"
    for v in src._live_opt_chain_cache.values():
        v["as_of"] = now - timedelta(minutes=10)
    assert src.get_live_option_chain("NIFTY 50") is None  # frozen socket -> REST


def test_prev_day_oi_fails_whole_baseline_on_api_error():
    import asyncio
    import pytest

    src = AngelOneDataSource.__new__(AngelOneDataSource)
    scrip = {"exch_seg": "NFO", "instrumenttype": "OPTIDX", "name": "NIFTY",
             "expiry": "08DEC2026", "symbol": "NIFTY08DEC2625600CE",
             "token": "1", "strike": "2560000.0"}

    async def scrips():
        return [scrip]

    class Pool:
        def __init__(self, resp):
            self.resp = resp

        async def execute(self, op, fn, retry_on_rate_limit=True):
            return self.resp

    src._get_scrip_master = scrips
    src.prev_oi_date = {}
    src._general_pool = Pool({"status": False, "message": "rate"})
    with pytest.raises(RuntimeError):  # never a silent prev OI = 0
        asyncio.run(src.prev_day_oi("NIFTY 50", "08DEC2026"))

    src._general_pool = Pool({"status": True, "data": [
        {"time": "2026-11-30T00:00:00+05:30", "oi": 10},
        {"time": "2026-12-01T00:00:00+05:30", "oi": 20},
    ]})
    out = asyncio.run(src.prev_day_oi("NIFTY 50", "08DEC2026"))
    assert out[25600.0]["call_oi"] == 20.0  # last row before today
    assert src.prev_oi_date["NIFTY 50:08DEC2026"].isoformat() == "2026-12-01"


def _ws_pct_bits(pct):
    """The int64 SmartWebSocketV2 hands us for the exchange's double OI change %."""
    import struct
    return struct.unpack("<q", struct.pack("<d", pct))[0]


def test_ws_oi_change_pct_is_decoded_from_double_bits():
    from app.data.angel_one import _oi_change_pct, _prev_oi_from_pct

    assert _oi_change_pct(_ws_pct_bits(14.0)) == 14.0
    assert _oi_change_pct(_ws_pct_bits(-4.8)) == -4.8
    assert _oi_change_pct(_ws_pct_bits(-100.0)) is None  # prev undefined
    assert _oi_change_pct(None) is None
    assert _oi_change_pct(_ws_pct_bits(0.0)) == 0.0
    assert _oi_change_pct(1400) is None  # plain int, not double bits
    assert round(_prev_oi_from_pct(114.0, 14.0), 6) == 100.0


def test_stored_close_wins_and_ws_change_pct_is_ignored():
    # Angel does not support OI change in its feeds: the WS-implied prev OI made
    # prev ~= current. Only the stored previous close may set the change.
    orch = Orchestrator()
    orch.prev_close_oi["NIFTY 50:08DEC2026"] = {25600.0: {"call_oi": 1000.0, "put_oi": 1000.0}}
    chain = _chain(1140.0, 952.0)
    chain["strikes"][0].update(call_prev_oi=1139.0, put_prev_oi=951.0)  # bogus WS-implied prev
    orch.update_oi_analytics("NIFTY 50", chain)
    a = orch.state.oi_analytics["NIFTY 50"]
    assert a["change_basis"] == "prev_close"
    assert a["total_call_oi_change"] == 140.0 and a["prev_total_call_oi"] == 1000.0
    assert a["put_unwinding"] == -48.0 and a["put_unwinding_pct"] == -4.8


def test_ws_prev_without_stored_close_is_unavailable():
    orch = Orchestrator()
    chain = _chain(150.0, 80.0)
    chain["strikes"][0].update(call_prev_oi=100.0, put_prev_oi=90.0)
    orch.update_oi_analytics("NIFTY 50", chain)
    a = orch.state.oi_analytics["NIFTY 50"]
    assert a["change_basis"] == "unavailable" and a["total_call_oi_change"] == 0.0


def test_missing_exchange_prev_falls_back_to_stored_close():
    orch = Orchestrator()
    orch.prev_close_oi["NIFTY 50:08DEC2026"] = {25600.0: {"call_oi": 100.0, "put_oi": 100.0}}
    orch.prev_close_date["NIFTY 50:08DEC2026"] = datetime(2026, 12, 2).date()
    chain = _chain(150.0, 80.0)
    chain["strikes"][0].update(call_prev_oi=None, put_prev_oi=90.0)
    orch.update_oi_analytics("NIFTY 50", chain)
    a = orch.state.oi_analytics["NIFTY 50"]
    assert a["change_basis"] == "prev_close"
    assert a["total_call_oi_change"] == 50.0 and a["total_put_oi_change"] == -20.0
    assert a["prev_close_date"] == "2026-12-02"


def test_partial_exchange_prev_without_baseline_is_unavailable():
    orch = Orchestrator()
    chain = _chain(150.0, 80.0)
    chain["strikes"][0].update(call_prev_oi=100.0, put_prev_oi=None)
    orch.update_oi_analytics("NIFTY 50", chain)
    a = orch.state.oi_analytics["NIFTY 50"]
    assert a["change_basis"] == "unavailable" and a["total_call_oi_change"] == 0.0


def test_unknown_baseline_reports_prev_total_zero_not_current():
    orch = Orchestrator()
    orch.update_oi_analytics("NIFTY 50", _chain(150.0, 80.0))
    a = orch.state.oi_analytics["NIFTY 50"]
    assert a["change_basis"] == "unavailable"
    assert a["total_call_oi"] == 150.0
    assert a["prev_total_call_oi"] == 0.0 and a["prev_total_put_oi"] == 0.0


def test_index_futures_uses_own_contract_not_spot():
    import asyncio
    from datetime import date

    src = AngelOneDataSource.__new__(AngelOneDataSource)
    fut = lambda exp, tok: {"exch_seg": "NFO", "instrumenttype": "FUTIDX", "name": "BANKNIFTY",
                            "expiry": exp, "symbol": f"BANKNIFTY{exp}FUT", "token": tok}

    async def scrips():  # Dec option expiry -> the Dec contract, not Nov or Jan
        return [fut("25NOV2099", "1"), fut("29DEC2099", "2"), fut("26JAN2100", "3")]

    async def market_data(*, mode, exchange_tokens):
        assert exchange_tokens == {"NFO": ["2"], "NSE": ["99926009"]}
        return {"data": {"fetched": [
            {"symbolToken": "2", "ltp": 59210.0, "close": 59000.0},
            {"symbolToken": "99926009", "ltp": 59050.0, "close": 58900.0},
        ]}}

    class Pool:
        async def execute(self, op, fn, retry_on_rate_limit=True):
            return {"status": True, "data": [["2026-12-03T09:15:00+05:30", 1, 1, 1, 59100.0, 5]]}

    src._get_scrip_master = scrips
    src._market_data = market_data
    src._general_pool = Pool()
    out = asyncio.run(src.fetch_index_futures("BANK NIFTY", "30DEC2099", date(2026, 12, 3)))
    assert out["expiry"] == "29DEC2099"  # option expiry's month, not the next one
    assert out["ltp"] == 59210.0 and out["prev_close"] == 59000.0  # futures' own quote
    assert out["spot_ltp"] == 59050.0 and out["spot_prev_close"] == 58900.0
    assert out["series"] == [{"t": "09:15", "ltp": 59100.0}]


def test_prev_day_oi_ab1012_is_no_rows_and_retry_resumes():
    import asyncio
    import pytest

    src = AngelOneDataSource.__new__(AngelOneDataSource)
    mk = lambda tok, k, t: {"exch_seg": "NFO", "instrumenttype": "OPTIDX", "name": "NIFTY",
                           "expiry": "08DEC2026", "symbol": f"NIFTY08DEC26{k}{t}",
                           "token": tok, "strike": f"{k * 100}.0"}

    async def scrips():
        return [mk("1", 25600, "CE"), mk("2", 25600, "PE"), mk("3", 31000, "CE")]

    calls = []

    class Pool:
        def __init__(self, fail_on):
            self.fail_on = fail_on

        async def execute(self, op, fn, retry_on_rate_limit=True):
            class C:
                def getOIData(_, p):
                    calls.append(p["symboltoken"])
                    if p["symboltoken"] == self.fail_on:
                        return {"status": False, "message": "rate"}
                    if p["symboltoken"] == "3":  # far OTM, no history
                        return {"status": False, "errorcode": "AB1012", "message": "Invalid Bad Request"}
                    return {"status": True, "data": [{"time": "2026-12-02T00:00:00+05:30", "oi": 7}]}
            return fn(C())

    src._get_scrip_master = scrips
    src.prev_oi_date = {}
    src._general_pool = Pool(fail_on="2")
    with pytest.raises(RuntimeError):  # a real failure still fails the baseline
        asyncio.run(src.prev_day_oi("NIFTY 50", "08DEC2026"))
    src._general_pool = Pool(fail_on=None)
    calls.clear()
    out = asyncio.run(src.prev_day_oi("NIFTY 50", "08DEC2026"))
    assert calls == ["2", "3"]  # contract 1 came from the first attempt
    assert out[25600.0] == {"call_oi": 7.0, "put_oi": 7.0}
    assert out[31000.0]["call_oi"] == 0.0  # AB1012: no rows, not a failure


def test_ws_subscribes_whole_chains_within_token_limit():
    src = AngelOneDataSource.__new__(AngelOneDataSource)
    src._opt_token_map = {}
    for idx, ex, n in (("NIFTY 50", "NFO", 3), ("BANK NIFTY", "NFO", 5), ("FIN NIFTY", "NFO", 2), ("SENSEX", "BFO", 1)):
        for k in range(n):
            src._opt_token_map[f"{idx}{k}"] = {"index": idx, "exchange": ex}
    nfo, bfo, on_ws = src._ws_option_tokens(7)
    assert on_ws == ["NIFTY 50", "FIN NIFTY", "SENSEX"]  # BANK NIFTY (5) does not fit whole
    assert len(nfo) + len(bfo) <= 7 and bfo == ["SENSEX0"]
