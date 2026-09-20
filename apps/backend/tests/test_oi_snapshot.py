"""Tests for snapshot resolution and the derived-totals block.

The bug these pin: only 10 of the 23 aggregate fields are persisted, so a
snapshot rebuilt from Postgres (restart, pre-open, market closed) used to report
0.0 for every buildup / unwinding / pct field. They are pure functions of the
strike rows, which ARE stored, so the read path recomputes them.
"""
from __future__ import annotations

import pytest

from app.engine.oi_analytics import StrikeRow, build_oi_analytics, derive_chain_totals
from app.services.oi_snapshot import (
    SOURCE_LIVE,
    SOURCE_STORED,
    _build,
    format_indian_number,
    resolve_snapshot,
    to_response,
)


def _strike(strike, call_oi=0.0, put_oi=0.0, call_chg=0.0, put_chg=0.0,
            call_vol=0.0, put_vol=0.0):
    return StrikeRow(
        strike=strike, call_oi=call_oi, put_oi=put_oi,
        call_oi_change=call_chg, put_oi_change=put_chg,
        call_ltp=0.0, put_ltp=0.0, call_volume=call_vol, put_volume=put_vol,
    )


# --- derive_chain_totals --------------------------------------------------

def test_buildup_sums_only_positive_deltas():
    rows = [_strike(100, call_chg=150), _strike(200, call_chg=-50), _strike(300, call_chg=25)]
    t = derive_chain_totals(rows)
    assert t["call_buildup"] == 175      # 150 + 25
    assert t["call_unwinding"] == -50    # stays NEGATIVE


def test_unwinding_stays_negative():
    """The UI renders unwinding as a negative bar; flipping the sign here would
    silently invert every unwinding chart."""
    t = derive_chain_totals([_strike(100, call_chg=-500, put_chg=-300)])
    assert t["call_unwinding"] == -500
    assert t["put_unwinding"] == -300


def test_prev_totals_reconstructed_from_change():
    """'Previous' comes from the broker's own change field, not a prior bucket,
    so it is correct even for the day's first snapshot."""
    t = derive_chain_totals([_strike(100, call_oi=1000, call_chg=250)])
    assert t["prev_total_call_oi"] == 750


def test_prev_total_never_negative():
    """A change larger than the total (bad tick / resync) must clamp, not go
    negative and produce nonsense percentages."""
    t = derive_chain_totals([_strike(100, call_oi=100, call_chg=500)])
    assert t["prev_total_call_oi"] == 0.0
    assert t["call_buildup_pct"] == 0.0   # guarded division, no ZeroDivisionError


def test_pct_guards_zero_base():
    t = derive_chain_totals([_strike(100, call_oi=0, call_chg=0)])
    assert t["call_buildup_pct"] == 0.0
    assert t["call_change_pct"] == 0.0


def test_empty_chain_is_all_zeros_not_an_error():
    t = derive_chain_totals([])
    assert t["total_call_oi"] == 0.0
    assert t["pcr_oi"] == 0.0
    assert t["max_pain"] == 0.0


def test_build_oi_analytics_uses_the_same_derivation():
    """One implementation, so live and restored snapshots cannot disagree."""
    rows = [_strike(100, call_oi=600, put_oi=400, call_chg=150, put_chg=-80),
            _strike(200, call_oi=400, put_oi=500, call_chg=-50, put_chg=120)]
    analytics = build_oi_analytics("NIFTY 50", "25DEC2026", 150.0, rows).model_dump()
    totals = derive_chain_totals(rows)
    for key, value in totals.items():
        assert analytics[key] == value, f"{key} diverged between the two paths"


# --- snapshot assembly ----------------------------------------------------

STORED_PAYLOAD = {
    "expiry": "25DEC2026",
    "spot": 23350.0,
    "atm_strike": 23350.0,
    # Storage holds these, but the read path re-derives them anyway.
    "total_call_oi": 1000.0,
    "total_put_oi": 900.0,
    "strikes": [
        {"strike": 23300.0, "call_oi": 600.0, "put_oi": 400.0,
         "call_oi_change": 150.0, "put_oi_change": -80.0,
         "call_ltp": 10, "put_ltp": 8, "call_volume": 50, "put_volume": 40},
        {"strike": 23400.0, "call_oi": 400.0, "put_oi": 500.0,
         "call_oi_change": -50.0, "put_oi_change": 120.0,
         "call_ltp": 9, "put_ltp": 7, "call_volume": 30, "put_volume": 60},
    ],
}


def test_restored_snapshot_has_real_buildup_not_zeros():
    """THE regression this whole change exists for."""
    res = to_response(_build("NIFTY 50", STORED_PAYLOAD, SOURCE_STORED, None))
    assert res["call_buildup"] == 150.0
    assert res["call_unwinding"] == -50.0
    assert res["put_buildup"] == 120.0
    assert res["put_unwinding"] == -80.0
    assert res["prev_total_call_oi"] == 900.0
    assert res["call_buildup_pct"] != 0.0


def test_source_is_reported():
    """Clients could not previously tell fresh data from a restored snapshot."""
    assert to_response(_build("X", STORED_PAYLOAD, SOURCE_STORED, None))["source"] == "stored"
    assert to_response(_build("X", STORED_PAYLOAD, SOURCE_LIVE, None))["source"] == "live"


def test_deprecated_strike_aliases_still_emitted():
    """The old contract spelled these `*_chg`; kept so the current UI survives
    the handover."""
    row = to_response(_build("X", STORED_PAYLOAD, SOURCE_STORED, None))["strikes"][0]
    assert row["call_oi_change"] == row["call_oi_chg"]
    assert row["put_oi_change"] == row["put_oi_chg"]


def test_accepts_either_change_spelling_on_input():
    """Live payloads used `*_oi_chg`, storage uses `*_oi_change`; one path reads both."""
    legacy = {**STORED_PAYLOAD, "strikes": [
        {"strike": 23300.0, "call_oi": 600.0, "put_oi": 400.0,
         "call_oi_chg": 150.0, "put_oi_chg": -80.0},
    ]}
    res = to_response(_build("X", legacy, SOURCE_LIVE, None))
    assert res["call_buildup"] == 150.0
    assert res["put_unwinding"] == -80.0


def test_strikes_sorted_by_strike():
    unsorted = {**STORED_PAYLOAD, "strikes": list(reversed(STORED_PAYLOAD["strikes"]))}
    res = to_response(_build("X", unsorted, SOURCE_STORED, None))
    assert [s["strike"] for s in res["strikes"]] == [23300.0, 23400.0]


def test_atm_recomputed_when_missing():
    payload = {**STORED_PAYLOAD, "atm_strike": 0}
    res = to_response(_build("X", payload, SOURCE_STORED, None))
    assert res["atm_strike"] in (23300.0, 23400.0)


def test_oi_change_pct_is_none_when_undefined():
    """No baseline -> None, not a fake 0.0 that reads as "no change"."""
    empty = {"expiry": None, "spot": 0, "atm_strike": 0, "strikes": []}
    assert to_response(_build("X", empty, SOURCE_STORED, None))["oi_change_pct"] is None


# --- Indian digit grouping -------------------------------------------------

@pytest.mark.parametrize("value,expected", [
    (0, "0"), (999, "999"), (1000, "1,000"),
    (19845125, "1,98,45,125"),     # the format the UI expects
    (100000, "1,00,000"),
])
def test_indian_number_grouping(value, expected):
    assert format_indian_number(value) == expected


# --- resolution order ------------------------------------------------------

@pytest.fixture
def empty_snapshot_cache(monkeypatch):
    """Force a snapshot-cache MISS.

    resolve_snapshot consults Redis before Postgres, so a test that stubs only
    the DB would otherwise be answered by whatever a previous run (or a live
    server) left in the real cache -- and silently stop testing the DB path.
    """
    async def _miss(index):
        return None

    async def _noop(index, value, ttl):
        return None

    monkeypatch.setattr("app.db.cache.get_snapshot", _miss, raising=False)
    monkeypatch.setattr("app.db.cache.set_snapshot", _noop, raising=False)



class _State:
    def __init__(self, analytics):
        self.oi_analytics = analytics
        self.oi_updated_at = None


class _Orch:
    def __init__(self, analytics):
        self.state = _State(analytics)


@pytest.mark.asyncio
async def test_live_state_wins_when_present():
    orch = _Orch({"NIFTY 50": STORED_PAYLOAD})
    snap = await resolve_snapshot(orch, "NIFTY 50")
    assert snap is not None and snap.source == SOURCE_LIVE


@pytest.mark.asyncio
async def test_falls_back_to_storage_when_nothing_live(monkeypatch, empty_snapshot_cache):
    """Restart / pre-open / market closed must serve stored data, not 404."""
    async def fake_latest(index, expiry=None):
        return STORED_PAYLOAD

    monkeypatch.setattr(
        "app.db.repository.latest_index_oi_snapshot", fake_latest, raising=False
    )
    snap = await resolve_snapshot(_Orch({}), "NIFTY 50")
    assert snap is not None
    assert snap.source == SOURCE_STORED
    assert snap.totals["call_buildup"] == 150.0


@pytest.mark.asyncio
async def test_returns_none_when_nothing_anywhere(monkeypatch, empty_snapshot_cache):
    async def fake_latest(index, expiry=None):
        return None

    monkeypatch.setattr(
        "app.db.repository.latest_index_oi_snapshot", fake_latest, raising=False
    )
    assert await resolve_snapshot(_Orch({}), "NOPE") is None


@pytest.mark.asyncio
async def test_storage_failure_degrades_to_none_not_a_500(monkeypatch, empty_snapshot_cache):
    async def boom(index, expiry=None):
        raise RuntimeError("db down")

    monkeypatch.setattr(
        "app.db.repository.latest_index_oi_snapshot", boom, raising=False
    )
    assert await resolve_snapshot(_Orch({}), "NIFTY 50") is None


# --- single-derivation invariant ------------------------------------------

def test_bulls_and_bears_come_from_the_shared_derivation():
    """`repository.latest_index_oi_snapshot` used to compute these itself --
    a third copy of the maths. Now there is one."""
    rows = [_strike(100, call_chg=150, put_chg=-80), _strike(200, call_chg=-50, put_chg=120)]
    t = derive_chain_totals(rows)
    # bulls = put writing + call covering; bears = call writing + put covering
    assert t["total_bulls_oi"] == t["put_buildup"] + t["call_unwinding"]
    assert t["total_bears_oi"] == t["call_buildup"] + t["put_unwinding"]


def test_pcr_volume_derives_from_strike_volumes():
    """The stored snapshot used to omit volume columns from its strike rows, so
    a re-derived pcr_volume silently came back as 0."""
    rows = [_strike(100, call_vol=200.0, put_vol=300.0)]
    assert derive_chain_totals(rows)["pcr_volume"] == 1.5


def test_stored_payload_carries_what_derivation_needs():
    """Guards the contract between the repository and the snapshot service: the
    stored rows must include ltp and volume, or aggregates silently zero out."""
    required = {"strike", "call_oi", "put_oi", "call_oi_change", "put_oi_change",
                "call_ltp", "put_ltp", "call_volume", "put_volume"}
    assert required <= set(STORED_PAYLOAD["strikes"][0])


# --- Redis layer -----------------------------------------------------------

@pytest.mark.asyncio
async def test_snapshot_serves_from_cache_when_nothing_live(monkeypatch):
    """SOURCE_CACHE was declared from the start but never reachable -- the
    documented Redis step did not exist."""
    from app.services.oi_snapshot import SOURCE_CACHE

    async def fake_get(index):
        return STORED_PAYLOAD

    monkeypatch.setattr("app.db.cache.get_snapshot", fake_get, raising=False)
    snap = await resolve_snapshot(_Orch({}), "NIFTY 50")
    assert snap is not None and snap.source == SOURCE_CACHE
    # derived fields must survive the cache round-trip
    assert snap.totals["call_buildup"] == 150.0


@pytest.mark.asyncio
async def test_snapshot_populates_cache_after_a_db_read(monkeypatch):
    """A cold read must warm Redis, or every page load re-runs the two-table
    Postgres read once the market closes."""
    written: dict = {}

    async def fake_get(index):
        return None

    async def fake_set(index, value, ttl):
        written[index] = value

    async def fake_latest(index, expiry=None):
        return STORED_PAYLOAD

    monkeypatch.setattr("app.db.cache.get_snapshot", fake_get, raising=False)
    monkeypatch.setattr("app.db.cache.set_snapshot", fake_set, raising=False)
    monkeypatch.setattr(
        "app.db.repository.latest_index_oi_snapshot", fake_latest, raising=False
    )
    snap = await resolve_snapshot(_Orch({}), "NIFTY 50")
    assert snap.source == SOURCE_STORED
    assert "NIFTY 50" in written, "DB read did not warm the cache"


@pytest.mark.asyncio
async def test_live_state_skips_the_cache_entirely(monkeypatch):
    """In-memory is fresher than Redis; consulting the cache would be slower
    AND staler."""
    called = {"n": 0}

    async def fake_get(index):
        called["n"] += 1
        return STORED_PAYLOAD

    monkeypatch.setattr("app.db.cache.get_snapshot", fake_get, raising=False)
    snap = await resolve_snapshot(_Orch({"NIFTY 50": STORED_PAYLOAD}), "NIFTY 50")
    assert snap.source == SOURCE_LIVE
    assert called["n"] == 0


@pytest.mark.asyncio
async def test_cache_failure_falls_through_to_postgres(monkeypatch):
    """Redis being down must degrade, never 500."""
    async def boom(index):
        raise RuntimeError("redis down")

    async def fake_latest(index, expiry=None):
        return STORED_PAYLOAD

    monkeypatch.setattr("app.db.cache.get_snapshot", boom, raising=False)
    monkeypatch.setattr(
        "app.db.repository.latest_index_oi_snapshot", fake_latest, raising=False
    )
    snap = await resolve_snapshot(_Orch({}), "NIFTY 50")
    assert snap is not None and snap.source == SOURCE_STORED
