"""End-to-end: feed the replay day through the orchestrator and assert the
full pipeline produces coherent results across all four parts.
"""
import pytest

from app.core.config import get_settings
from app.data.replay import ReplayDataSource
from app.engine.orchestrator import Orchestrator
from app.models.domain import MarketDirection


@pytest.fixture
async def loaded_orchestrator(monkeypatch):
    monkeypatch.setattr(get_settings(), "replay_mode", True)
    source = ReplayDataSource("data/replay_sample.json")
    orch = Orchestrator()
    orch.set_instruments(await source.load_instruments())
    async for candle in source.stream_minute_candles():
        # The replay file holds the broker's own recorded OHLC, so ingest it as
        # authoritative. It matters for Part 3: the breakout scan only judges a
        # stock whose 09:15-10:15 zone came from an exact source, because a
        # zone folded from tick-sampled candles understates the high and
        # invents breakouts.
        orch.ingest_minute(candle, source="backfill")
    orch.update_market_data(
        await source.index_pct_changes(),
        await source.snapshot_pct_changes(),
    )
    return orch


async def test_full_pipeline_runs(loaded_orchestrator):
    orch = loaded_orchestrator
    orch.run_sector_scope()
    orch.run_sp(finalized=False)
    orch.run_sp(finalized=True)
    orch.run_breakout_filter()
    orch.run_cz()

    # Part 1: indices net positive -> bullish.
    assert orch.state.market_direction is MarketDirection.BULLISH
    assert any(s.sector == "IT" for s in orch.state.sector_strength)

    # Part 2: SP view has the IT sector ranked and an overall top-30.
    assert "IT" in orch.state.sp_view["sectors"]
    it_ranked = orch.state.sp_view["sectors"]["IT"]
    assert it_ranked[0].rank == 1
    assert orch.state.sp_finalized is True

    # Part 3: at least one breakout was detected (zones broken at 10:22).
    assert len(orch.state.breakout_filter) >= 1
    # Ranks are contiguous from 1.
    ranks = [e.rank for e in orch.state.breakout_filter]
    assert ranks == list(range(1, len(ranks) + 1))

    # Part 4: TATACONSUMER formed CZ1 and broke out.
    assert "TATACONSUMER" in orch.state.cz_events
    cz = orch.state.cz_events["TATACONSUMER"]
    assert cz[0].cz_number == 1
    assert cz[0].base_high == 1109


async def test_sp_rank_lock_then_final(loaded_orchestrator):
    """5M (initial) and 1H (final) rankings can differ -- both are produced."""
    orch = loaded_orchestrator
    orch.run_sector_scope()

    orch.run_sp(finalized=False)
    initial_tf = orch.state.sp_view["active_timeframe"]

    orch.run_sp(finalized=True)
    final_tf = orch.state.sp_view["active_timeframe"]

    assert initial_tf == "5M"
    assert final_tf == "1H"
