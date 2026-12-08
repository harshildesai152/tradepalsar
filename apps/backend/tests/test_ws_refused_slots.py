"""When Angel refuses some WebSocket connections ("Connection Limit Exceeded"
because the account's 3 sockets are in use elsewhere), the feed must move the
most important data -- the stock price shard -- onto a connection that works.

Seen live on 2026-12-07: the primary account accepted only 1 of 3 sockets, the
stock prices sat on a refused slot and 09:15-09:23 ran on the REST fallback.
"""

from __future__ import annotations

import sys
import threading
import time
import types
from types import SimpleNamespace

from app.data.angel_ws import ws_shard_for_slot


# --- the pure mapping -------------------------------------------------------

def test_no_refusals_keeps_slot_order():
    assert [ws_shard_for_slot(s, 6, set()) for s in range(6)] == [0, 1, 2, 3, 4, 5]


def test_refused_slots_carry_nothing_and_shard0_moves_to_first_working_slot():
    refused = {0, 2}  # primary account: only slot 1 accepted
    assert [ws_shard_for_slot(s, 6, refused) for s in range(6)] == [None, 0, None, 1, 2, 3]


def test_out_of_range_slot_carries_nothing():
    assert ws_shard_for_slot(6, 6, set()) is None and ws_shard_for_slot(-1, 6, set()) is None


# --- the live loop against a fake Angel that enforces a socket limit --------

class _FakeAngel:
    """Accepts at most `limits[client_id]` open sockets per account."""

    def __init__(self, limits: dict[str, int]):
        self.limits = limits
        self.open: dict[str, int] = {k: 0 for k in limits}
        self.lock = threading.Lock()
        self.live: dict[int, set] = {}   # id(ws) -> tokens subscribed on an OPEN socket


def _install_fake_smartapi(angel: _FakeAngel):
    class FakeWS:
        def __init__(self, auth, api_key, client_id, feed):
            self.client_id = client_id
            self._closed = threading.Event()
            self.on_open = self.on_data = self.on_error = self.on_close = None

        def connect(self):
            with angel.lock:
                if angel.open[self.client_id] >= angel.limits[self.client_id]:
                    return  # handshake refused: on_open never fires
                angel.open[self.client_id] += 1
            angel.live[id(self)] = set()
            try:
                self.on_open(self)
                self._closed.wait(5)
            finally:
                angel.live.pop(id(self), None)
                with angel.lock:
                    angel.open[self.client_id] -= 1

        def subscribe(self, correlation_id, mode, token_list):
            for part in token_list:
                angel.live.setdefault(id(self), set()).update(part["tokens"])

        def close_connection(self):
            self._closed.set()

    mod = types.ModuleType("SmartApi.smartWebSocketV2")
    mod.SmartWebSocketV2 = FakeWS
    sys.modules.setdefault("SmartApi", types.ModuleType("SmartApi"))
    sys.modules["SmartApi.smartWebSocketV2"] = mod


def _source(n_stocks: int = 214):
    from app.data.angel_one import AngelOneDataSource

    src = object.__new__(AngelOneDataSource)
    src.settings = SimpleNamespace(
        angel_ws_connections_per_account=3, angel_ws_tokens_per_connection=100,
        angel_ws_subscribe_chunk=250, use_futures_prices=False,
        angel_ws_indices=False, angel_ws_futures_oi=True,
    )
    src._instruments = [SimpleNamespace(token=f"s{i}", fut_token=f"f{i}") for i in range(n_stocks)]
    src._opt_token_map = {}
    src._ws_clients = {}
    src._ws_stop = False
    src._ws_gen = 1
    src._ws_last_plan_log = None
    src._ws_refused = set()
    src._ws_refused_lock = threading.Lock()
    src._ws = None
    src._on_tick = lambda ticks: None
    src.WS_REFUSED_PROBE_SECONDS = 0.3
    src.WS_SETTLE_SECONDS = 1.0
    src._ws_open_slots = set()
    src._ws_last_rebalance = 0.0

    def sess(name, cid):
        return SimpleNamespace(name=name, api_key="k", client_id=cid, tokens=lambda force=False: ("a", "f"))

    src._ws_sessions = [sess("primary", "P"), sess("secondary", "S")]
    return src


def test_stock_prices_move_to_a_working_connection_when_primary_is_limited(monkeypatch):
    angel = _FakeAngel({"P": 1, "S": 3})  # primary: 2 of its 3 sockets used elsewhere
    _install_fake_smartapi(angel)
    real_sleep = time.sleep
    monkeypatch.setattr(time, "sleep", lambda s: real_sleep(min(s, 0.3) / 10))

    src = _source()
    # 214 stocks + 214 futures = 428 tokens, 100 per socket -> 5 shards on 6 slots
    threads = [threading.Thread(target=src._run_ws_slot, args=(k, src._ws_sessions[k // 3], 1), daemon=True) for k in range(6)]
    for t in threads:
        t.start()

    stocks = {f"s{i}" for i in range(214)}
    deadline = time.monotonic() + 8
    covered = set()
    while time.monotonic() < deadline:
        covered = set().union(*angel.live.values()) if angel.live else set()
        if stocks <= covered and len(src._ws_refused) == 2:
            break
        real_sleep(0.05)
    # stable: no more swapping / re-planning once settled (probes keep failing
    # because the primary account really has no spare socket)
    last_replan = src._ws_last_rebalance
    real_sleep(3.0)
    stable = src._ws_last_rebalance == last_replan
    covered_after = set().union(*angel.live.values()) if angel.live else set()
    src._ws_stop = True
    for ws in list(src._ws_clients.values()):
        ws.close_connection()

    assert stable, "feed kept re-planning after it had settled"
    assert stocks <= covered_after

    # the two primary slots Angel refused were detected ...
    assert len(src._ws_refused) == 2 and src._ws_refused <= {0, 1, 2}
    # ... and every stock price token is live on a socket Angel accepted
    assert stocks <= covered
    # never more open sockets than Angel allows
    assert angel.open["P"] <= 1 and angel.open["S"] <= 3


def test_refused_slots_rejoin_when_the_account_frees_its_sockets(monkeypatch):
    angel = _FakeAngel({"P": 1, "S": 3})
    _install_fake_smartapi(angel)
    real_sleep = time.sleep
    monkeypatch.setattr(time, "sleep", lambda s: real_sleep(min(s, 0.3) / 10))

    src = _source()
    for k in range(6):
        threading.Thread(target=src._run_ws_slot, args=(k, src._ws_sessions[k // 3], 1), daemon=True).start()

    deadline = time.monotonic() + 8
    while time.monotonic() < deadline and len(src._ws_refused) < 2:
        real_sleep(0.05)
    assert len(src._ws_refused) == 2

    angel.limits["P"] = 3  # e.g. the laptop holding 2 primary sockets was closed
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and src._ws_refused:
        real_sleep(0.05)
    src._ws_stop = True
    for ws in list(src._ws_clients.values()):
        ws.close_connection()
    assert src._ws_refused == set()


def test_close_ws_closes_every_socket_and_stops_reconnecting():
    src = _source()
    closed = []

    class _Sock:
        def __init__(self, k):
            self.k = k

        def close_connection(self):
            closed.append(self.k)

    src._ws_clients = {0: _Sock(0), 3: _Sock(3), 4: _Sock(4)}
    src._ws_open_slots = {0, 3, 4}
    src._ws_threads_started = True
    assert src.close_ws() == 3
    assert sorted(closed) == [0, 3, 4]
    assert src._ws_stop is True and src._ws_clients == {} and src._ws_open_slots == set()
    assert src.close_ws() == 0  # second call is a no-op
