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
    assert roll.readable_close(_at(d, 16, 0)) is None
    assert roll.readable_close(_at(d, 16, 10)) == d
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
    r, saved, _ = _run(monkeypatch, {"TCS": EXPIRY}, _at(EXPIRY, 16, 30))
    assert r == {"day": EXPIRY, "missing": 1, "saved": 1}
    day, row = saved["TCS"]
    assert day == EXPIRY and row["expiry"] == NEXT
    assert row["bucket"].astimezone(IST).strftime("%H:%M") == "15:45" and row["source"] == "angel_close"


def test_nothing_is_read_when_every_close_is_there_or_the_market_trades(monkeypatch):
    r, saved, src = _run(monkeypatch, {"TCS": NEXT}, _at(EXPIRY, 16, 30))
    assert r["missing"] == 0 and not saved and src.asked is None
    r, saved, src = _run(monkeypatch, {}, _at(EXPIRY, 11, 0))
    assert r["day"] is None and not saved and src.asked is None


def test_an_incomplete_chain_is_not_stored(monkeypatch):
    r, saved, _ = _run(monkeypatch, {"TCS": EXPIRY}, _at(EXPIRY, 16, 30), keep=lambda s: False)
    assert r["missing"] == 1 and r["saved"] == 0 and not saved


def test_bhavcopy_guard_compares_the_same_expiry_only():
    rows = {"TCS": {"call_oi": 100, "put_oi": 100, "expiry": NEXT}}
    # our close is the expired series (5x larger): not comparable, the official row is kept
    assert set(filter_against_captured(rows, {"TCS": ("angel_close", 1000.0, EXPIRY)})[0]) == {"TCS"}
    assert filter_against_captured(rows, {"TCS": ("angel_close", 1000.0, NEXT)})[1] == ["TCS"]


def test_bhavcopy_job_reads_the_stored_closes_as_the_database_returns_them(tmp_path):
    """Against a real database: the stored rows' shape and the job that reads them must agree."""
    import os
    import subprocess

    code = (
        "import asyncio\n"
        "from datetime import date\n"
        "from app.db.session import init_models\n"
        "from app.db import repository as repo\n"
        "from app.services import nse_bhavcopy as nb\n"
        "D, OLD, NEXT = date(2026, 12, 29), date(2026, 12, 29), date(2027, 1, 25)\n"
        "def row(n, e, src): return {'call_oi': n, 'put_oi': n, 'strikes': {'3000': [n, n, 1, 1]}, 'expiry': e, 'source': src}\n"
        "async def main():\n"
        "    await init_models()\n"
        "    await repo.save_stock_option_oi_baseline({'TCS': row(900.0, OLD, 'angel_close')}, trade_date=D)\n"
        "    assert await repo.stock_oi_baseline_expiries(D) == {'TCS': OLD}\n"
        "    nb.parse_stock_options = lambda text: text\n"
        "    nb.baselines_for = lambda parsed, day: {'TCS': row(100.0, NEXT, 'nse_bhavcopy')}\n"
        "    async def fetch(d): return 'file'\n"
        "    r = await nb.apply_official_baselines(D, fetch=fetch)\n"
        "    assert r['status'] == 'applied' and r['stocks'] == 1, r\n"
        "    nb._done.clear()\n"
        "    assert (await nb.apply_official_baselines(D, fetch=fetch))['status'] == 'done'\n"
        "    b = await repo.load_stock_option_oi_baselines([NEXT], before=date(2026, 12, 30))\n"
        "    assert b['TCS']['expiry'] == NEXT and b['TCS']['call_oi'] == 100.0\n"
        "asyncio.run(main())\n"
    )
    env = {**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{tmp_path}/t.db", "PYTHONPATH": os.getcwd()}
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]


# --- strikes the exchange added during the session (Dec 31 2026: CUPID) ------
def _strikes_run(monkeypatch, opened, base_day=date(2026, 12, 30), times=1):
    """CUPID's stored close knows strike 240; today's chain has 200 and 220 as well."""
    from app.db import repository as repo

    rows = [{"token": f"{k}{s}", "strike": float(k), "type": s} for k in (200, 220, 240) for s in ("CE", "PE")]
    known = {"240": [500.0, 300.0, 1.0, 1.0]}
    asked, saved = [], {}

    class Source:
        async def stock_option_chains(self):
            return 7, {"CUPID": {"expiry": "25JAN2027", "rows": rows}, "NEW": {"expiry": "25JAN2027", "rows": rows}}

        async def stock_option_open_oi(self, sym, tokens, now):
            asked.append((sym, tokens))
            if isinstance(opened, Exception):
                raise opened
            return {t: v for t, v in opened.items() if t in tokens}

    async def closes(before=None):
        assert before == date(2026, 12, 31)
        return {"CUPID": {"trade_date": base_day, "expiry": date(2027, 1, 25), "strikes": known}}

    async def add(sym, day, strikes):
        saved.setdefault((sym, day), {}).update(strikes)
        known.update({k: [*v, None, None] for k, v in strikes.items()})

    monkeypatch.setattr(repo, "load_stock_option_oi_baselines", closes)
    monkeypatch.setattr(repo, "add_close_strikes", add)
    monkeypatch.setattr(roll, "_strikes_done", None)
    left = [asyncio.run(roll.complete_close_strikes(Source(), _at(date(2026, 12, 31), 9, 22 + 5 * i))) for i in range(times)]
    return left, asked, saved


def test_strikes_added_during_the_last_session_join_its_close(monkeypatch):
    opened = {"200CE": 0.0, "200PE": 5_000_000.0, "220CE": 10.0, "220PE": 20.0}
    left, asked, saved = _strikes_run(monkeypatch, opened, times=2)
    assert saved == {("CUPID", date(2026, 12, 30)): {"200": [0.0, 5_000_000.0], "220": [10.0, 20.0]}}
    assert left == [0, 0] and asked == [("CUPID", ["200CE", "200PE", "220CE", "220PE"])]   # 240 is known; asked once


def test_a_strike_is_added_only_when_both_its_contracts_are_known(monkeypatch):
    left, asked, saved = _strikes_run(monkeypatch, {"200CE": 1.0, "200PE": 2.0, "220CE": 3.0}, times=2)
    assert list(saved.values()) == [{"200": [1.0, 2.0]}] and left == [1, 1]
    assert asked[1] == ("CUPID", ["220CE", "220PE"])                        # looked at again for the other one
    left, _, saved = _strikes_run(monkeypatch, RuntimeError("refused"))
    assert left == [1] and not saved
    left, asked, saved = _strikes_run(monkeypatch, {}, base_day=date(2026, 12, 29))     # an older close: not this job's
    assert left == [0] and not asked and not saved


def test_what_a_contract_opened_with():
    from app.data.angel_one import AngelOneDataSource

    src, asked = AngelOneDataSource(), []
    now = _at(date(2026, 12, 31), 12, 30)
    src._stk_opt_idle = {"idle": (now, 700.0), "old": (_at(date(2026, 12, 30), 16, 0), 1.0)}

    async def minutes(sym, tok, day, frm, to):
        asked.append((tok, frm, to))
        return {"traded": [(555, 40.0), (600, 90.0)], "old": [(560, 5.0)]}.get(tok, [])

    src._oi_minutes = minutes
    got = asyncio.run(src.stock_option_open_oi("CUPID", ["idle", "traded", "old", "unknown"], now))
    assert got == {"idle": 700.0, "traded": 40.0, "old": 5.0}
    assert asked[0] == ("traded", "2026-12-31 09:15", "2026-12-31 12:30") and len(asked) == 3


def test_added_strikes_in_the_database(tmp_path):
    import os
    import subprocess

    code = (
        "import asyncio\n"
        "from datetime import date\n"
        "from app.db.session import init_models\n"
        "from app.db import repository as repo\n"
        "from app.engine.stock_oi_calc import side_total\n"
        "from app.services.stock_oi_ingest import parse_strikes\n"
        "D = date(2026, 12, 30)\n"
        "async def main():\n"
        "    await init_models()\n"
        "    r = {'call_oi': 5, 'put_oi': 3, 'strikes': {'240': [5, 3, 1, 2]}, 'expiry': date(2027, 1, 25)}\n"
        "    await repo.save_stock_option_oi_baseline({'CUPID': r}, trade_date=D)\n"
        "    await repo.add_close_strikes('CUPID', D, {'200': [0.0, 50.0], '240': [9.0, 9.0]})\n"
        "    await repo.add_close_strikes('TCS', D, {'200': [0.0, 50.0]})\n"
        "    b = await repo.load_stock_option_oi_baselines(before=date(2026, 12, 31))\n"
        "    assert list(b) == ['CUPID'] and (b['CUPID']['call_oi'], b['CUPID']['put_oi']) == (5, 53), b\n"
        "    s = parse_strikes(b['CUPID']['strikes'])\n"
        "    assert s == {'240': [5, 3, 1, 2], '200': [0, 50, None, None]} and side_total(s, 'put') == 53, s\n"
        "asyncio.run(main())\n"
    )
    env = {**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{tmp_path}/t.db", "PYTHONPATH": os.getcwd()}
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
