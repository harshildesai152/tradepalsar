"""History body is serialized once per bucket and served gzipped."""
import asyncio
import gzip
import json

from app.services import oi_history


def _req():
    return oi_history.HistoryRequest(
        index="NIFTY 50", trade_date=None, from_time=None, to_time=None,
        include_strikes=True, expiries=["08DEC2026"], interval=3,
    )


def test_body_cached_and_shape_kept(monkeypatch):
    calls = []

    async def fake_load(app, orch, req, refresh=False):
        calls.append(1)
        return {"index": "NIFTY 50", "summary": [{"bucket": "x"}], "strikes": [], "bucket_cache": {}}

    monkeypatch.setattr(oi_history, "load_history", fake_load)
    oi_history._bodies.clear()
    a = asyncio.run(oi_history.load_history_gzip(None, None, _req()))
    b = asyncio.run(oi_history.load_history_gzip(None, None, _req()))
    assert a == b and len(calls) == 1  # second read = cache hit
    data = json.loads(gzip.decompress(a))
    assert data["synthesized"] is False and data["missing_expiries"] == []
    assert "bucket_cache" not in data


def test_empty_result_not_cached(monkeypatch):
    calls = []

    async def fake_load(app, orch, req, refresh=False):
        calls.append(1)
        return {"index": "NIFTY 50", "summary": [], "strikes": []}

    monkeypatch.setattr(oi_history, "load_history", fake_load)
    oi_history._bodies.clear()
    asyncio.run(oi_history.load_history_gzip(None, None, _req()))
    asyncio.run(oi_history.load_history_gzip(None, None, _req()))
    assert len(calls) == 2


def test_rewarm_rebuilds_recent_request_bypassing_cache(monkeypatch):
    seen = []

    async def fake_load(app, orch, req, refresh=False):
        seen.append(refresh)
        return {"index": req.index, "summary": [{"bucket": str(len(seen))}], "strikes": []}

    monkeypatch.setattr(oi_history, "load_history", fake_load)
    oi_history._bodies.clear()
    oi_history._recent.clear()
    first = asyncio.run(oi_history.load_history_gzip(None, None, _req()))
    asyncio.run(oi_history._rewarm(None, None, {"BANK NIFTY"}))  # other index: untouched
    assert seen == [False]
    asyncio.run(oi_history._rewarm(None, None, {"NIFTY 50"}))
    assert seen == [False, True]
    after = asyncio.run(oi_history.load_history_gzip(None, None, _req()))
    assert after != first and len(seen) == 2  # user read hits the rebuilt body
