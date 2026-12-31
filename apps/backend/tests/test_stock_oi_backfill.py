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

    async def fetch_stock_option_oi_history(self, symbol, day, to_minute):
        self.calls += 1
        s = self.scale
        return {
            "expiry": date(2026, 12, 29), "contracts": CONTRACTS,
            "history": {"1": [(M(9, 30), 130.0 * s)], "2": [(M(9, 17), 220.0 * s)]},
            "spot": {M(9, 15): 1491.0}, "fut": {},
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
    assert got["09:15"]["spot_prev"] == 1490.0
    assert asyncio.run(bf.backfill_symbol(src, "RELIANCE", DAY, NOW_LIVE)) == 0 and src.calls == 1


def test_after_the_close_the_whole_session_is_filled(fake_repo):
    n = asyncio.run(bf.backfill_symbol(FakeSource(), "RELIANCE", DAY, IST.localize(datetime(2026, 12, 10, 22, 30))))
    assert n == (15 * 60 + 45 - (9 * 60 + 15) + 1) - 2                       # every session minute but the 2 live ones
    assert max(fake_repo).strftime("%H:%M") == "15:45"


def test_backfill_writes_nothing_when_history_disagrees_with_live(fake_repo):
    n = asyncio.run(bf.backfill_symbol(FakeSource(scale=3.0), "RELIANCE", DAY, NOW_LIVE))
    assert n == 0 and fake_repo == {}


def test_a_failed_try_is_repeated_later_and_a_done_one_rests_longer(fake_repo, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(bf.time, "monotonic", lambda: clock[0])

    class Refusing(FakeSource):
        async def fetch_stock_option_oi_history(self, *a):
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


def test_a_stock_on_the_page_goes_before_the_stocks_of_a_sector(monkeypatch):
    bf.reset()
    done = []

    async def work(source, sym, step=1):
        done.append((sym, step))
        await asyncio.sleep(0)

    monkeypatch.setattr(bf, "backfill_symbol", work)
    monkeypatch.setattr(bf, "_source", object())

    async def run():
        for s in ("A", "B", "C"):
            assert bf.schedule(s, bf.GRID)
        assert not bf.schedule("B", bf.GRID)
        await asyncio.sleep(0)
        assert bf.schedule("TCS")
        await bf._runner

    asyncio.run(run())
    assert done == [("A", 5), ("TCS", 1), ("B", 5), ("C", 5)]
    bf.reset()


def test_after_the_day_every_stock_with_a_long_gap_is_queued(monkeypatch):
    from app.db import repository as repo

    whole = set(range(M(9, 18), M(15, 46), 6)) | {M(15, 45)}

    async def minutes(day):
        return {"FULL": whole, "LATE": {m for m in whole if m > M(11, 50)}, "CUT": {m for m in whole if not M(12, 0) < m < M(12, 40)}}

    asked = []
    monkeypatch.setattr(repo, "stock_option_oi_minutes", minutes)
    monkeypatch.setattr(bf, "schedule", lambda s, step=1: asked.append((s, step)) or True)
    assert asyncio.run(bf.schedule_day(DAY)) == 2
    assert asked == [("CUT", 5), ("LATE", 5)]


def test_an_opened_sector_queues_its_stocks_with_a_gap_and_no_second_sector(monkeypatch):
    from app.api.routes import sectorial_oi as api

    def pts(*minutes):
        return {"pts": [(IST.localize(datetime(2026, 12, 10, m // 60, m % 60)), 1, 1) for m in minutes]}

    m = {"series": {"IT": {"LATE": pts(M(11, 50), M(11, 56)), "FINE": pts(*range(M(9, 18), M(11, 57), 6))}}}
    asked = []
    monkeypatch.setattr(bf, "schedule", lambda s, step=1: asked.append((s, step)))
    api._fill_gaps(m, "IT")
    assert asked == [("LATE", 5)]
    monkeypatch.setattr(bf, "pending", lambda: 15)
    api._fill_gaps(m, "IT")
    api._fill_gaps(m, "METAL")
    assert len(asked) == 1
