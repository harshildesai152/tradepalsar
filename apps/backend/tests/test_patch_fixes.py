"""Regression tests for the Pile-A live-fix patches.

P2  REST-fallback candles carry real per-minute volume (day-cumulative delta),
    not a fabricated 0.
P5  _market_data raises when Angel stays throttled after all retries instead
    of returning the AB1021 dict as "no data".
P6  MPI / DMPE stamp updated_at with IST-aware datetimes (naive datetimes were
    persisted as-if-IST by jsonresponse, shifting history by 5h30m on UTC hosts).
"""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest

from app.data.angel_one import AngelOneDataSource
from app.data.angel_pool import AngelAccountPool
from app.engine.dmpe_engine import evaluate_stock_dmpe
from app.engine.mpi_engine import compute_mpi
from app.engine.orchestrator import Orchestrator
from tests.conftest import ist_dt


# ---------------------------------------------------------------------------
# P2 — fallback LTP snapshots must produce the cumulative-day-volume delta
# ---------------------------------------------------------------------------


class _Clock:
    """Stands in for orchestrator.datetime so ingest_ltp_snapshot's internal
    clock is deterministic (it calls datetime.now(IST) directly)."""

    _now = None

    @classmethod
    def now(cls, tz=None):
        return cls._now


def _snap(symbol: str, ltp: float, vol: float | None) -> dict:
    row = {"ltp": ltp}
    if vol is not None:
        row["vol"] = vol
    return row


def test_fallback_minute_volume_is_cumulative_delta(monkeypatch):
    import app.engine.orchestrator as orch_mod

    monkeypatch.setattr(orch_mod, "datetime", _Clock)
    orch = Orchestrator()

    # First snapshot of the 09:15 minute: cumulative day-volume 1000.
    _Clock._now = ist_dt(9, 15).replace(second=30)
    orch.ingest_ltp_snapshot({"SYM": _snap("SYM", 100.0, 1000)})
    # Later snapshot, same minute: cumulative 1020.
    _Clock._now = ist_dt(9, 15).replace(second=50)
    orch.ingest_ltp_snapshot({"SYM": _snap("SYM", 101.0, 1020)})
    # Minute rolls over: the 09:15 candle must carry 1020 - 1000 = 20, not 0.
    _Clock._now = ist_dt(9, 16).replace(second=10)
    orch.ingest_ltp_snapshot({"SYM": _snap("SYM", 102.0, 1025)})

    minute = orch.books["SYM"]._minutes[0]
    assert minute.start == ist_dt(9, 15)
    assert minute.volume == 20.0, "fallback volume must be the per-minute delta, not 0"


def test_fallback_minute_volume_clamped_nonnegative(monkeypatch):
    """A mid-minute restart re-seeds the cumulative lower than the previous
    snapshot; the delta must clamp to 0, never go negative."""
    import app.engine.orchestrator as orch_mod

    monkeypatch.setattr(orch_mod, "datetime", _Clock)
    orch = Orchestrator()

    _Clock._now = ist_dt(9, 15).replace(second=10)
    orch.ingest_ltp_snapshot({"SYM": _snap("SYM", 100.0, 5000)})
    _Clock._now = ist_dt(9, 15).replace(second=40)
    orch.ingest_ltp_snapshot({"SYM": _snap("SYM", 101.0, 4000)})
    _Clock._now = ist_dt(9, 16).replace(second=5)
    orch.ingest_ltp_snapshot({"SYM": _snap("SYM", 102.0, 4000)})

    assert orch.books["SYM"]._minutes[0].volume == 0.0


# ---------------------------------------------------------------------------
# P5 — rate-limited after retries must raise, not read as empty data
# ---------------------------------------------------------------------------


def _pool_with(reply):
    """An AngelAccountPool wired to one fake account returning `reply`.

    REST calls now go through AngelAccountPool (app/data/angel_pool.py), which
    owns gating, retry, relogin and cross-account failover -- so these tests
    inject at that seam instead of patching a per-instance SDK client.
    """
    pool = AngelAccountPool(
        [{
            "name": "test", "api_key": "k", "client_id": "c",
            "password": "p", "totp_secret": "s",
        }],
        cooldown_seconds=0,
    )

    class _FakeSmart:
        def getMarketData(self, mode, exchangeTokens):
            return reply

    acct = pool._accounts[0]
    acct._login_sync = lambda: _FakeSmart()
    acct.gate._min_interval = 0.0
    return pool


async def test_market_data_raises_when_still_rate_limited(monkeypatch):
    """A persistent AB1021 must surface as an exception so the caller skips its
    cycle, rather than being read downstream as an empty result set."""
    async def _no_sleep(*args, **kwargs):
        return None

    monkeypatch.setattr(asyncio, "sleep", _no_sleep)
    src = AngelOneDataSource.__new__(AngelOneDataSource)
    src._pool = _pool_with(
        {"status": False, "errorcode": "AB1021", "message": "Too many requests"}
    )

    with pytest.raises(RuntimeError, match="rate-limited"):
        await src._market_data(mode="FULL", exchange_tokens={"NSE": ["1"]})


async def test_market_data_returns_normal_payload():
    src = AngelOneDataSource.__new__(AngelOneDataSource)
    src._pool = _pool_with({"status": True, "data": {"fetched": []}})

    md = await src._market_data(mode="FULL", exchange_tokens={"NSE": ["1"]})
    assert md["status"] is True


# ---------------------------------------------------------------------------
# P6 — engine timestamps must be IST-aware
# ---------------------------------------------------------------------------


def test_mpi_updated_at_is_ist_aware():
    r = compute_mpi(
        nifty_pct=0.5,
        banknifty_pct=0.6,
        finnifty_pct=0.4,
        midcap_pct=0.5,
        advancing=10,
        declining=5,
        positive_sector_count=20,
        total_sector_count=40,
        sector_strengths=[50.0, 60.0],
        oi_buildup_counts={"BULLISH": 5, "BEARISH": 2},
        above_vwap_pct=55.0,
        index_volume_ratio=1.2,
        vix=12.0,
        fii_net_cr=None,
        dii_net_cr=None,
        completed_hour_count=2,
        orb_breakout_count=1,
        bos_count=1,
        choch_count=1,
        pct_hhhl=50.0,
        roc_pct=0.8,
        atr_expansion_ratio=1.5,
        failed_breakouts=0,
        inside_bar_count=0,
        range_pct=1.5,
        total_traded_value_cr=1200.0,
        avg_market_depth_score=60.0,
        total_stocks=100,
    )
    assert r.updated_at.tzinfo is not None
    assert r.updated_at.utcoffset() == timedelta(hours=5, minutes=30)


def test_dmpe_updated_at_is_ist_aware():
    r = evaluate_stock_dmpe(
        symbol="SYM",
        sector="INFRA",
        is_nifty=True,
        is_liquid=False,
        nifty_expected_move=0.5,
        beta=1.0,
        sector_strength=0.5,
        current_pct_change=0.5,
        ltp=100.0,
        vwap=None,
        above_vwap=True,
        vwap_distance_pct=0.1,
        vwap_score=50.0,
        rs_score=50.0,
        rs_ratio=1.0,
        volume_ratio=1.0,
        atr_pct=2.0,
        remaining_atr_pct=1.0,
        structure="bullish",
        structure_score=50.0,
        oi_type="BULLISH",
        liquidity_score=50.0,
        momentum_score=50.0,
        mpi_score=60.0,
    )
    assert r.updated_at.tzinfo is not None
    assert r.updated_at.utcoffset() == timedelta(hours=5, minutes=30)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
