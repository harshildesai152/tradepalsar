"""Rebuilding missed Stock OI minutes from Angel's per-contract OI history."""
import asyncio
from datetime import date, datetime

import pytest

from app.core.timeframes import IST
from app.engine.stock_oi_calc import side_value
from app.services import stock_oi_backfill as bf
from app.services.stock_oi_ingest import missing_minutes, overlap_check, rebuild_minutes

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
    assert n == (15 * 60 + 30 - (9 * 60 + 15) + 1) - 2                       # every session minute but the 2 live ones
    assert max(fake_repo).strftime("%H:%M") == "15:30"


def test_backfill_writes_nothing_when_history_disagrees_with_live(fake_repo):
    n = asyncio.run(bf.backfill_symbol(FakeSource(scale=3.0), "RELIANCE", DAY, NOW_LIVE))
    assert n == 0 and fake_repo == {}
