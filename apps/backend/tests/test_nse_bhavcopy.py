"""Official previous-close OI from NSE's F&O bhavcopy (the base Sensibull uses)."""
import io
import zipfile
from datetime import date, datetime

from app.engine.stock_oi_calc import IST
from app.services.nse_bhavcopy import (
    baselines_for, filter_against_captured, latest_closed_session, parse_stock_options, unzip_csv,
)

UDIFF = (
    "TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,"
    "StrkPric,OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,"
    "SttlmPric,OpnIntrst,ChngInOpnIntrst,TtlTradgVol\n"
    "2026-12-08,2026-12-08,FO,NSE,STO,1,,TCS,,2026-12-29,2026-12-29,2700.00,CE,x,0,0,0,35.5,0,0,2690,35.5,875000,1000,0\n"
    "2026-12-08,2026-12-08,FO,NSE,STO,2,,TCS,,2026-12-29,2026-12-29,2700.00,PE,x,0,0,0,40,0,0,2690,40,850000,1000,0\n"
    "2026-12-08,2026-12-08,FO,NSE,STO,3,,TCS,,2026-12-29,2026-12-29,2712.50,CE,x,0,0,0,30,0,0,2690,30,100,0,0\n"
    "2026-12-08,2026-12-08,FO,NSE,STO,4,,TCS,,2027-01-25,2027-01-25,2700.00,CE,x,0,0,0,60,0,0,2690,60,5000,0,0\n"
    "2026-12-08,2026-12-08,FO,NSE,STF,5,,TCS,,2026-12-29,2026-12-29,,,x,0,0,0,2700,0,0,2690,2700,999999,0,0\n"
    "2026-12-08,2026-12-08,FO,NSE,IDO,6,,NIFTY,,2026-12-29,2026-12-29,26000,CE,x,0,0,0,1,0,0,1,1,777,0,0\n"
)
LEGACY = (
    "INSTRUMENT,SYMBOL,EXPIRY_DT,STRIKE_PR,OPTION_TYP,OPEN,HIGH,LOW,CLOSE,SETTLE_PR,CONTRACTS,VAL_INLAKH,OPEN_INT,CHG_IN_OI,TIMESTAMP\n"
    "OPTSTK,TCS,29-Dec-2026,2700,CE,0,0,0,35.5,35.5,0,0,875000,0,08-DEC-2026\n"
    "OPTSTK,TCS,29-Dec-2026,2700,PE,0,0,0,40,40,0,0,850000,0,08-DEC-2026\n"
)
D = date(2026, 12, 8)


def test_udiff_stock_options_only_per_expiry_and_strike():
    p = parse_stock_options(UDIFF)
    assert set(p) == {"TCS"}                                   # index options / futures ignored
    near = p["TCS"][date(2026, 12, 29)]
    assert near["2700"] == [875000, 850000, 35.5, 40]
    assert near["2712.5"][0] == 100                            # same strike keys as the collector
    assert p["TCS"][date(2027, 1, 25)]["2700"][0] == 5000


def test_legacy_headers_give_the_same_result():
    assert parse_stock_options(LEGACY)["TCS"][date(2026, 12, 29)]["2700"] == [875000, 850000, 35.5, 40]


def test_baseline_uses_the_expiry_alive_next_session():
    b = baselines_for(parse_stock_options(UDIFF), D)["TCS"]
    assert b["expiry"] == date(2026, 12, 29) and b["source"] == "nse_bhavcopy"
    assert b["call_oi"] == 875100 and b["put_oi"] == 850000
    # on the expiry day itself the settled series is skipped
    assert baselines_for(parse_stock_options(UDIFF), date(2026, 12, 29))["TCS"]["expiry"] == date(2027, 1, 25)


def test_missing_columns_fail_loudly():
    try:
        parse_stock_options("A,B\n1,2\n")
    except ValueError:
        return
    raise AssertionError("expected ValueError")


def test_guard_keeps_our_close_when_file_is_2x_off():
    rows = {"TCS": {"call_oi": 100, "put_oi": 100}, "INFY": {"call_oi": 10, "put_oi": 10}}
    keep, skipped = filter_against_captured(rows, {"TCS": ("angel_close", 190.0), "INFY": ("angel_close", 400.0)})
    assert set(keep) == {"TCS"} and skipped == ["INFY"]


def test_latest_closed_session():
    tue_evening = datetime(2026, 12, 8, 18, 30, tzinfo=IST)
    tue_noon = datetime(2026, 12, 8, 12, 0, tzinfo=IST)
    sat = datetime(2026, 12, 12, 10, 0, tzinfo=IST)
    mon_morning = datetime(2026, 12, 14, 8, 35, tzinfo=IST)
    assert latest_closed_session(tue_evening) == date(2026, 12, 8)
    assert latest_closed_session(tue_noon) == date(2026, 12, 7)
    assert latest_closed_session(sat) == date(2026, 12, 11)
    assert latest_closed_session(mon_morning) == date(2026, 12, 11)


def test_unzip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("BhavCopy_NSE_FO_0_0_0_20261208_F_0000.csv", UDIFF)
    assert unzip_csv(buf.getvalue()).startswith("TradDt")


def test_apply_replaces_captured_close_once(monkeypatch):
    import asyncio
    import sys
    import types

    import app.services.nse_bhavcopy as nb

    store = {"TCS": ("angel_close", 1_700_000.0)}
    saved = []
    fake = types.ModuleType("app.db.repository")

    async def sources(d):
        return dict(store)

    async def save(rows, trade_date=None):
        saved.append((trade_date, rows))
        for s, r in rows.items():
            store[s] = (r["source"], r["call_oi"] + r["put_oi"])
        return len(rows)

    fake.stock_oi_baseline_sources, fake.save_stock_option_oi_baseline = sources, save
    monkeypatch.setitem(sys.modules, "app.db.repository", fake)
    import app.db as appdb
    monkeypatch.setattr(appdb, "repository", fake, raising=False)
    nb._done.clear()

    calls = []

    async def fetch(d):
        calls.append(d)
        return UDIFF

    r = asyncio.run(nb.apply_official_baselines(D, fetch=fetch))
    assert r["status"] == "applied" and r["stocks"] == 1
    assert saved[0][0] == D and saved[0][1]["TCS"]["put_oi"] == 850000
    nb._done.clear()                       # a restart: DB already says nse_bhavcopy -> no download
    assert asyncio.run(nb.apply_official_baselines(D, fetch=fetch))["status"] == "done"
    assert len(calls) == 1

    async def not_yet(d):
        return None

    nb._done.clear()
    store.clear()
    assert asyncio.run(nb.apply_official_baselines(D, fetch=not_yet))["status"] == "not_published"


def test_latest_applies_previous_session_too(monkeypatch):
    import asyncio

    import app.services.nse_bhavcopy as nb

    seen = []

    async def fake_apply(d, fetch=None):
        seen.append(d)
        return {"status": "applied", "date": str(d)}

    monkeypatch.setattr(nb, "apply_official_baselines", fake_apply)
    asyncio.run(nb.apply_latest_official_baselines(datetime(2026, 12, 9, 23, 30, tzinfo=IST)))
    assert seen == [date(2026, 12, 8), date(2026, 12, 9)]
