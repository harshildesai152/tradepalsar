"""One stock -> sector list for the whole site, and the F&O list that follows the exchange."""
import asyncio
from collections import Counter
from datetime import datetime, timedelta
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.routes import watchlist
from app.core.sector_map import SECTOR_ORDER, UNASSIGNED, load_sector_map, sector_names, stock_sectors
from app.core.timeframes import IST
from app.data.angel_one import AngelOneDataSource
from app.db import models, repository
from app.engine import sector_oi_calc
from app.engine.sector_scope import compute_sector_strength
from app.models.domain import Instrument, MarketDirection
from app.services import market_calendar, sectorial_oi_service


def _day(n):
    return (datetime.now(IST).date() + timedelta(days=n)).strftime("%d%b%Y").upper()


def _fut(name, days=20):
    return {"exch_seg": "NFO", "instrumenttype": "FUTSTK", "name": name, "expiry": _day(days), "token": f"F{name}"}


def _eq(name):
    return {"exch_seg": "NSE", "symbol": f"{name}-EQ", "name": name, "token": f"E{name}"}


def test_every_page_uses_the_same_list():
    assert sectorial_oi_service.STOCK_SECTOR_MAP == stock_sectors()
    assert sectorial_oi_service.SECTORS == sector_oi_calc.SECTORS == sector_names() == list(SECTOR_ORDER)


def test_18_sectors_and_none_too_large():
    sizes = Counter(stock_sectors().values())
    assert len(SECTOR_ORDER) == 18
    assert min(sizes.values()) >= 3 and max(sizes.values()) <= 25


def test_a_stock_without_a_sector_never_becomes_a_19th_one():
    stocks = [Instrument(symbol=n, name=n, sector=s, token=n) for n, s in (("HAL", "DEFENCE"), ("BRANDNEW", UNASSIGNED))]
    rows = compute_sector_strength(stocks, {"HAL": 1.0, "BRANDNEW": 9.0}, MarketDirection.BULLISH)
    assert [r.sector for r in rows] == ["DEFENCE"]


def test_groups_that_move_on_their_own_have_their_own_sector():
    of = stock_sectors()
    for sector, names in {
        "DEFENCE": "HAL BEL BDL MAZDOCK COCHINSHIP DATAPATTNS SOLARINDS",
        "BANKING": "SBIN PNB HDFCBANK CUB",
        "CAP MARKET": "BSE MCX GROWW",
        "TELECOM": "BHARTIARTL IDEA INDUSTOWER",
    }.items():
        assert {of[n] for n in names.split()} == {sector}


def test_news_has_a_label_for_every_sector():
    assert all(s in market_calendar._SECTOR_LABEL for s in SECTOR_ORDER)


def test_the_contract_file_decides_who_is_in_fno():
    known = load_sector_map()
    scrips = [_fut(s) for s in known if s not in ("INOXWIND", "CUPID")]
    scrips += [_fut("INOXWIND", -1), _fut("BRANDNEW"), _fut("011NSETEST")]
    out = AngelOneDataSource._todays_fno(known, scrips)
    assert "INOXWIND" not in out          # its last contract expired yesterday
    assert "CUPID" not in out             # listed with a sector, but no contract yet
    assert out["BRANDNEW"]["sector"] == UNASSIGNED
    assert "360ONE" in out and "011NSETEST" not in out


def test_a_cut_off_contract_file_does_not_empty_the_site():
    known = load_sector_map()
    assert AngelOneDataSource._todays_fno(known, [_fut("TCS")]) is known


def test_a_stock_joins_and_leaves_on_reload(monkeypatch):
    names = [s for s in load_sector_map() if s != "CUPID"]
    files = [[_fut(s) for s in names], [_fut(s) for s in names if s != "INOXWIND"] + [_fut("CUPID")]]
    cash = [_eq(s) for s in load_sector_map()]
    source = AngelOneDataSource()
    seen = []

    async def master():
        seen.append(source._scrip_cache)
        return files.pop(0) + cash

    monkeypatch.setattr(source, "_get_scrip_master", master)
    before = {i.symbol: i for i in asyncio.run(source.load_instruments())}
    source._scrip_cache = ("today", [])
    after = {i.symbol: i for i in asyncio.run(source.load_instruments(fresh=True))}
    assert set(before) - set(after) == {"INOXWIND"} and set(after) - set(before) == {"CUPID"}
    assert after["CUPID"].sector == "FMCG" and after["CUPID"].fut_token == "FCUPID"
    assert seen[1] is None                # `fresh` does not reuse the morning's copy


def test_a_stock_that_left_fno_keeps_its_row_but_not_the_flag(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'i.db'}")
    monkeypatch.setattr(repository, "get_engine", lambda: engine)
    monkeypatch.setattr(repository, "get_sessionmaker", lambda: async_sessionmaker(engine, expire_on_commit=False))
    everyone = [Instrument(symbol=f"S{k}", token=str(k), sector="IT") for k in range(120)]

    async def run():
        async with engine.begin() as c:
            await c.run_sync(models.Instrument.__table__.create)
        await repository.save_instruments(everyone)
        await repository.save_instruments(everyone[1:])
        left = {i.symbol for i in await repository.load_instruments()}
        await repository.save_instruments(everyone[:3])   # a replay sample flags nobody
        async with repository.get_sessionmaker()() as s:
            flags = dict((await s.execute(select(models.Instrument.symbol, models.Instrument.is_fo))).all())
        await engine.dispose()
        return left, flags

    left, flags = asyncio.run(run())
    assert "S0" not in left and len(left) == 119
    assert len(flags) == 120 and flags["S0"] is True and flags["S50"] is True


def test_the_morning_job_brings_the_new_list_to_every_page(monkeypatch):
    from types import SimpleNamespace

    from app.db import persistence
    from app.engine.orchestrator import Orchestrator
    from app.scheduler.schedule import build_scheduler

    def stock(s):
        return Instrument(symbol=s, token=s, sector="IT")

    saved, restarts, asked = [], [], []

    async def load(fresh=False):
        asked.append(fresh)
        return [stock("TCS"), stock("CUPID")]

    async def persist(orch):
        saved.append(len(orch.instruments))

    monkeypatch.setattr(persistence, "persist_instruments", persist)
    source = SimpleNamespace(_todays_fno=None, load_instruments=load, _ws_threads_started=True,
                             restart_ws=lambda: restarts.append(1))
    orch = Orchestrator()
    orch.set_instruments([stock("TCS"), stock("INOXWIND")])
    job = build_scheduler(orch, source=source).get_job("fno_list_refresh")
    asyncio.run(job.func())
    assert [i.symbol for i in orch.instruments] == ["TCS", "CUPID"]
    assert (asked, saved, restarts) == ([True], [2], [1])
    asyncio.run(job.func())                 # same list again: nothing to save or reconnect
    assert (saved, restarts) == ([2], [1])


def test_a_watchlist_row_saved_with_an_old_sector_name_shows_todays():
    row = SimpleNamespace(symbol="SBIN", sector="BANK", sort_order=0, added_at=None)
    assert watchlist._fmt_entry(row)["sector"] == "BANKING"
    left = SimpleNamespace(symbol="EXIDEIND", sector="AUTO", sort_order=0, added_at=None)
    assert watchlist._fmt_entry(left)["sector"] == "AUTO"      # out of F&O: its saved sector stays


def test_nifty_50_is_the_list_of_30_september_2026():
    tagged = {s for s, row in load_sector_map().items() if row["is_nifty"]}
    assert len(tagged) == 50
    assert {"BSE", "INDIGO", "MAXHEALTH", "TMPV"} <= tagged
    assert not tagged & {"WIPRO", "BPCL", "BRITANNIA", "DIVISLAB", "HEROMOTOCO", "INDUSINDBK"}
