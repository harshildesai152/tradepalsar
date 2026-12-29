"""The session after an expiry must have a previous-close OI of the expiry it trades."""
import asyncio
import sys
import types
from datetime import date, datetime

from app.data.angel_one import AngelOneDataSource
from app.engine.stock_oi_calc import IST
from app.services import stock_oi_rollover as roll
from app.services.nse_bhavcopy import filter_against_captured

EXPIRY = date(2026, 12, 29)      # a Tuesday: the December stock-option expiry
NEXT = date(2027, 1, 25)


def _at(d, h, m):
    return datetime(d.year, d.month, d.day, h, m, tzinfo=IST)


def _scrip(name, expiry, strike, side, token):
    return {"exch_seg": "NFO", "instrumenttype": "OPTSTK", "name": name, "expiry": expiry,
            "symbol": f"{name}{expiry}{strike}{side}", "strike": str(strike * 100), "token": token, "lotsize": "500"}


SCRIPS = [
    _scrip("TCS", "29DEC2026", 3000, "CE", "1"), _scrip("TCS", "29DEC2026", 3000, "PE", "2"),
    _scrip("TCS", "25JAN2027", 3000, "CE", "3"), _scrip("TCS", "25JAN2027", 3000, "PE", "4"),
    _scrip("TCS", "23FEB2027", 3000, "CE", "5"),
]


def test_expired_contracts_are_never_the_nearest_chain():
    chains = AngelOneDataSource._stock_chains
    assert chains(SCRIPS, {"TCS"}, EXPIRY)["TCS"]["expiry"] == "29DEC2026"       # still trades that day
    after = chains(SCRIPS, {"TCS"}, date(2026, 12, 30))["TCS"]
    assert after["expiry"] == "25JAN2027" and [r["token"] for r in after["rows"]] == ["3", "4"]
    assert chains(SCRIPS, {"INFY"}, EXPIRY) == {}
    assert chains(SCRIPS[:2], {"TCS"}, date(2026, 12, 30)) == {}                 # only dead contracts listed


def test_close_is_readable_only_between_two_sessions():
    d = EXPIRY
    assert roll.readable_close(_at(d, 8, 30)) == date(2026, 12, 28)
    assert roll.readable_close(_at(d, 9, 5)) is None
    assert roll.readable_close(_at(d, 12, 0)) is None
    assert roll.readable_close(_at(d, 15, 45)) is None
    assert roll.readable_close(_at(d, 15, 55)) == d
    assert roll.readable_close(_at(date(2026, 12, 30), 0, 20)) == d
    assert roll.readable_close(_at(date(2026, 12, 26), 12, 0)) != date(2026, 12, 26)   # Saturday


def test_missing_closes():
    chains = {"TCS": {"expiry": "25JAN2027"}, "INFY": {"expiry": "25JAN2027"}, "SBIN": {"expiry": "25JAN2027"}}
    stored = {"TCS": EXPIRY, "INFY": NEXT}
    assert roll.stocks_without_close(chains, stored) == {"TCS", "SBIN"}
    assert roll.stocks_without_close(chains, dict.fromkeys(chains, NEXT)) == set()


def _run(monkeypatch, stored, now, keep=lambda s: True):
    saved = {}
    fake = types.ModuleType("app.db.repository")

    async def expiries(day):
        return dict(stored)

    async def save(rows, trade_date=None):
        saved.update({s: (trade_date, r) for s, r in rows.items()})
        return len(rows)

    fake.stock_oi_baseline_expiries, fake.save_stock_option_oi_baseline = expiries, save
    monkeypatch.setitem(sys.modules, "app.db.repository", fake)
    import app.db as appdb
    monkeypatch.setattr(appdb, "repository", fake, raising=False)
    monkeypatch.setattr(roll, "datetime", type("Clock", (datetime,), {"now": classmethod(lambda c, tz=None: now)}))

    class Source:
        asked = None

        async def next_expiry_stock_chains(self, day):
            return AngelOneDataSource._stock_chains(SCRIPS, {"TCS"}, date(day.year, day.month, day.day + 1))

        async def fetch_stock_option_oi(self, symbols, chains, on_chunk, **kw):
            Source.asked = set(symbols)
            kept = {s: {"call_oi": 10.0, "put_oi": 5.0, "strikes": {"3000": [10, 5, 1, 1]}, "expiry": NEXT}
                    for s in symbols if keep(s)}
            await on_chunk(kept, [s for s in symbols if not keep(s)])
            return kept

    return asyncio.run(roll.store_missing_closes(Source(), now)), saved, Source


def test_after_an_expiry_the_next_series_close_is_stored(monkeypatch):
    r, saved, _ = _run(monkeypatch, {"TCS": EXPIRY}, _at(EXPIRY, 16, 0))
    assert r == {"day": EXPIRY, "missing": 1, "saved": 1}
    day, row = saved["TCS"]
    assert day == EXPIRY and row["expiry"] == NEXT
    assert row["bucket"].astimezone(IST).strftime("%H:%M") == "15:30" and row["source"] == "angel_close"


def test_nothing_is_read_when_every_close_is_there_or_the_market_trades(monkeypatch):
    r, saved, src = _run(monkeypatch, {"TCS": NEXT}, _at(EXPIRY, 16, 0))
    assert r["missing"] == 0 and not saved and src.asked is None
    r, saved, src = _run(monkeypatch, {}, _at(EXPIRY, 11, 0))
    assert r["day"] is None and not saved and src.asked is None


def test_an_incomplete_chain_is_not_stored(monkeypatch):
    r, saved, _ = _run(monkeypatch, {"TCS": EXPIRY}, _at(EXPIRY, 16, 0), keep=lambda s: False)
    assert r["missing"] == 1 and r["saved"] == 0 and not saved


def test_bhavcopy_guard_compares_the_same_expiry_only():
    rows = {"TCS": {"call_oi": 100, "put_oi": 100, "expiry": NEXT}}
    # our close is the expired series (5x larger): not comparable, the official row is kept
    assert set(filter_against_captured(rows, {"TCS": ("angel_close", 1000.0, EXPIRY)})[0]) == {"TCS"}
    assert filter_against_captured(rows, {"TCS": ("angel_close", 1000.0, NEXT)})[1] == ["TCS"]
