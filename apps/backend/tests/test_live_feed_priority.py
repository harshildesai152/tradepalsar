"""Stock ticks must be processed the moment they arrive.

2026-12-23: a 10:21 breakdown reached the Sector Scope board at 10:29. The CPU
was at its limit all session decoding ~4,000 option/futures contracts in arrival
order, so the stock ticks a breakout is judged on waited minutes in that queue.
"""
import struct
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from app.core.timeframes import IST
from app.data.angel_one import AngelOneDataSource
from app.data.angel_ws import (
    EXCH_NSE_CM, EXCH_NSE_FO, MODE_QUOTE, MODE_SNAP, SubGroup, make_ws, packet_key,
    parse_packet, plan_ws_shards, read_waiting_packets, split_frames,
)
from app.engine.aggregator import SymbolCandleBook, _ist_time
from app.engine.breakout_filter import BreakoutEntry
from app.engine.orchestrator import Orchestrator
from app.models.domain import Candle


def packet(mode, exch, token, ltp, *, oi=7, ts=None, seq=1):
    ts = ts or int(time.time() * 1000)
    head = struct.pack("<BB25sqqq", mode, exch, str(token).encode(), seq, ts, ltp)
    quote = struct.pack("<qqqddqqqq", 5, ltp - 1, 900, 11.5, 12.5, ltp - 3, ltp + 4, ltp - 5, ltp - 2)
    snap = struct.pack("<qqq", ts // 1000, oi, 4611686018427387904)
    depth = b"".join(struct.pack("<HqqH", i // 5, 10, ltp, 2) for i in range(10))
    rest = struct.pack("<qqqq", ltp * 2, 1, ltp * 3, 1)
    return {1: head, 2: head + quote, 3: head + quote + snap + depth + rest}[mode]


@pytest.mark.parametrize("mode", [1, 2, 3])
def test_fast_decoder_returns_the_sdks_values(mode):
    sdk = pytest.importorskip("SmartApi.smartWebSocketV2").SmartWebSocketV2("a", "b", "c", "d")
    raw = packet(mode, EXCH_NSE_FO, 43210, 125770)
    mine, theirs = parse_packet(raw), sdk._parse_binary_data(raw)
    assert mine["token"] == "43210"
    assert mine == {k: theirs[k] for k in mine}
    assert packet_key(raw) == (EXCH_NSE_FO, b"43210")


def test_garbage_is_not_a_tick():
    assert parse_packet(b"") is None
    assert parse_packet(b"\x03" * 60) is None


@pytest.fixture
def src(monkeypatch):
    s = AngelOneDataSource()
    s.settings = s.settings.model_copy(update={"use_futures_prices": False})
    s._instruments = [SimpleNamespace(symbol="ADANIENSOL", token="10217", fut_token="555")]
    s._token_symbol, s._fut_token_symbol = {"10217": "ADANIENSOL"}, {"555": "ADANIENSOL"}
    s._set_priority_keys()
    s.seen = []
    monkeypatch.setattr(s, "_on_tick", lambda ticks: s.seen.extend(
        (t["token"], t["last_traded_price"]) for t in ticks))
    return s


def test_a_stock_tick_never_waits_behind_option_packets(src):
    for i in range(500):
        src._on_packet(packet(MODE_SNAP, EXCH_NSE_FO, 60000 + i, 100))
    src._on_packet(packet(MODE_SNAP, EXCH_NSE_CM, 10217, 125770))
    assert src.seen == [("10217", 125770)]


def test_every_stock_tick_is_kept_and_in_order(src):
    for p in (100, 90, 110):
        src._on_packet(packet(MODE_SNAP, EXCH_NSE_CM, 10217, p))
    assert [p for _t, p in src.seen] == [100, 90, 110]


def test_other_contracts_keep_their_newest_value(src):
    for p in (100, 90, 110):
        src._on_packet(packet(MODE_SNAP, EXCH_NSE_FO, 60001, p))
    src._on_packet(packet(MODE_SNAP, EXCH_NSE_FO, 555, 42))    # stock future: OI only
    assert src.seen == []
    assert src._drain_latest() == 2
    assert sorted(src.seen) == [("555", 42), ("60001", 110)]
    assert src._drain_latest() == 0


def test_same_token_number_on_another_exchange_is_not_the_stock(src):
    src._on_packet(packet(MODE_SNAP, EXCH_NSE_FO, 10217, 1))
    assert src.seen == []


def test_a_bad_packet_never_raises(src, monkeypatch):
    monkeypatch.setattr(src, "_on_tick", lambda _t: 1 / 0)
    src._on_packet(packet(MODE_SNAP, EXCH_NSE_CM, 10217, 1))
    src._on_packet(b"\x00")


def test_raw_hook_wins_over_the_sdks_decoder():
    cls = pytest.importorskip("SmartApi.smartWebSocketV2").SmartWebSocketV2
    ws = make_ws(cls, "a", "b", "c", "d")
    got = []
    ws._on_data = lambda _ws, data, kind, _c: got.append(data) if kind == 2 else None
    ws._on_data(None, b"x", 2, True)      # what connect() passes to websocket-client
    ws._on_data(None, "pong", 1, True)
    assert got == [b"x"]


def frame(payload, b0=0x82):
    n = len(payload)
    return bytes([b0, n]) + payload if n < 126 else bytes([b0, 126]) + struct.pack(">H", n) + payload


def test_split_frames_keeps_a_partial_frame_for_later():
    a, b = b"a" * 379, b"b" * 51
    buf = frame(a) + frame(b"pong", 0x81) + frame(b) + frame(a)[:200]
    got, used = split_frames(buf)
    assert got == [a, b] and buf[used:] == frame(a)[:200]
    assert split_frames(b"\x82") == ([], 0) and split_frames(b"") == ([], 0)


@pytest.mark.parametrize("b0", [0x89, 0x88, 0x02, 0x00])    # ping, close, fragments
def test_split_frames_leaves_control_and_fragments_to_the_library(b0):
    buf = frame(b"x") + frame(b"y", b0) + frame(b"z")
    got, used = split_frames(buf)
    assert got == [b"x"] and buf[used:] == frame(b"y", b0) + frame(b"z")


def _wsapp(sock, buffered=()):
    return SimpleNamespace(sock=SimpleNamespace(
        sock=sock, frame_buffer=SimpleNamespace(recv_buffer=list(buffered))))


def test_one_read_takes_everything_waiting_then_returns():
    import socket
    ours, angel = socket.socketpair()
    pkts = [packet(MODE_SNAP, EXCH_NSE_CM, 1000 + i, 5) for i in range(100)]
    stream = b"".join(frame(p) for p in pkts)
    app = _wsapp(ours, [stream[:1], stream[1:250]])     # half a frame already buffered
    angel.sendall(stream[250:-10])
    got = []
    assert read_waiting_packets(app, got.append) == 99 and got == pkts[:99]
    assert b"".join(app.sock.frame_buffer.recv_buffer) == frame(pkts[99])[:-10]
    angel.sendall(stream[-10:])
    assert read_waiting_packets(app, got.append) == 1 and got == pkts
    assert app.sock.frame_buffer.recv_buffer == []
    angel.close()
    assert read_waiting_packets(app, got.append) == 0
    ours.close()
    assert read_waiting_packets(SimpleNamespace(sock=None), got.append) == 0


def _groups(options):
    return [
        SubGroup("stocks", MODE_SNAP, EXCH_NSE_CM, [f"s{i}" for i in range(209)], isolated=True),
        SubGroup("indices", MODE_QUOTE, EXCH_NSE_CM, [f"i{i}" for i in range(30)], isolated=True),
        SubGroup("fut", MODE_SNAP, EXCH_NSE_FO, [f"f{i}" for i in range(209)]),
        SubGroup("opt", MODE_SNAP, EXCH_NSE_FO, [f"o{i}" for i in range(options)], whole=True),
    ]


def test_stock_prices_get_a_connection_of_their_own():
    plan = plan_ws_shards(_groups(3654), slots=6, per_conn=950)     # the 2026-12-23 load
    toks = [[t for _m, _e, ts in shard for t in ts] for shard in plan.shards]
    assert len(toks[0]) == 239 and all(t[0] in "si" for t in toks[0])
    assert plan.total == 4102 and not plan.skipped and max(map(len, toks)) <= 950
    assert len(toks) <= 6


def test_nothing_is_dropped_to_make_room_for_isolation():
    plan = plan_ws_shards(_groups(1400), slots=2, per_conn=950)
    assert plan.total == 209 + 30 + 209 + 1400 and not plan.skipped
    assert len(plan.shards) == 2


async def _never(*_a, **_k):
    raise AssertionError("asked Angel for an impossible window")


def test_a_window_that_has_not_opened_is_not_fetched_or_queued(src, monkeypatch):
    import asyncio
    monkeypatch.setattr(src._general_pool, "execute", _never)
    day = IST.localize(datetime(2026, 12, 23, 9, 15))
    assert asyncio.run(src.fetch_historical_candles(day, day.replace(hour=8, minute=17))) == 0
    assert src.failed_candle_fetches == []


def test_minutes_after_matches_the_full_walk():
    from datetime import time as dtime
    book = SymbolCandleBook("X")
    for day in (22, 23):
        t0 = IST.localize(datetime(2026, 12, day, 9, 15))
        for i in range(120):
            s = t0 + timedelta(minutes=i)
            book.add_minute(Candle(symbol="X", start=s, end=s + timedelta(minutes=1),
                                   open=1, high=1, low=1, close=i, volume=0))
    for t in (dtime(9, 0), dtime(10, 15), dtime(11, 14), dtime(12, 0)):
        full = [c for c in book._current_day_minutes() if _ist_time(c.end) > t]
        assert book.minutes_after(t) == full
    assert book.minutes_after(dtime(10, 15))[0].start.day == 23


def test_quick_scan_reports_only_a_change(monkeypatch):
    from app.engine import orchestrator as mod
    now = datetime.now(IST)
    e = BreakoutEntry(symbol="ADANIENSOL", sector="POWER", one_hour_sp=15, one_hour_high=2,
                      one_hour_low=1, breakout_price=1, breakout_time=now, current_price=1,
                      direction="BREAKDOWN")
    found = [[], [e], [e], []]
    monkeypatch.setattr(mod, "build_breakout_filter", lambda *_a, **_k: found.pop(0))
    o = Orchestrator()
    o.run_breakout_filter()
    pushed = o.state.updated_at
    assert o.run_breakout_quick() is True and o.state.updated_at > pushed
    pushed = o.state.updated_at
    assert o.run_breakout_quick() is False and o.state.updated_at == pushed
    assert o.run_breakout_quick() is True      # withdrawn break leaves the board too
