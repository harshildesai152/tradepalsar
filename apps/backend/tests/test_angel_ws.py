"""Unit tests for the multi-account WebSocket planner (app/data/angel_ws.py)."""
from __future__ import annotations

from app.data.angel_ws import (
    EXCH_BSE_FO,
    EXCH_NSE_CM,
    EXCH_NSE_FO,
    MODE_QUOTE,
    MODE_SNAP,
    SubGroup,
    plan_ws_shards,
    subscribe_frames,
)


def _toks(prefix: str, n: int) -> list[str]:
    return [f"{prefix}{i}" for i in range(n)]


def test_everything_fits_across_two_accounts():
    groups = [
        SubGroup("stocks", MODE_SNAP, EXCH_NSE_CM, _toks("s", 210)),
        SubGroup("indices", MODE_QUOTE, EXCH_NSE_CM, _toks("i", 60)),
        SubGroup("fut", MODE_SNAP, EXCH_NSE_FO, _toks("f", 210)),
        SubGroup("options:NIFTY", MODE_SNAP, EXCH_NSE_FO, _toks("n", 900), whole=True),
        SubGroup("options:SENSEX", MODE_SNAP, EXCH_BSE_FO, _toks("x", 800), whole=True),
    ]
    plan = plan_ws_shards(groups, slots=6, per_conn=950)
    assert plan.skipped == []
    assert plan.total == 210 + 60 + 210 + 900 + 800
    assert len(plan.shards) == 3  # 2180 tokens / 950 per connection
    for shard in plan.shards:
        assert sum(len(t) for _m, _e, t in shard) <= 950


def test_whole_chain_skipped_when_it_does_not_fit():
    groups = [
        SubGroup("stocks", MODE_SNAP, EXCH_NSE_CM, _toks("s", 900)),
        SubGroup("options:BIG", MODE_SNAP, EXCH_NSE_FO, _toks("b", 200), whole=True),
        SubGroup("options:SMALL", MODE_SNAP, EXCH_NSE_FO, _toks("m", 50), whole=True),
    ]
    plan = plan_ws_shards(groups, slots=1, per_conn=1000)
    assert "options:BIG" in plan.skipped
    assert "options:SMALL" in plan.included
    assert plan.total == 950


def test_same_token_different_mode_counts_twice_but_duplicates_once():
    groups = [
        SubGroup("a", MODE_SNAP, EXCH_NSE_CM, ["1", "2", "2"]),
        SubGroup("b", MODE_QUOTE, EXCH_NSE_CM, ["1"]),
        SubGroup("c", MODE_SNAP, EXCH_NSE_CM, ["1"]),  # exact duplicate of a/1
    ]
    plan = plan_ws_shards(groups, slots=1, per_conn=10)
    assert plan.total == 3


def test_no_slots_means_nothing_planned():
    plan = plan_ws_shards([SubGroup("a", MODE_SNAP, EXCH_NSE_CM, ["1"])], slots=0, per_conn=950)
    assert plan.shards == [] and plan.skipped == ["a"]


def test_plan_is_deterministic():
    groups = [
        SubGroup("stocks", MODE_SNAP, EXCH_NSE_CM, _toks("s", 500)),
        SubGroup("opt", MODE_SNAP, EXCH_NSE_FO, _toks("o", 700), whole=True),
    ]
    a = plan_ws_shards(groups, 4, 300)
    b = plan_ws_shards(groups, 4, 300)
    assert a.shards == b.shards


def test_subscribe_frames_chunking_and_modes():
    shard = [
        (MODE_SNAP, EXCH_NSE_CM, _toks("s", 300)),
        (MODE_SNAP, EXCH_NSE_FO, _toks("f", 100)),
        (MODE_QUOTE, EXCH_NSE_CM, _toks("i", 40)),
    ]
    frames = subscribe_frames(shard, chunk=250)
    snap = [f for f in frames if f[0] == MODE_SNAP]
    quote = [f for f in frames if f[0] == MODE_QUOTE]
    assert len(snap) == 2 and len(quote) == 1
    for _mode, token_list in frames:
        assert sum(len(x["tokens"]) for x in token_list) <= 250
    # Every token is subscribed exactly once.
    all_tokens = [t for _m, tl in frames for x in tl for t in x["tokens"]]
    assert len(all_tokens) == len(set(all_tokens)) == 440


class _FakeSdkWs:
    """Mimics smartapi-python 1.4.x SmartWebSocketV2's retry + close bugs."""

    def __init__(self, auth, api_key, client, feed, max_retry_attempt=1):
        self.MAX_RETRY_ATTEMPT = max_retry_attempt
        self.connects = 0

    def _on_close(self, wsapp):  # the SDK's one-argument signature
        self.on_close(wsapp)

    def _on_error(self, wsapp, error):
        if self.MAX_RETRY_ATTEMPT > 0:
            self.connect()  # hidden second socket

    def connect(self):
        self.connects += 1


def test_make_ws_disables_sdk_retry_and_fixes_on_close():
    from app.data.angel_ws import make_ws

    ws = make_ws(_FakeSdkWs, "a", "k", "c", "f")
    assert ws.MAX_RETRY_ATTEMPT == 0
    closed = []
    ws.on_close = lambda wsapp: closed.append(wsapp)
    # websocket-client calls on_close(ws, status_code, msg): must not raise.
    ws._on_close("app", 1000, "bye")
    assert closed == ["app"]
    ws._on_error("app", RuntimeError("x"))
    assert ws.connects == 0


def test_make_ws_old_sdk_without_retry_kwarg():
    from app.data.angel_ws import make_ws

    class Old(_FakeSdkWs):
        def __init__(self, auth, api_key, client, feed):
            super().__init__(auth, api_key, client, feed, max_retry_attempt=1)

    ws = make_ws(Old, "a", "k", "c", "f")
    assert ws.MAX_RETRY_ATTEMPT == 0
