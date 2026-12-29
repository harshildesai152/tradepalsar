"""SENSEX OI: Angel One's left-over OI of contracts that never traded, and the previous close (29 Dec 2026).

The numbers are the ones the live server logged that day."""
from __future__ import annotations

import json
import threading
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.timeframes import IST
from app.data.angel_one import AngelOneDataSource
from app.db import models, repository, session
from app.engine import sensex_oi
from app.engine.orchestrator import Orchestrator
from app.services import oi_dashboard as svc

EXP, TODAY, YESTERDAY = "31DEC2026", date(2026, 12, 29), date(2026, 12, 28)
TRADED = 1798525107                     # a last trade time; 0 = never


# --- the feed and REST ------------------------------------------------------------


def _source(index="SENSEX", exchange="BFO"):
    src = AngelOneDataSource.__new__(AngelOneDataSource)
    contracts = {"852376": (71000.0, "PE"), "1134801": (78200.0, "CE"), "821777": (82500.0, "CE")}
    tokens = {t: {"index": index, "expiry": EXP, "strike": k, "type": s, "exchange": exchange}
              for t, (k, s) in contracts.items()}
    for name, value in dict(
        _index_by_token={}, _idx_fut_token_map={}, _opt_token_map=tokens, _opt_cache_lock=threading.Lock(),
        _live_opt_chain_cache={}, _opt_ws_last_update={}, _stock_opt_ws_fresh={}, _last_price={}, _opt_first_tick={},
        _sensex_oi=sensex_oi.QuoteOI(), _oi_pool=None,
        _opt_chains={index: {"expiry": EXP, "exchange": exchange,
                             "rows": [{"token": t, "strike": k, "type": s} for t, (k, s) in contracts.items()]}},
    ).items():
        setattr(src, name, value)

    def quote(token, oi, volume=0, last_trade=0):
        src._on_tick([{"token": token, "exchange_type": 4 if exchange == "BFO" else 2, "last_traded_price": 5,
                       "open_interest": oi, "volume_trade_for_the_day": volume, "last_traded_timestamp": last_trade}])
        strike, side = contracts[token]
        return src._live_opt_chain_cache[(index, EXP, strike)]["call_oi" if side == "CE" else "put_oi"]

    return src, quote


def test_a_contract_that_never_traded_has_no_oi():
    src, quote = _source()
    assert quote("852376", 4_312_020) == 0                                  # 71,000 PE
    assert quote("821777", 1_381_000, 10_453_580, TRADED) == 1_381_000      # 82,500 CE trades: as sent
    assert src._sensex_oi.left_over() == (1, 4_312_020)


def test_first_trade_shows_the_real_oi_never_the_left_over():
    _, quote = _source()
    quote("1134801", 541_240)
    assert quote("1134801", 541_240, 20, TRADED) == 0      # traded, the old number is still there
    assert quote("1134801", 20, 20, TRADED) == 20
    assert quote("1134801", 60_000, 90_000, TRADED) == 60_000


def test_a_first_trade_seen_the_day_after_counts():
    _, quote = _source()
    quote("1134801", 541_240)
    assert quote("1134801", 3_000, 0, TRADED) == 3_000     # no volume today, so that trade was on an earlier day


@pytest.mark.parametrize("index,exchange", [("NIFTY 50", "NFO"), ("BANK NIFTY", "NFO"), ("BANKEX", "BFO")])
def test_other_indices_are_read_as_before(index, exchange):
    _, quote = _source(index, exchange)
    assert quote("852376", 4_312_020) == 4_312_020


async def test_rest_answers_follow_the_same_rule():
    row = {"opnInterest": 4_312_020, "tradeVolume": 0, "ltp": 0.05}
    answer = {"data": {"fetched": [
        {"symbolToken": "852376", "exchTradeTime": "01-Jan-1970 05:30:00", **row},
        {"symbolToken": "1134801", "exchTradeTime": "23-Dec-2026 11:44:21", **row, "opnInterest": 100},
    ]}}
    for index, exchange, want in (("SENSEX", "BFO", 0.0), ("NIFTY 50", "NFO", 4_312_020.0)):
        src = AngelOneDataSource()          # built for real: a name used twice in it only shows then
        src._opt_chains = _source(index, exchange)[0]._opt_chains

        async def ask(*_a, **_k):
            return answer

        async def contracts(index=index, exchange=exchange):
            name = AngelOneDataSource._OPT_UNDERLYING[index][0]
            return {(exchange, "OPTIDX", name): {EXP: [
                {"token": "852376", "symbol": "X71000PE", "strike": 7_100_000}, {"token": "1134801", "symbol": "X78200CE", "strike": 7_820_000}]}}

        src._execute_retry_once, src._index_contracts, src._ensure_option_index = ask, contracts, ask
        one = await src.fetch_option_chain(index, spot=82_000.0)
        many = await src.fetch_option_chain_multi(index, [EXP], spot=82_000.0)
        for strikes in (one["strikes"], many["strikes_by_expiry"][EXP]):
            assert [(r["strike"], r.get("put_oi"), r.get("call_oi")) for r in strikes] == [(71000.0, want, None), (78200.0, None, 100.0)]


# --- what was stored before, and the previous close ----------------------------------


@pytest.fixture
async def db(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'oi.db'}")
    async with engine.begin() as conn:
        for m in (models.IndexOIStrike5m, models.IndexOISummary5m, models.SystemSetting):
            await conn.run_sync(lambda c, t=m.__table__: t.create(c))
    monkeypatch.setattr(session, "_engine", engine)
    monkeypatch.setattr(session, "_sessionmaker", async_sessionmaker(engine, expire_on_commit=False))
    monkeypatch.setattr(repository, "_today_ist", lambda: TODAY)
    repository._PREV_CLOSE_CACHE.clear()
    svc.reset()
    yield engine
    svc.reset()
    repository._PREV_CLOSE_CACHE.clear()
    await engine.dispose()


def _chain(**sides):
    """strike+side -> (OI, volume today[, price])."""
    rows: dict[float, dict] = {}
    for name, (oi, volume, *ltp) in sides.items():
        side, k = ("call" if name[0] == "C" else "put"), float(name[1:])
        rows.setdefault(k, {"strike": k}).update(
            {f"{side}_oi": oi, f"{side}_volume": volume, f"{side}_ltp": ltp[0] if ltp else 1.0})
    return {"expiry": EXP, "spot": 82_500.0, "atm_strike": 82_500.0, "strikes": [rows[k] for k in sorted(rows)],
            **{f"total_{side}_oi": sum(r.get(f"{side}_oi", 0) for r in rows.values()) for side in ("call", "put")}}


async def _store(index, day=TODAY, **at):
    for hhmm, chain in at.items():
        t = IST.localize(datetime(day.year, day.month, day.day, int(hhmm[1:3]), int(hhmm[3:])))
        await repository.save_index_oi_5m(t, {index: chain})


async def _that_day(index):
    """71,000 PE never traded, 80,100 CE last traded on 23 Dec, 71,500 PE at 09:27. The last reading is the first
    one without the left-over; the feed had not quoted 80,100 CE yet when it was taken."""
    old = dict(P71000=(4_312_020, 0))
    await _store(index, YESTERDAY, t1540=_chain(**old, C80100=(100, 0), P71500=(20, 20), C82500=(40_000_000, 90_000_000), P82500=(35_000_000, 90_000_000)))
    await _store(
        index,
        t0915=_chain(**old, C80100=(100, 0), P71500=(20, 0), C82500=(810_000, 500), P82500=(705_000, 500)),
        t0930=_chain(**old, C80100=(100, 0), P71500=(0, 40), C82500=(900_000, 900), P82500=(720_000, 900)),
        t1142=_chain(**old, C80100=(100, 0), P71500=(0, 40), C82500=(1_380_000, 9_000), P82500=(730_000, 9_000)),
        t1148=_chain(P71000=(0, 0), C80100=(0, 0, 0.0), P71500=(0, 40), C82500=(1_381_000, 9_500), P82500=(732_080, 9_500)),
    )
    await repository.save_official_prev_close(index, EXP, TODAY, YESTERDAY, {
        71000.0: {"call_oi": 0, "put_oi": 0}, 71500.0: {"call_oi": 0, "put_oi": 1_440_020},
        80100.0: {"call_oi": 339_880, "put_oi": 0}, 82500.0: {"call_oi": 40_100_000, "put_oi": 34_900_000}})


def _oi(readings, strike, side):
    return [r[side][r["strikes"].index(strike)] for r in readings]


async def test_readings_stored_with_the_left_over_are_read_without_it(db):
    await _that_day("SENSEX")
    rows = await repository.load_index_oi_readings("SENSEX", TODAY, EXP)
    assert _oi(rows, 71000.0, "put_oi") == [0, 0, 0, 0]
    assert _oi(rows, 71500.0, "put_oi") == [20, 0, 0, 0]
    assert _oi(rows, 80100.0, "call_oi") == [100, 100, 100, 0]
    assert _oi(rows, 82500.0, "call_oi") == [810_000, 900_000, 1_380_000, 1_381_000]
    parts = [r async for part in repository.iter_index_oi_readings("SENSEX", EXP, TODAY) for r in part]
    assert [dict((k, (c, p)) for k, c, p in chain)[71000.0] for _b, _s, chain in parts] == [(0, 0)] * 4


async def test_previous_close_is_the_official_one_without_its_impossible_strikes(db):
    await _that_day("SENSEX")
    pc = await repository.load_index_prev_close_oi("SENSEX", EXP, TODAY)
    assert pc["source"] == "official" and pc["day"] == YESTERDAY
    assert {k: (v["call_oi"], v["put_oi"]) for k, v in pc["strikes"].items()} == {
        71000.0: (0, 0), 71500.0: (0, 20), 80100.0: (100, 0), 82500.0: (40_100_000, 34_900_000)}


def test_official_close_is_only_replaced_where_it_cannot_be():
    official = {71500.0: {"call_oi": 0, "put_oi": 1_440_020}, 79000.0: {"call_oi": 3_380, "put_oi": 0}}
    ours = {71500.0: {"call_oi": 0, "put_oi": 20}, 79000.0: {"call_oi": 3_200, "put_oi": 0}, 86200.0: {"call_oi": 0, "put_oi": 2_980}}
    got = sensex_oi.checked_close(official, ours, {71500.0: (0, 20), 79000.0: (940, 0), 86200.0: (0, 0)})
    assert (got[71500.0]["put_oi"], got[79000.0]["call_oi"], got[86200.0]["put_oi"]) == (20, 3_380, 2_980)
    assert official[71500.0]["put_oi"] == 1_440_020


async def test_first_day_of_an_expiry_starts_from_the_official_close(db):
    await _store("SENSEX", t0915=_chain(P71500=(20, 0), C80100=(100, 0), C82500=(810_000, 500)))
    await repository.save_official_prev_close("SENSEX", EXP, TODAY, YESTERDAY, {
        71500.0: {"call_oi": 0, "put_oi": 1_440_020}, 80100.0: {"call_oi": 339_880, "put_oi": 0}, 82500.0: {"call_oi": 801_000, "put_oi": 0}})
    pc = await repository.load_index_prev_close_oi("SENSEX", EXP, TODAY)
    assert pc["source"] == "official"
    assert (pc["strikes"][71500.0]["put_oi"], pc["strikes"][80100.0]["call_oi"], pc["strikes"][82500.0]["call_oi"]) == (20, 100, 801_000)


async def test_other_indices_read_exactly_what_is_stored(db):
    await _that_day("NIFTY 50")
    rows = await repository.load_index_oi_readings("NIFTY 50", TODAY, EXP)
    assert _oi(rows, 71000.0, "put_oi") == [4_312_020, 4_312_020, 4_312_020, 0]
    assert _oi(rows, 80100.0, "call_oi") == [100, 100, 100, 0]
    pc = await repository.load_index_prev_close_oi("NIFTY 50", EXP, TODAY)
    assert pc["source"] == "official"
    assert (pc["strikes"][71500.0]["put_oi"], pc["strikes"][80100.0]["call_oi"]) == (1_440_020, 339_880)


async def test_the_page_shows_the_real_totals(db, monkeypatch):
    await _that_day("SENSEX")

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return IST.localize(datetime(2026, 12, 29, 16, 0))

    monkeypatch.setattr(svc, "datetime", Clock)

    class Source:
        async def get_available_expiries(self, _index):
            return [EXP]

    app = SimpleNamespace(state=SimpleNamespace(data_source=Source(), tasks=[]))
    orch = SimpleNamespace(state=SimpleNamespace(oi_analytics={}), indices={})
    d = json.loads(await svc.load_dashboard_json(app, orch, "SENSEX", expiries=None, to_time=None, strike_count=None))
    assert d["end_time"] == "11:48"
    assert (d["totals"]["call_oi"], d["totals"]["put_oi"]) == (1_381_000, 732_080)
    assert round(d["totals"]["pcr"], 2) == 0.53


def test_a_strike_without_a_trade_today_has_no_change():
    orch = Orchestrator()
    stored = {71500.0: {"call_oi": 0.0, "put_oi": 1_440_020.0}, 82500.0: {"call_oi": 800_000.0, "put_oi": 0.0}}
    chain = [{"strike": 71500.0, "call_oi": 0, "put_oi": 20, "put_ltp": 1.15, "put_volume": 0},
             {"strike": 82500.0, "call_oi": 1_381_000, "put_oi": 0, "call_ltp": 265.0, "call_volume": 9_000}]
    for index, change in (("SENSEX", 0), ("NIFTY 50", 20 - 1_440_020)):
        orch.prev_close_oi[f"{index}:{EXP}"] = stored
        rows, basis = orch._with_prev_close_change(index, EXP, chain)
        assert basis == "prev_close" and [r["put_oi_change"] for r in rows] == [change, 0]
        assert rows[1]["call_oi_change"] == 581_000
    # once it trades, the change is measured from that close
    chain[0].update(put_oi=60, put_volume=40)
    assert orch._with_prev_close_change("SENSEX", EXP, chain)[0][0]["put_oi_change"] == 40
    assert stored[71500.0]["put_oi"] == 1_440_020.0       # the loaded close itself is left alone
