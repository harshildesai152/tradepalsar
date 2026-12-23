"""Multi-account, multi-connection planning for Angel's SmartWebSocketV2 feed.

WHY THIS EXISTS
---------------
REST (getMarketData / getCandleData) is throttled per account; the WebSocket is
not -- ticks are pushed, so there is no per-second / per-minute / per-hour cap.
Its only limits are structural:

  * 3 concurrent connections per client code,
  * 1000 subscribed (token, mode) pairs per connection,
  * a subscribe frame must stay under 64 KB (Angel closes with code 1009).

The feed used to open ONE connection on the primary account, so everything past
1000 tokens (most index option chains, index spots, futures OI) was polled over
REST and that polling is what kept hitting AB1021. This module turns the
configured accounts into `accounts x connections_per_account` slots of
`tokens_per_connection` each and packs the subscriptions into them.

Everything here is pure / thread-safe and has no SDK import, so it is unit
testable without smartapi-python installed.
"""
from __future__ import annotations

import logging
import select
import struct
import threading
import time
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# SmartWebSocketV2 subscription modes.
MODE_LTP = 1
MODE_QUOTE = 2
MODE_SNAP = 3

# SmartWebSocketV2 exchange types.
EXCH_NSE_CM = 1
EXCH_NSE_FO = 2
EXCH_BSE_CM = 3
EXCH_BSE_FO = 4

EXCHANGE_TYPE = {"NSE": EXCH_NSE_CM, "NFO": EXCH_NSE_FO, "BSE": EXCH_BSE_CM, "BFO": EXCH_BSE_FO}


@dataclass
class SubGroup:
    """One logical block of subscriptions, in priority order.

    `whole=True` means the group is only worth subscribing complete (an option
    chain stored partially would look like a real chain with missing strikes),
    so it is skipped entirely when the remaining capacity cannot hold it.
    """
    name: str
    mode: int
    exchange_type: int
    tokens: list[str]
    whole: bool = False
    # Wants a connection of its own (see plan_ws_shards). Only honoured for the
    # leading groups, i.e. the highest-priority ones.
    isolated: bool = False


@dataclass
class WsPlan:
    # shards[i] = list of (mode, exchange_type, tokens) for connection slot i.
    shards: list[list[tuple[int, int, list[str]]]] = field(default_factory=list)
    included: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return sum(len(t) for shard in self.shards for _m, _e, t in shard)


def plan_ws_shards(groups: list[SubGroup], slots: int, per_conn: int) -> WsPlan:
    """Pack `groups` (priority order) into at most `slots` connections.

    Deterministic for the same input, so every connection thread can recompute
    the plan on (re)connect and take its own shard without coordination.
    A (token, mode, exchange) pair is never subscribed twice.

    Leading ``isolated`` groups (the stock price ticks) get connection 0 to
    themselves whenever the rest still fits on the others. A socket is one FIFO:
    with 500 option contracts sharing it, every stock tick waited behind them,
    and on 2026-12-23 that queue was over five minutes long. When there is no
    room to isolate, the packing is exactly what it was before.
    """
    plan = WsPlan()
    if slots <= 0 or per_conn <= 0:
        plan.skipped = [g.name for g in groups if g.tokens]
        return plan

    capacity = slots * per_conn
    used = 0
    seen: set[tuple[int, int, str]] = set()
    flat: list[tuple[int, int, str]] = []
    head = 0                # tokens of the leading isolated groups
    leading = True
    for g in groups:
        fresh = []
        in_group: set[tuple[int, int, str]] = set()
        for t in g.tokens:
            key = (g.mode, g.exchange_type, str(t))
            if key not in seen and key not in in_group:
                in_group.add(key)
                fresh.append(key)
        if not fresh:
            continue
        room = capacity - used
        if g.whole and len(fresh) > room:
            plan.skipped.append(g.name)
            continue
        take = fresh[:room]
        if len(take) < len(fresh):
            plan.skipped.append(f"{g.name} (partial: {len(take)}/{len(fresh)})")
        if not take:
            continue
        seen.update(take)
        flat.extend(take)
        used += len(take)
        leading = leading and g.isolated
        if leading:
            head += len(take)
        if len(take) == len(fresh):
            plan.included.append(g.name)

    # Slice the flat list into connections, then regroup each connection's
    # slice by (mode, exchange) for the subscribe payload.
    isolate = 0 < head < min(len(flat), per_conn + 1) and len(flat) - head <= (slots - 1) * per_conn
    parts = [flat[:head]] if isolate else []
    parts += [flat[i:i + per_conn] for i in range(head if isolate else 0, len(flat), per_conn)]
    for part in parts:
        grouped: dict[tuple[int, int], list[str]] = {}
        for mode, exch, tok in part:
            grouped.setdefault((mode, exch), []).append(tok)
        plan.shards.append([(m, e, toks) for (m, e), toks in grouped.items()])
    return plan


def ws_shard_for_slot(slot: int, total_slots: int, refused: set[int] | frozenset[int]) -> int | None:
    """Which shard a connection slot carries, given the slots Angel is refusing.

    Shards are packed in priority order (stock prices first), so shard 0 must
    always ride a connection that actually works. Refused slots are taken out
    and the remaining slots, in order, carry shards 0, 1, 2 ... A refused slot
    (or one outside the range) carries nothing.

    Example: 6 slots, primary slots 0 and 2 refused -> slot 1 carries shard 0,
    slot 3 shard 1, slot 4 shard 2, slot 5 shard 3.
    """
    if slot in refused or not 0 <= slot < total_slots:
        return None
    return sum(1 for s in range(slot) if s not in refused)


def subscribe_frames(
    shard: list[tuple[int, int, list[str]]], chunk: int
) -> list[tuple[int, list[dict]]]:
    """Split one connection's shard into subscribe calls: [(mode, token_list)].

    Each call carries at most `chunk` tokens so no frame nears Angel's 64 KB cap.
    """
    chunk = max(1, chunk)
    frames: list[tuple[int, list[dict]]] = []
    by_mode: dict[int, list[tuple[int, str]]] = {}
    for mode, exch, toks in shard:
        by_mode.setdefault(mode, []).extend((exch, t) for t in toks)
    for mode, pairs in by_mode.items():
        for i in range(0, len(pairs), chunk):
            payload: dict[int, list[str]] = {}
            for exch, t in pairs[i:i + chunk]:
                payload.setdefault(exch, []).append(t)
            frames.append((mode, [{"exchangeType": e, "tokens": ts} for e, ts in payload.items()]))
    return frames


# --- fast packet decoding -----------------------------------------------------
#
# The SDK decodes a 379-byte SNAP_QUOTE packet with ~45 separate struct.unpack
# calls (every depth level included) and builds the token one chr() at a time.
# Nothing in this app reads the depth, so one unpack of the leading fields gives
# the same values ~15x cheaper. All integers little-endian, prices in paise.
_BASE = struct.Struct("<BB25sqqq")                    # 51 bytes, every mode
_QUOTE = struct.Struct("<BB25sqqqqqqddqqqq")          # 123 bytes, modes 2 and 3
_SNAP = struct.Struct("<BB25sqqqqqqddqqqqqqq")        # 147 bytes, mode 3

_BASE_KEYS = ("subscription_mode", "exchange_type", "token", "sequence_number",
              "exchange_timestamp", "last_traded_price")
_QUOTE_KEYS = _BASE_KEYS + (
    "last_traded_quantity", "average_traded_price", "volume_trade_for_the_day",
    "total_buy_quantity", "total_sell_quantity", "open_price_of_the_day",
    "high_price_of_the_day", "low_price_of_the_day", "closed_price")
_SNAP_KEYS = _QUOTE_KEYS + (
    "last_traded_timestamp", "open_interest", "open_interest_change_percentage")


def packet_key(data: bytes) -> tuple[int, bytes]:
    """(exchange type, raw token) of a packet, without decoding the rest."""
    return data[1], data[2:27].split(b"\0", 1)[0]


def parse_packet(data: bytes) -> dict | None:
    """Decode one Angel packet to the SDK's field names; None if it is not one.

    Same values as SmartWebSocketV2._parse_binary_data for every field listed in
    ``_SNAP_KEYS``; depth, circuit limits and 52-week prices are left out.
    """
    if len(data) < _BASE.size:
        return None
    mode = data[0]
    if mode == MODE_SNAP and len(data) >= _SNAP.size:
        out = dict(zip(_SNAP_KEYS, _SNAP.unpack_from(data)))
    elif mode == MODE_QUOTE and len(data) >= _QUOTE.size:
        out = dict(zip(_QUOTE_KEYS, _QUOTE.unpack_from(data)))
    elif mode == MODE_LTP:
        out = dict(zip(_BASE_KEYS, _BASE.unpack_from(data)))
    else:
        return None
    out["token"] = out["token"].split(b"\0", 1)[0].decode("ascii", "replace")
    return out


def split_frames(buf: bytes) -> tuple[list[bytes], int]:
    """Payloads of the complete binary frames at the start of ``buf``.

    Returns (payloads, bytes consumed). Stops at an incomplete frame, and at any
    frame that is not a plain unfragmented server data frame (ping, close,
    masked ...), which is left for websocket-client to deal with. Text and pong
    frames -- answers to our heartbeat, which nobody reads -- are skipped.
    """
    out: list[bytes] = []
    i, n = 0, len(buf)
    while n - i >= 2:
        b0, size = buf[i], buf[i + 1]
        if b0 not in (0x82, 0x81, 0x8A) or size == 127 or size > 127:
            break
        start = i + 2
        if size == 126:
            if n - i < 4:
                break
            size = (buf[i + 2] << 8) | buf[i + 3]
            start = i + 4
        end = start + size
        if end > n:
            break
        if b0 == 0x82:
            out.append(buf[start:end])
        i = end
    return out, i


def read_waiting_packets(wsapp, handle, limit: int = 4000) -> int:
    """Read everything already waiting on the socket and pass on each packet.

    websocket-client makes one select() and three reads per frame. Each of those
    gives up Python's interpreter lock, and on a CPU-limited instance getting it
    back from a busy thread can take tens of milliseconds, so a socket could not
    keep up with even a few hundred small packets a second. Called from inside
    its data callback, this takes whole blocks instead. A partial frame, or one
    split_frames does not take, goes back into the library's own buffer.
    """
    core = getattr(wsapp, "sock", None)
    sock = getattr(core, "sock", None)
    if sock is None:
        return 0
    fb = core.frame_buffer
    pending = getattr(sock, "pending", lambda: 0)
    done = 0
    rest = b"".join(fb.recv_buffer)
    fb.recv_buffer = []
    try:
        while done < limit:
            packets, used = split_frames(rest)
            rest = rest[used:]
            for p in packets:
                handle(p)
            done += len(packets)
            if len(rest) >= 2 and rest[0] not in (0x82, 0x81, 0x8A):
                break                       # ping / close: the library's turn
            if not pending() and not select.select([sock], [], [], 0)[0]:
                break                       # nothing more has arrived
            block = sock.recv(65536)
            if not block:
                break                       # closed; the library will notice
            rest += block
    finally:
        if rest:
            fb.recv_buffer = [rest]
    return done


class LatestPackets:
    """Newest undecoded packet per (exchange, token), for the caches that only
    ever want the latest value (option chains, stock-futures OI).

    An option contract can send several packets between two reads of its cache;
    decoding each of them bought nothing and used up the CPU the stock ticks
    needed. ``put`` is a dict write; ``take`` hands over everything pending.
    Nothing is lost: the last packet of a contract is always the one kept.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pending: dict[tuple[int, bytes], bytes] = {}

    def put(self, key: tuple[int, bytes], data: bytes) -> None:
        with self._lock:
            self._pending[key] = data

    def take(self) -> list[bytes]:
        with self._lock:
            pending, self._pending = self._pending, {}
        return list(pending.values())


class WsAccountSession:
    """One Angel login shared by every WS connection of that account.

    Three sockets dropping together (network blip, midnight logout) must not
    trigger three logins: a re-login within `reuse_seconds` of the previous one
    returns the same tokens. Logins across ALL accounts are spaced by
    `_LOGIN_SPACING` because loginByPassword is capped at 1/s.
    """

    _LOGIN_SPACING = 1.5
    _login_gate = threading.Lock()
    _last_login_at = 0.0

    def __init__(self, account: dict[str, str], reuse_seconds: float = 60.0) -> None:
        self.account = account
        self.name = account.get("name", "account")
        self.reuse_seconds = reuse_seconds
        self._lock = threading.Lock()
        self.auth_token: str | None = None
        self.feed_token: str | None = None
        self.smart = None
        self.logged_in_at = 0.0

    @property
    def api_key(self) -> str:
        return self.account["api_key"]

    @property
    def client_id(self) -> str:
        return self.account["client_id"]

    def tokens(self, force: bool = False) -> tuple[str, str]:
        """(auth_token, feed_token), logging in if needed."""
        with self._lock:
            fresh = self.auth_token and (time.monotonic() - self.logged_in_at) < self.reuse_seconds
            if self.auth_token and (fresh or not force):
                return self.auth_token, self.feed_token  # type: ignore[return-value]
            self._login()
            return self.auth_token, self.feed_token  # type: ignore[return-value]

    def _login(self) -> None:
        import pyotp
        from SmartApi import SmartConnect  # type: ignore

        cls = WsAccountSession
        with cls._login_gate:
            wait = cls._LOGIN_SPACING - (time.monotonic() - cls._last_login_at)
            if wait > 0:
                time.sleep(wait)
            try:
                smart = SmartConnect(api_key=self.account["api_key"])
                totp = pyotp.TOTP(self.account["totp_secret"]).now()
                data = smart.generateSession(self.account["client_id"], self.account["password"], totp)
            finally:
                cls._last_login_at = time.monotonic()
        if not data or not data.get("status"):
            raise RuntimeError(f"Angel WS login failed ({self.name}): {(data or {}).get('message')}")
        self.smart = smart
        self.auth_token = data["data"]["jwtToken"]
        self.feed_token = smart.getfeedToken()
        self.logged_in_at = time.monotonic()
        logger.info("Angel WS session established for %s (%s)", self.name, self.account["client_id"])


def make_ws(ws_cls, auth_token: str, api_key: str, client_id: str, feed_token: str):
    """Build a SmartWebSocketV2 that never reconnects on its own.

    Two SDK behaviours (smartapi-python 1.4.x) were opening "ghost" sockets and
    exhausting Angel's 3-sockets-per-account limit ("HTTP 429 Invalid Request.
    Connection Limit Exceeded"):

    1. Built-in retry: on any error `_on_error` sleeps, then calls `connect()`
       again on the SAME object -- a second socket our supervisor doesn't know
       about, while the supervisor also reconnects (2 sockets per slot).
    2. `_on_close(self, wsapp)` takes one argument but websocket-client calls it
       with (ws, status_code, msg). The TypeError is routed to `on_error`, so
       EVERY close -- Angel's, a rebalance, a probe -- triggered (1).

    Our per-slot supervisor owns all reconnects, so the SDK retry is disabled
    and `_on_close` gets a signature that accepts the extra arguments.
    """
    try:
        ws = ws_cls(auth_token, api_key, client_id, feed_token, max_retry_attempt=0)
    except TypeError:  # older SDK without retry kwargs
        ws = ws_cls(auth_token, api_key, client_id, feed_token)
    for attr in ("MAX_RETRY_ATTEMPT", "max_retry_attempt"):
        if hasattr(ws, attr):
            setattr(ws, attr, 0)

    def _on_close(wsapp, *_args):
        cb = getattr(ws, "on_close", None)
        if callable(cb):
            try:
                cb(wsapp)
            except Exception:  # pragma: no cover - user callback
                logger.exception("WS on_close callback failed")

    # connect() reads self._on_close when it builds the WebSocketApp, so an
    # instance attribute set here wins over the SDK's broken method.
    ws._on_close = _on_close
    return ws
