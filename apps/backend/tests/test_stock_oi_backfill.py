"""Rebuilding missed Stock OI minutes from Angel's per-contract OI history."""
import asyncio
from datetime import date, datetime

import pytest

from app.core.timeframes import IST
from app.engine.stock_oi_calc import side_value
from app.services import stock_oi_backfill as bf
from app.services.stock_oi_ingest import has_hole, missing_minutes, overlap_check, rebuild_minutes, stale_grid_minutes

CONTRACTS = [
    {"token": "1", "strike": 1500.0, "type": "CE"},
    {"token": "2", "strike": 1500.0, "type": "PE"},
    {"token": "3", "strike": 1520.0, "type": "CE"},
    {"token": "4", "strike": 1520.0, "type": "PE"},
]
BASE = {"1500": [100.0, 200.0, 5.0, 6.0], "1520": [50.0, 10.0, 2.0, 9.0]}
M = lambda h, m: h * 60 + m  # noqa: E731


def test_missing_minutes():
    have = {M(10, 21), M(10, 22), M(10, 24)}
    assert missing_minutes(have, M(10, 24), M(10, 20)) == [M(10, 20), M(10, 23)]
    assert len(missing_minutes(have, M(10, 24))) == (M(10, 24) - M(9, 15) + 1) - 3


def test_rebuild_starts_from_previous_close_and_forward_fills():
    hist = {"1": [(M(9, 20), 130.0), (M(9, 40), 160.0)], "4": [(M(9, 16), 0.0)]}
    out = rebuild_minutes(CONTRACTS, hist, BASE, [M(9, 15), M(9, 20), M(9, 30), M(9, 45)])
    assert out[M(9, 15)]["call_oi"] == 150 and out[M(9, 15)]["put_oi"] == 210   # = previous close
    assert out[M(9, 20)]["call_oi"] == 180 and out[M(9, 20)]["put_oi"] == 200   # 1 -> 130, 4 -> 0
    assert out[M(9, 30)]["call_oi"] == 180                                     # unchanged until next row
    assert out[M(9, 45)]["call_oi"] == 210
    # LTP is unknown from OI history: null, so the premium value is "unavailable", never 0
    assert out[M(9, 45)]["strikes"]["1500"] == [160.0, 200.0, None, None]
    assert side_value(out[M(9, 45)]["strikes"], "call") is None
    assert side_value(BASE, "call") == 100 * 5 + 50 * 2


def test_overlap_check_accepts_match_and_rejects_unit_mismatch():
    rebuilt = {M(10, 21): {"call_oi": 1000.0, "put_oi": 500.0}, M(10, 22): {"call_oi": 1004.0, "put_oi": 501.0}}
    ok, n, dev = overlap_check(rebuilt, {M(10, 21): (1001.0, 500.0), M(10, 22): (1004.0, 502.0)}, 1.0)
    assert ok and n == 2 and dev < 1
    ok, _, dev = overlap_check(rebuilt, {M(10, 21): (1000.0 * 250, 500.0 * 250)}, 1.0)   # lots vs shares
    assert not ok and dev > 90
    assert overlap_check(rebuilt, {}, 1.0)[0] is False                                    # nothing to verify against


# --- backfill_symbol end to end with a fake source / repository -------------
DAY = date(2026, 12, 10)
NOW_LIVE = IST.localize(datetime(2026, 12, 10, 9, 19, 40))


def _row(h, m, call, put):
    return {
        "bucket": IST.localize(datetime(2026, 12, 10, h, m)), "call_oi": call, "put_oi": put,
        "expiry": date(2026, 12, 29), "strikes": "{}", "spot": 1500.0, "spot_prev": 1490.0,
        "fut": 1505.0, "fut_prev": 1495.0,
    }


class FakeSource:
    def __init__(self, scale=1.0):
        self.calls = 0
        self.scale = scale

    async def fetch_stock_option_oi_history(self, symbol, day, to_minute, at_once=8):
        self.calls += 1
        s = self.scale
        return {
            "expiry": date(2026, 12, 29), "contracts": CONTRACTS,
            "history": {"1": [(M(9, 30), 130.0 * s)], "2": [(M(9, 17), 220.0 * s)]},
        }


@pytest.fixture
def fake_repo(monkeypatch):
    from app.db import repository as repo

    saved = {}
    live = [_row(9, 18, 150.0, 230.0), _row(9, 19, 150.0, 230.0)]   # page opened at 09:18

    async def load_day(sym, day, expiries=None):
        return live

    async def load_base(sym, before=None):
        return {"strikes": BASE, "expiry": date(2026, 12, 29), "trade_date": date(2026, 12, 9)}

    async def insert(sym, rows):
        saved.update(rows)
        return len(rows)

    async def prices(sym, day):
        return {"spot": {M(9, 15): 1491.0}, "fut": {M(9, 15): 1496.0}}

    monkeypatch.setattr(repo, "load_minute_prices", prices)
    monkeypatch.setattr(repo, "load_stock_option_oi_day", load_day)
    monkeypatch.setattr(repo, "load_stock_option_oi_baseline", load_base)
    monkeypatch.setattr(repo, "insert_missing_stock_option_oi", insert)
    bf.reset()
    yield saved
    bf.reset()


def test_backfill_fills_only_missing_minutes_and_runs_once(fake_repo):
    src = FakeSource()
    n = asyncio.run(bf.backfill_symbol(src, "reliance", DAY, NOW_LIVE))
    assert n == 3                                                   # 09:15, 09:16, 09:17
    got = {k.strftime("%H:%M"): v for k, v in fake_repo.items()}
    assert sorted(got) == ["09:15", "09:16", "09:17"]
    assert got["09:15"]["call_oi"] == 150 and got["09:15"]["put_oi"] == 210
    assert got["09:17"]["put_oi"] == 230
    assert got["09:15"]["spot"] == 1491.0 and got["09:16"]["spot"] == 0.0   # missing price stays missing
    assert got["09:15"]["fut"] == 1496.0 and got["09:17"]["fut"] == 0.0
    assert got["09:15"]["spot_prev"] == 1490.0
    assert asyncio.run(bf.backfill_symbol(src, "RELIANCE", DAY, NOW_LIVE)) == 0 and src.calls == 1


def test_after_the_close_the_whole_session_is_filled(fake_repo):
    n = asyncio.run(bf.backfill_symbol(FakeSource(), "RELIANCE", DAY, IST.localize(datetime(2026, 12, 10, 22, 30))))
    assert n == (15 * 60 + 45 - (9 * 60 + 15) + 1) - 2                       # every session minute but the 2 live ones
    assert max(fake_repo).strftime("%H:%M") == "15:45"


def test_a_contract_without_a_trade_has_the_oi_of_the_newest_reading(fake_repo, monkeypatch):
    from app.db import repository as repo

    class Src(FakeSource):
        async def fetch_stock_option_oi_history(self, *a, at_once=8):
            self.at_once = at_once
            return {**await super().fetch_stock_option_oi_history(*a), "idle": {"3"}}

    async def load_day(sym, day, expiries=None):        # the close file said 50 for it, the quotes say 90
        now = '{"1500": [100, 220, 1, 1], "1520": [90, 10, 1, 1]}'
        return [{**_row(9, m, 190.0, 230.0), "strikes": now} for m in (18, 19)]

    monkeypatch.setattr(repo, "load_stock_option_oi_day", load_day)
    src = Src()
    assert asyncio.run(bf.backfill_symbol(src, "RELIANCE", DAY, NOW_LIVE)) == 3 and src.at_once == 8
    assert [r["call_oi"] for r in fake_repo.values()] == [190.0] * 3
    late = IST.localize(datetime(2026, 12, 10, 22, 30))
    asyncio.run(bf.backfill_symbol(src, "RELIANCE", DAY, late, step=bf.GRID))
    assert src.at_once == 2         # 8 would halve the speed of the live pass


def test_the_oi_after_the_last_trade_is_the_live_one(fake_repo, monkeypatch):
    """HBLENGINE, 31 Dec 2026: one trade in a contract, the history says 0 at that minute and
    nothing after it, the live OI is 700. The rebuilt total was 1.08 % low and was refused."""
    from app.db import repository as repo

    class Src(FakeSource):
        def __init__(self, scale=1.0):
            super().__init__(scale)

        async def fetch_stock_option_oi_history(self, *a, **k):
            h = await super().fetch_stock_option_oi_history(*a, **k)
            return {**h, "history": {"1": [(M(9, 17), 100.0 * self.scale)], "2": [(M(10, 5), 200.0 * self.scale)]}}

    now = '{"1500": [107, 250, 1, 1], "1520": [50, 10, 1, 1]}'

    async def load_day(sym, day, expiries=None):
        return [{**_row(10, m, 157.0, 210.0), "strikes": now} for m in range(3, 8)]

    monkeypatch.setattr(repo, "load_stock_option_oi_day", load_day)
    at = IST.localize(datetime(2026, 12, 10, 10, 8))
    assert asyncio.run(bf.backfill_symbol(Src(), "RELIANCE", DAY, at)) == 48
    got = {k.strftime("%H:%M"): v for k, v in fake_repo.items()}
    assert [got[t]["call_oi"] for t in ("09:16", "09:17", "09:18", "10:02")] == [150, 150, 157, 157]
    assert got["10:02"]["put_oi"] == 210        # traded 2 minutes ago: the history stands
    fake_repo.clear()
    bf.reset()                                  # lots instead of shares do not slip through
    assert asyncio.run(bf.backfill_symbol(Src(scale=1 / 250), "RELIANCE", DAY, at)) == 0 and not fake_repo


def test_a_strike_our_close_does_not_know_starts_with_what_it_opened_with(fake_repo, monkeypatch):
    from app.db import repository as repo

    class Src(FakeSource):
        async def fetch_stock_option_oi_history(self, *a, **k):
            h = await super().fetch_stock_option_oi_history(*a, **k)
            return {**h, "contracts": [*CONTRACTS, {"token": "5", "strike": 1540.0, "type": "PE"}],
                    "history": {**h["history"], "5": [(M(9, 18), 900.0)]}}

    now = '{"1500": [100, 220, 1, 1], "1520": [50, 10, 1, 1], "1540": [0, 910, 1, 1]}'

    async def load_day(sym, day, expiries=None):
        return [{**_row(9, m, 150.0, 1140.0), "strikes": now} for m in (18, 19)]

    monkeypatch.setattr(repo, "load_stock_option_oi_day", load_day)
    assert asyncio.run(bf.backfill_symbol(Src(), "RELIANCE", DAY, NOW_LIVE)) == 3
    assert [r["put_oi"] for r in fake_repo.values()] == [1110.0, 1110.0, 1130.0]


def test_the_log_names_the_contracts_that_do_not_match(fake_repo, caplog):
    with caplog.at_level("WARNING"):
        asyncio.run(bf.backfill_symbol(FakeSource(scale=3.0), "RELIANCE", DAY, NOW_LIVE))
    assert "1500 PE close 200 rebuilt 660 live 0 (1 rows)" in caplog.text


def test_backfill_writes_nothing_when_history_disagrees_with_live(fake_repo):
    n = asyncio.run(bf.backfill_symbol(FakeSource(scale=3.0), "RELIANCE", DAY, NOW_LIVE))
    assert n == 0 and fake_repo == {}


def test_a_failed_try_is_repeated_later_and_a_done_one_rests_longer(fake_repo, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(bf.time, "monotonic", lambda: clock[0])

    class Refusing(FakeSource):
        async def fetch_stock_option_oi_history(self, *a, **k):
            self.calls += 1
            raise RuntimeError("Access denied because of exceeding access rate")

    src = Refusing()
    with pytest.raises(RuntimeError):
        asyncio.run(bf.backfill_symbol(src, "RELIANCE", DAY, NOW_LIVE))
    assert asyncio.run(bf.backfill_symbol(src, "RELIANCE", DAY, NOW_LIVE)) == 0 and src.calls == 1
    clock[0] += bf._RETRY
    ok = FakeSource()
    assert asyncio.run(bf.backfill_symbol(ok, "RELIANCE", DAY, NOW_LIVE)) == 3
    clock[0] += bf._RETRY
    assert asyncio.run(bf.backfill_symbol(ok, "RELIANCE", DAY, NOW_LIVE)) == 0 and ok.calls == 1


def test_sector_grid_fills_only_a_long_gap_and_only_grid_minutes(fake_repo):
    src = FakeSource()
    assert asyncio.run(bf.backfill_symbol(src, "RELIANCE", DAY, NOW_LIVE, step=bf.GRID)) == 0    # 3 minutes: not worth it
    assert src.calls == 0
    bf.reset()
    late = IST.localize(datetime(2026, 12, 10, 22, 30))
    asyncio.run(bf.backfill_symbol(src, "RELIANCE", DAY, late, step=bf.GRID))
    got = sorted(k.strftime("%H:%M") for k in fake_repo)
    assert got[:3] == ["09:15", "09:25", "09:30"] and got[-1] == "15:45"                          # 09:20 has 09:18/09:19


def test_holes():
    have = {M(9, 15), M(9, 16), M(9, 19)}
    assert not has_hole(have, M(9, 19), 3) and has_hole(have, M(9, 19), 2)
    assert has_hole({M(11, 50)}, M(11, 50), 15) and has_hole({M(9, 15)}, M(9, 30), 15)
    assert stale_grid_minutes({M(9, 19)}, M(9, 30), 5) == [M(9, 15), M(9, 25), M(9, 30)]


def test_the_oi_is_filled_even_when_no_price_can_be_had(fake_repo, monkeypatch):
    from app.db import repository as repo

    async def none(sym, day):
        return {"spot": {}, "fut": {}}

    class Throttled(FakeSource):
        asked = 0

        async def fetch_futures_minutes(self, sym, day, to_minute):
            Throttled.asked += 1
            raise RuntimeError("no Angel account free for candle before the deadline")

    monkeypatch.setattr(repo, "load_minute_prices", none)
    late = IST.localize(datetime(2026, 12, 10, 22, 30))
    assert asyncio.run(bf.backfill_symbol(Throttled(), "RELIANCE", DAY, late)) > 300 and Throttled.asked == 1
    assert {r["fut"] for r in fake_repo.values()} == {0.0}


def test_futures_prices_of_an_outage_come_from_the_exchange(fake_repo):
    class Src(FakeSource):
        async def fetch_futures_minutes(self, sym, day, to_minute):
            return {M(9, 15): 1.0, M(11, 0): 1501.0}

    asyncio.run(bf.backfill_symbol(Src(), "RELIANCE", DAY, IST.localize(datetime(2026, 12, 10, 22, 30))))
    got = {k.strftime("%H:%M"): v["fut"] for k, v in fake_repo.items()}
    assert got["11:00"] == 1501.0 and got["09:15"] == 1496.0      # our own reading wins


def test_a_stock_without_a_reading_yet_is_tried_again_after_a_minute(fake_repo, monkeypatch):
    from app.db import repository as repo

    clock = [1000.0]
    monkeypatch.setattr(bf.time, "monotonic", lambda: clock[0])
    full = repo.load_stock_option_oi_day

    async def empty(*a, **k):
        return []

    monkeypatch.setattr(repo, "load_stock_option_oi_day", empty)
    assert asyncio.run(bf.backfill_symbol(FakeSource(), "RELIANCE", DAY, NOW_LIVE)) == 0
    monkeypatch.setattr(repo, "load_stock_option_oi_day", full)
    clock[0] += 61
    assert asyncio.run(bf.backfill_symbol(FakeSource(), "RELIANCE", DAY, NOW_LIVE)) == 3


def test_a_stock_on_the_page_does_not_wait_for_the_others(monkeypatch):
    """31 Dec 2026: AUBANK was opened and stood behind a stock of a sector for minutes."""
    bf.reset()
    done = []

    async def run():
        slow = asyncio.Event()

        async def work(source, sym, step=1):
            if step != 1:
                await slow.wait()
            done.append((sym, step))

        monkeypatch.setattr(bf, "backfill_symbol", work)
        for s in ("A", "B", "C", "D"):
            assert bf.schedule(s, bf.GRID)
        await asyncio.sleep(0)                      # A is being worked on, and it takes long
        assert not bf.schedule("B", bf.GRID)        # asked twice: once in the queue
        assert not bf.schedule("C", bf.GRID, first=True) and bf.schedule("E", bf.GRID, first=True)
        assert bf.schedule("AUBANK")
        await bf._runners[1]
        assert done == [("AUBANK", 1)]
        slow.set()
        await bf._runners[bf.GRID]

    monkeypatch.setattr(bf, "_source", object())
    asyncio.run(run())
    assert [s for s, _ in done] == ["AUBANK", "A", "E", "C", "B", "D"]
    bf.reset()


def test_every_stock_with_a_long_gap_is_found_during_and_after_the_session(monkeypatch):
    from app.db import repository as repo

    whole = set(range(M(9, 18), M(15, 46), 6)) | {M(15, 45)}
    upto = [M(12, 45)]

    async def minutes(day):
        assert day == DAY
        days = {"FULL": whole, "LATE": {m for m in whole if m > M(11, 50)}, "CUT": {m for m in whole if not M(12, 0) < m < M(12, 40)}}
        return {s: {m for m in d if m <= upto[0]} for s, d in days.items()}

    asked = []
    monkeypatch.setattr(repo, "stock_option_oi_minutes", minutes)
    monkeypatch.setattr(bf, "schedule", lambda s, step=1: asked.append((s, step)) or True)
    assert asyncio.run(bf.schedule_day(IST.localize(datetime(2026, 12, 10, 12, 46)))) == 2
    assert asked == [("CUT", 5), ("LATE", 5)]
    assert asyncio.run(bf.schedule_day(IST.localize(datetime(2026, 12, 10, 18, 0)))) == 3     # nothing after 12:45


def test_an_opened_sector_brings_its_stocks_with_a_gap_to_the_front(monkeypatch):
    from app.api.routes import sectorial_oi as api

    def pts(*minutes):
        return {"pts": [(IST.localize(datetime(2026, 12, 10, m // 60, m % 60)), 1, 1) for m in minutes]}

    m = {"series": {"IT": {"LATE": pts(M(11, 50), M(11, 56)), "FINE": pts(*range(M(9, 18), M(11, 57), 6))}}}
    asked = []
    monkeypatch.setattr(bf, "schedule", lambda s, step=1, first=False: asked.append((s, step, first)))
    api._fill_gaps(m, "IT")
    api._fill_gaps(m, "METAL")
    assert asked == [("LATE", 5, True)]


# --- the history of a chain -------------------------------------------------
def _source(answer, rows=40):
    from types import SimpleNamespace

    from app.data.angel_one import AngelOneDataSource

    src = AngelOneDataSource()
    src._instruments = [SimpleNamespace(symbol="TCS", token="9", fut_token="8")]
    src._stk_opt_chains = {"TCS": {"expiry": "29DEC2026", "rows": [
        {"token": str(i), "strike": 100.0 + i, "type": "CE"} for i in range(rows)]}}
    src.asked, src.running, src.most = [], 0, 0

    async def ready():
        return None

    class Pool:
        async def execute(self, op, fn, **kw):
            assert op == "getOIData"            # never a candle call: Angel refused those for hours
            tok = fn(SimpleNamespace(getOIData=lambda p: p))["symboltoken"]
            src.asked.append(tok)
            src.running += 1
            src.most = max(src.most, src.running)
            await asyncio.sleep(0)
            src.running -= 1
            return answer(tok, src.asked.count(tok))

    src._ensure_stock_option_index, src._general_pool = ready, Pool()
    return src


def _rows(tok, n):
    return {"status": True, "data": [{"time": "2026-12-10T09:20:00+05:30", "oi": 10}, {"time": "2026-12-09T15:20:00+05:30", "oi": 9}]}


def test_contracts_are_asked_together_and_the_ones_without_a_trade_not_at_all():
    src = _source(_rows)
    at = IST.localize(datetime(2026, 12, 10, 12, 36))
    src._stk_opt_idle = {"1": (at, 5.0), "2": (at, 0.0), "3": (at.replace(hour=9), 1.0), "4": (at.replace(day=9), 1.0)}
    got = asyncio.run(src.fetch_stock_option_oi_history("TCS", DAY, M(12, 37)))
    assert len(got["contracts"]) == 40 and set(src.asked) == {str(i) for i in range(40)} - {"1", "2"}
    assert got["history"]["0"] == [(M(9, 20), 10.0)] and got["history"]["1"] == [] and got["idle"] == {"1", "2"}
    assert 1 < src.most <= 8


def test_a_refused_contract_is_asked_again_and_not_the_whole_chain(monkeypatch):
    from app.data import angel_one as ao

    async def no_wait(_s, real=asyncio.sleep):
        await real(0)

    monkeypatch.setattr(ao.asyncio, "sleep", no_wait)

    def once(tok, n):
        if tok == "5" and n == 1:
            raise RuntimeError("Access denied because of exceeding access rate")
        return _rows(tok, n)

    src = _source(once)
    got = asyncio.run(src.fetch_stock_option_oi_history("TCS", DAY, M(12, 37)))
    assert got["history"]["5"] and src.asked.count("5") == 2 and len(src.asked) == 41
    src = _source(lambda tok, n: {"status": False, "errorcode": "AB1021"} if tok == "5" else _rows(tok, n))
    with pytest.raises(RuntimeError):           # a partial chain is never handed out
        asyncio.run(src.fetch_stock_option_oi_history("TCS", DAY, M(12, 37)))
