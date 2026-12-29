"""Journal live P&L: a price is shown only for a contract that is known for certain."""
import json
from datetime import date, datetime, timedelta

import pytest

from app.api.routes import journal
from app.core.timeframes import IST
from app.data.angel_one import AngelOneDataSource, _ScripReader
from app.main import app
from app.services import journal_live as jl
from tests.test_journal import body, call, leg  # noqa: F401 -- `call` is the API fixture

TODAY = date(2026, 12, 24)
D29, D31, JAN5, JAN28 = date(2026, 12, 29), date(2026, 12, 31), date(2027, 1, 5), date(2027, 1, 28)


def _row(token, symbol, name, exch="NFO", kind="", expiry="", strike=0, lot=1):
    return {"token": token, "symbol": symbol, "name": name, "exch_seg": exch, "instrumenttype": kind,
            "expiry": expiry, "strike": f"{strike * 100:.6f}", "lotsize": str(lot)}


def _opt(token, name, day, strike, kind="OPTIDX", exch="NFO", lot=65):
    e = day.strftime("%d%b%Y").upper()
    return [_row(f"{token}{t[0]}", f"{name}{day:%d%b%y}{strike}{t}".upper(), name, exch, kind, e, strike, lot) for t in ("CE", "PE")]


@pytest.fixture
def source(monkeypatch):
    rows = [
        _row("2885", "RELIANCE-EQ", "RELIANCE", "NSE"), _row("99", "BAJAJ-AUTO-EQ", "BAJAJ-AUTO", "NSE"),
        _row("77", "IDEA-EQ", "IDEA", "NSE"), _row("500", "SOMEBSE", "SOMEBSE", "BSE"),
        _row("26000", "Nifty 50", "NIFTY", "NSE", "AMXIDX"),
        *_opt("n1", "NIFTY", D29, 26000), *_opt("n2", "NIFTY", JAN5, 26000), *_opt("n3", "NIFTY", JAN28, 26000),
        *_opt("s1", "SENSEX", D31, 85000, exch="BFO", lot=20),
        *_opt("h1", "HAL", D29, 4500, "OPTSTK", lot=150),
        *_opt("r1", "RELIANCE", D29, 2600, "OPTSTK"), *_opt("r2", "RELIANCE", JAN28, 2600, "OPTSTK"),
        _row("f1", "NIFTY29DEC26FUT", "NIFTY", kind="FUTIDX", expiry="29DEC2026"),
        _row("f2", "NIFTY28JAN27FUT", "NIFTY", kind="FUTIDX", expiry="28JAN2027"),
    ]
    s = AngelOneDataSource()
    reader = _ScripReader()
    reader.feed(json.dumps(rows).encode())
    s._scrip_cache = (TODAY, reader.finish())
    s._token_symbol = {"2885": "RELIANCE"}
    s.asked = []

    async def market_data(*, mode, exchange_tokens):
        s.asked.append(exchange_tokens)
        return {"status": True, "data": {"fetched": [
            {"exchange": ex, "symbolToken": t, "ltp": s.prices.get(t, 0), "exchTradeTime": s.trade_time}
            for ex, ts in exchange_tokens.items() for t in ts if t in s.prices]}}
    s._market_data = market_data
    s.prices, s.trade_time = {}, f"{TODAY:%d-%b-%Y} 13:05:10"
    jl._answers.clear()
    jl._known.clear()
    monkeypatch.setattr(jl, "_today", lambda: TODAY)
    monkeypatch.setattr(jl, "_paused_until", 0.0)
    return s


async def _one(source, market, symbol, chosen=None, since=TODAY):
    return (await jl.match(source, [(market, symbol, chosen, since)]))[0]


@pytest.mark.parametrize("market,symbol,token,expiry", [
    ("STOCK", "RELIANCE", "2885", None), ("STOCK", "bajaj auto", "99", None), ("STOCK", "IDEA-EQ", "77", None),
    ("STOCK", "SOMEBSE", "500", None),
    ("OPTION", "HAL 29 DEC 4500 CE", "h1C", D29), ("OPTION", "HAL DEC 4500PE", "h1P", D29),
    ("OPTION", "NIFTY 5 JAN 26000 PE", "n2P", JAN5), ("OPTION", "NIFTY 26000 CE 29DEC", "n1C", D29),
    ("OPTION", "NIFTY 50 29 Dec 2026 26000 CALL", "n1C", D29),
    ("OPTION", "NIFTY JAN 26000 CE", "n3C", JAN28),        # monthly = last expiry of the month
    ("OPTION", "NIFTY26DEC26000CE", "n1C", D29),           # Zerodha monthly
    ("OPTION", "NIFTY2710526000CE", "n2C", JAN5),          # Zerodha weekly
    ("OPTION", "NIFTY29DEC2626000CE", "n1C", D29),         # Angel One
    ("OPTION", "RELIANCE26DEC2600CE", "r1C", D29),
    ("OPTION", "SENSEX 31 DEC 85000 CE", "s1C", D31),
    ("FUTURES", "NIFTY DEC FUT", "f1", D29), ("FUTURES", "NIFTY27JANFUT", "f2", JAN28), ("FUTURES", "NIFTY29DEC26FUT", "f1", D29),
])
async def test_symbols_that_name_one_contract(source, market, symbol, token, expiry):
    m = await _one(source, market, symbol)
    assert (m.status, m.contract and m.contract.token, m.contract and m.contract.expiry) == ("ok", token, expiry)


async def test_expiry_is_asked_for_not_guessed(source):
    m = await _one(source, "OPTION", "NIFTY 26000 CE")
    assert (m.status, m.contract, m.expiries) == ("needs_expiry", None, (D29, JAN5, JAN28))
    assert (await _one(source, "OPTION", "NIFTY 26000 CE", "2027-01-05")).contract.token == "n2C"
    assert (await _one(source, "OPTION", "NIFTY 26000 CE", "2026-12")).contract.token == "n1C"
    assert (await _one(source, "FUTURES", "NIFTY FUT")).status == "needs_expiry"
    # one contract listed today is still not proof: the trade may be in one that has expired
    only = await _one(source, "OPTION", "HAL4500CE")
    assert (only.status, only.contract, only.expiries) == ("needs_expiry", None, (D29,))
    assert (await _one(source, "OPTION", "NIFTY 30 DEC 26000 CE")).status == "needs_expiry"  # no such expiry


async def test_contracts_that_cannot_be_priced(source):
    assert (await _one(source, "OPTION", "NIFTY 26000 CE", "2026-12-22")).status == "expired"
    assert (await _one(source, "OPTION", "NIFTY 15 DEC 26000 CE", since=date(2026, 12, 10))).status == "expired"
    # "5 JAN" of a trade entered last January is not this January's contract
    assert (await _one(source, "OPTION", "NIFTY 5 JAN 26000 CE", since=date(2026, 1, 2))).status == "expired"
    for symbol in ("NIFTY 26050 CE", "NOSUCH 100 CE", "NIFTY", "26000 CE"):
        assert (await _one(source, "OPTION", symbol)).status == "unknown", symbol
    assert (await _one(source, "STOCK", "NIFTY")).status == "unknown"  # an index is not a stock
    assert (await _one(source, "COMMODITY", "CRUDEOIL FUT")).status == "unsupported"
    source._scrip_cache = None
    jl._known.clear()
    assert (await _one(source, "STOCK", "RELIANCE")).status == "unavailable"
    assert (await _one(object(), "STOCK", "RELIANCE")).status == "unavailable"


async def test_feed_first_then_one_shared_request(source):
    now = datetime.now(IST)
    source._ws_quote["RELIANCE"] = {"ltp": 1510.5, "as_of": now}
    source._opt_token_map[("NFO", "n1C")] = {"index": "NIFTY 50", "expiry": "29DEC2026", "strike": 26000.0, "type": "CE", "exchange": "NFO"}
    source._live_opt_chain_cache[("NIFTY 50", "29DEC2026", 26000.0)] = {"call_ltp": 120.0, "put_ltp": 90.0, "as_of": now}
    source.prices = {"h1C": 55.5, "2885": 1.0}
    refs = [("NSE", "2885"), ("NFO", "n1C"), ("NFO", "h1C"), ("NFO", "h1P")]
    q = await jl.quotes(source, refs)
    assert {r[1]: v["ltp"] for r, v in q.items()} == {"2885": 1510.5, "n1C": 120.0, "h1C": 55.5}
    await jl.quotes(source, refs)
    assert source.asked == [{"NFO": ["h1C", "h1P"]}]           # asked once, only for what the feed lacks

    # a quiet feed is not trusted, and a broker failure keeps the last price
    source._ws_quote["RELIANCE"]["as_of"] = now - timedelta(minutes=5)
    assert (await jl.quotes(source, [("NSE", "2885")]))[("NSE", "2885")]["ltp"] == 1.0

    async def down(**_):
        raise RuntimeError("rate limited")
    source._market_data = down
    jl._answers[("NFO", "h1C")] = (jl._answers[("NFO", "h1C")][0] - 400, jl._answers[("NFO", "h1C")][1])
    assert (await jl.quotes(source, [("NFO", "h1C")]))[("NFO", "h1C")]["ltp"] == 55.5


@pytest.mark.parametrize("side,price,pnl,pct,zone", [
    ("BUY", 120, 1500, 20, None), ("BUY", 90, -750, -10, "stop"), ("BUY", 150, 3750, 50, "target"),
    ("SELL", 80, 1500, 20, None),
])
def test_running_pnl(side, price, pnl, pct, zone):
    p = jl.Position(1, "OPTION", "X", side, 75, 100, TODAY, stop=90 if side == "BUY" else 110, target=150 if side == "BUY" else 50)
    assert jl.running(p, price) == {"pnl": pnl, "pct": pct, "zone": zone}


async def test_live_endpoint(call, source, monkeypatch):  # noqa: F811
    monkeypatch.setattr(app.state, "data_source", source, raising=False)
    monkeypatch.setattr(jl, "is_market_open", lambda: True)
    journal._open_cache.clear()
    source.prices = {"2885": 1500.0, "h1C": 60.0}
    when = "2026-12-23T10:00"
    add = lambda *a, **k: call("POST", "/trades", 201, json=body(*a, **k))  # noqa: E731
    held = (await add("RELIANCE", [leg("BUY", when, 10, 1400), leg("SELL", when, 4, 1450)], market="STOCK"))["trade"]
    short = (await add("HAL 29 DEC 4500 CE", [leg("SELL", when, 150, 70)], "SHORT"))["trade"]
    await add("IDEA", [leg("BUY", when, 5, 10), leg("SELL", when, 5, 11)], market="STOCK")
    asks = (await add("NIFTY 26000 CE", [leg("BUY", when, 65, 100)]))["trade"]

    d = await call("GET", "/live")
    got = d["trades"]
    assert set(got) == {str(held["id"]), str(short["id"]), str(asks["id"])}  # closed trades are left out
    r = got[str(held["id"])]
    assert (r["qty"], r["price"], r["pnl"], r["pct"]) == (6, 1500.0, 600.0, 7.14)
    assert r["at"] == "2026-12-24T13:05:10+05:30"
    assert got[str(short["id"])]["pnl"] == 1500.0
    assert (d["total"], d["priced"], d["open"], d["marketOpen"], d["nextPoll"]) == (2100.0, 2, 3, True, jl.POLL_OPEN)
    a = got[str(asks["id"])]
    assert (a["status"], a["price"], a["pnl"]) == ("needs_expiry", None, None) and len(a["expiries"]) == 3

    # choosing the expiry and closing a trade show at once, without waiting for the cache
    source.prices["n2C"] = 130.0
    await call("PUT", f"/store/trade:{asks['id']}", json={"value": {"expiry": "2027-01-05"}})
    await call("PUT", f"/trades/{short['id']}", json=body("HAL 29 DEC 4500 CE", [leg("SELL", when, 150, 70), leg("BUY", when, 150, 60)], "SHORT"))
    d = await call("GET", "/live")
    assert d["trades"][str(asks["id"])]["pnl"] == 1950.0 and str(short["id"]) not in d["trades"]

    # a holiday: the clock says open, the last trades are from an earlier day
    source.trade_time = "22-Dec-2026 15:29:59"
    jl._answers.clear()
    d = await call("GET", "/live")
    assert (d["marketOpen"], d["nextPoll"]) == (False, jl.POLL_CLOSED)

    c = await call("GET", "/contract", params={"market": "OPTION", "symbol": "NIFTY 26000 CE"})
    assert (c["status"], c["expiries"], c["expiry"]) == ("needs_expiry", ["2026-12-29", "2027-01-05", "2027-01-28"], None)
    c = await call("GET", "/contract", params={"market": "OPTION", "symbol": "NIFTY27JAN26000CE"})
    assert (c["status"], c["expiry"], c["fixed"], c["lot"]) == ("ok", "2027-01-28", True, 65)
