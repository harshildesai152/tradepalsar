"""Angel One SmartAPI data source.

Handles:
  - login via API key + client id + PIN + TOTP (pyotp),
  - instrument master download + sector/index mapping,
  - live tick subscription over SmartWebSocketV2, aggregated into 1-minute
    candles that are pushed to the engine.

The smartapi-python SDK is imported lazily so the app can run in REPLAY_MODE on
machines where it (or its native deps) is not installed.

NOTE: Angel One's instrument master does NOT carry sector tags. Sector and
index membership come from a local mapping file (data/sector_map.json), which
the user maintains for their F&O universe. `load_instruments` joins the two.
"""
from __future__ import annotations

import asyncio
import codecs
import json
import logging
import math
import re
import struct
import sys
import threading
import time
from collections.abc import AsyncIterator
from datetime import date, datetime, timedelta, timezone
from datetime import time as dtime
from functools import lru_cache

import httpx

from app.core.config import get_settings
from app.core.sector_map import UNASSIGNED, load_sector_map
from app.core.timeframes import IST, MARKET_CLOSE, MARKET_OPEN, holidays, is_trading_day
from app.data.angel_pool import AngelAccountPool, is_rate_limited
from app.data.angel_ws import (
    EXCH_BSE_CM,
    EXCH_NSE_CM,
    EXCH_NSE_FO,
    EXCHANGE_TYPE,
    MODE_QUOTE,
    MODE_SNAP,
    SubGroup,
    WsAccountSession,
    make_ws,
    LatestPackets,
    packet_key,
    parse_packet,
    read_waiting_packets,
    plan_ws_shards,
    subscribe_frames,
    ws_shard_for_slot,
)
from app.engine import sensex_oi
from app.models.domain import Candle, Instrument

logger = logging.getLogger(__name__)

# A stock's OI history: how often a contract that failed is asked again before the stock is given up.
_HISTORY_ROUNDS = 3

def _intern(value):
    """Share one copy of a repeated string. Angel's master repeats `exch_seg`,
    `instrumenttype`, `name`, `expiry`, `strike` and `lotsize` across tens of
    thousands of rows, and json.loads allocates a FRESH string for every one of
    them (it memoises keys, not values). Interning collapses those duplicates
    to a single object each."""
    return sys.intern(value) if type(value) is str else value


class _Scrip:
    """One row of Angel's scrip master, held compactly.

    The master is ~150k rows. Kept as the dicts json.loads produces, it costs
    roughly 150 MB of RAM for the whole trading day. On Render's 512 MiB
    instance that left almost no headroom: memory climbed to the cap within ~90
    minutes and the instance was OOM-killed mid-session, which stopped the
    stock-OI sweep from ever finishing a pass (17 Dec 2026).

    A __slots__ object carrying only the eight fields the codebase actually
    reads, with the repetitive ones interned, holds the same data in roughly a
    quarter of the memory. It is read exactly like the dict it replaces --
    `s.get("expiry")` and `s["token"]` both work -- so every existing call site
    is unchanged.
    """

    __slots__ = (
        "token", "symbol", "name", "expiry",
        "strike", "lotsize", "instrumenttype", "exch_seg",
    )

    def __init__(self, row: dict) -> None:
        # token and symbol are unique per row, so interning them would only add
        # lookups; the other six repeat heavily and are worth sharing.
        self.token = row.get("token")
        self.symbol = row.get("symbol")
        self.name = _intern(row.get("name"))
        self.expiry = _intern(row.get("expiry"))
        self.strike = _intern(row.get("strike"))
        self.lotsize = _intern(row.get("lotsize"))
        self.instrumenttype = _intern(row.get("instrumenttype"))
        self.exch_seg = _intern(row.get("exch_seg"))

    def get(self, key, default=None):
        return getattr(self, key, default) if key in _Scrip.__slots__ else default

    def __getitem__(self, key):
        if key not in _Scrip.__slots__:
            raise KeyError(key)
        return getattr(self, key)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Scrip {self.exch_seg}:{self.symbol} {self.instrumenttype}>"


class _ScripReader:
    """Turns Angel's contract file into `_Scrip` rows while it is still downloading.

    Parsed in one go, the file needs ~200 MB for a moment. That does not fit next to
    a running server on 512 MB: reading it again killed the server at 08:15 and 09:02
    (28 Dec 2026). Row by row, only the compact rows are ever held.
    """

    _BETWEEN_ROWS = re.compile(r"[\s,\[]*")
    _read_row = staticmethod(json.JSONDecoder().raw_decode)

    def __init__(self) -> None:
        self.rows: list[_Scrip] = []
        self._rest = ""     # the start of a row whose end is in the next piece
        self._decode = codecs.getincrementaldecoder("utf-8")().decode

    def feed(self, piece: bytes) -> None:
        text, at = self._rest + self._decode(piece), 0
        while True:
            at = self._BETWEEN_ROWS.match(text, at).end()
            try:
                row, at = self._read_row(text, at)
            except ValueError:
                break
            self.rows.append(_Scrip(row))
        self._rest = text[at:]
        if len(self._rest) > 100_000:      # a row has ~200 characters
            raise ValueError("Angel's contract file cannot be read")

    def finish(self) -> list[_Scrip]:
        if self._rest.strip() != "]" or not self.rows:
            raise ValueError("Angel's contract file is not complete")
        return self.rows


INSTRUMENT_MASTER_URL = (
    "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"
)


@lru_cache(maxsize=512)  # read per strike on every live-chain read, with the tick lock held
def _expiry_date(expiry: str):
    """'08DEC2026' -> date; unparseable sorts last and never counts as expired."""
    try:
        return datetime.strptime(expiry.upper(), "%d%b%Y").date()
    except (ValueError, AttributeError):
        return datetime.max.date()


def _oi_change_pct(raw) -> float | None:
    """Exchange OI change % from a SNAP_QUOTE tick, or None when unusable.

    The exchange sends it as an 8-byte double, but SmartWebSocketV2 unpacks
    bytes 139-147 as int64 ("q"), so the bits must be reinterpreted.
    """
    if raw is None:
        return None
    try:
        pct = struct.unpack("<d", struct.pack("<q", int(raw)))[0]
    except (struct.error, ValueError, OverflowError, TypeError):
        return None
    # <= -100 means prev OI is undefined; huge values are garbage packets.
    if not math.isfinite(pct) or pct <= -100.0 or abs(pct) > 1e6:
        return None
    # A subnormal means `raw` was really a plain integer, not double bits.
    if raw != 0 and abs(pct) < 1e-300:
        return None
    return pct


def _prev_oi_from_pct(oi: float, pct: float) -> float:
    """Previous-day close OI implied by current OI and the exchange's change %."""
    return oi * 100.0 / (100.0 + pct)


def _trade_time(tick: dict) -> datetime | None:
    """IST time of the tick's last trade; the packet time if it has none.

    SNAP_QUOTE carries ``last_traded_timestamp`` (epoch seconds; milliseconds
    accepted too). Every value in the packet's day open/high/low happened at or
    before that trade, so the packet describes the day candle AS OF that time.
    """
    for key, scale in (("last_traded_timestamp", None), ("exchange_timestamp", 1000.0)):
        raw = tick.get(key)
        try:
            v = float(raw)
        except (TypeError, ValueError):
            continue
        if v <= 0:
            continue
        div = scale or (1000.0 if v > 1e11 else 1.0)
        try:
            return datetime.fromtimestamp(v / div, tz=timezone.utc).astimezone(IST)
        except (OverflowError, OSError, ValueError):
            continue
    return None


def _holiday_trade(tick: dict) -> bool:
    """A trade of today although today is a listed holiday?"""
    at = _trade_time(tick) if tick.get("last_traded_timestamp") else None
    return at is not None and at.date() == datetime.now(IST).date() and at.date() in holidays()


class AngelOneDataSource:
    def __init__(self) -> None:
        self.settings = get_settings()
        self._smart = None          # SmartConnect client (for the WS feed/login)
        # ONE router for every Angel REST call (index OI, stock OI, quotes,
        # candles) over every configured account: each call goes to the
        # account with the most headroom for that endpoint, before any limit
        # is reached. `_oi_pool` / `_general_pool` are kept as aliases so the
        # call sites read as before; they are the same router.
        st = self.settings
        common = dict(
            cooldown_seconds=st.angel_account_cooldown_seconds,
            min_interval=st.angel_rest_min_interval_ms / 1000.0,
            max_per_min=st.angel_rest_max_per_min,
            max_per_hour=st.angel_rest_max_per_hour,
            endpoint_limits=st.angel_rest_endpoint_limits,
            soft_headroom=max(0.0, 1.0 - st.angel_rest_soft_threshold),
            reduced_seconds=st.angel_rest_reduced_seconds,
            access_denied_pause=st.angel_rest_access_denied_pause_seconds,
        )
        if st.angel_router_enabled:
            self._rest_pool = AngelAccountPool(st.angel_rest_accounts, name="Angel-REST", **common)
            self._oi_pool = self._rest_pool
            self._general_pool = self._rest_pool
            self._pools = [self._rest_pool]
        else:
            # Rollback switch (ANGEL_ROUTER_ENABLED=false): the previous split --
            # index OI on the primary account only, everything else on the rest.
            self._oi_pool = AngelAccountPool(st.angel_oi_account, name="Angel-OI", **common)
            self._general_pool = AngelAccountPool(st.angel_general_account, name="Angel-General", **common)
            self._rest_pool = self._general_pool
            self._pools = [self._oi_pool, self._general_pool]
        # (symbol, from, to, error) of candle fetches that failed; drained into
        # the persisted retry queue by the recovery worker in main.py.
        self.failed_candle_fetches: list[tuple] = []
        # (gap start, gap end) windows with no stock price ticks; see _on_tick.
        self.ws_gaps: list[tuple] = []
        # Stocks seen trading on a listed holiday: main.py then corrects the list.
        self.holiday_trades: set[str] = set()
        self._last_price_tick_at = None
        # Option / futures-OI packets waiting to be decoded; see _on_packet.
        self._latest_packets = LatestPackets()
        self._priority_keys: dict = {}   # (exchange, token) -> is it a stock price?
        # How late stock ticks are when we process them (now - exchange stamp).
        self._feed_lag = {"last": None, "max": 0.0, "stock": 0, "other": 0}
        self._ws = None             # SmartWebSocketV2 client
        # "INDEX:EXPIRY" -> trading day the prev_day_oi baseline closed on.
        self.prev_oi_date: dict[str, object] = {}
        self._feed_token: str | None = None
        self._auth_token: str | None = None
        self._instruments: list[Instrument] = []
        # token -> symbol, for routing ticks back to symbols.
        self._token_symbol: dict[str, str] = {}
        # futures token -> symbol, for routing OI data back to symbols.
        self._fut_token_symbol: dict[str, str] = {}
        # Cached option-contract chains per index (nearest expiry).
        self._opt_chains: dict[str, dict] | None = None
        self._stk_opt_chains: dict[str, dict] | None = None
        # Scrip master (~30MB JSON) cached per IST calendar day and shared by the
        # three call sites (load_instruments + the two option-index builders) so a
        # boot downloads it ONCE instead of 3x. A futures/option roll lands on a
        # new day -> cache miss -> fresh pull.
        self._scrip_cache: "tuple[object, list] | None" = None  # (date, list[_Scrip])
        self._scrip_no = 0                      # counts the contract files read so far
        self._stk_opt_no = 0                    # the file _stk_opt_chains was made from
        self._stk_opt_healed_at: float | None = None
        # stock option token -> (time, OI) of its newest quote, when it had no trade that day
        self._stk_opt_idle: dict[str, tuple[datetime, float]] = {}
        self._scrip_refused_at: float | None = None   # when Angel last refused the file
        self._scrip_lock = asyncio.Lock()
        self.contracts_missing = False                # running on the saved stock list, see use_saved_instruments
        # In-progress 1-minute aggregation: symbol -> (minute_start, o,h,l,c).
        # Written by the WS tick thread and by flush_stale_building on the event
        # loop, so every access is guarded by _building_lock.
        self._building: dict[str, dict] = {}
        self._building_lock = threading.Lock()
        self._candle_queue: asyncio.Queue[Candle] = asyncio.Queue()
        # The asyncio loop that owns the queue, captured when streaming starts.
        # The WebSocket runs on a background thread, so cross-thread puts must go
        # through loop.call_soon_threadsafe -- asyncio.Queue is not thread-safe.
        self._loop: asyncio.AbstractEventLoop | None = None
        self._index_pct: dict[str, float] = {}
        self._last_price: dict[str, float] = {}
        self._open_price: dict[str, float] = {}
        # Cumulative day-volume from the last tick per symbol. The exchange
        # sends running total-volume-for-the-day; per-minute volume is the
        # delta between the first and last tick of each minute.
        self._cum_vol: dict[str, float] = {}
        # Consecutive spike-guard rejections per symbol. After a few in a row the
        # "spike" is a real gap/repricing, not a bad tick, so we force-accept and
        # re-baseline -- otherwise a legit >20% move freezes the symbol all day.
        self._spike_rejects: dict[str, int] = {}
        # Set True to stop the supervised WS reconnect loop (clean shutdown).
        self._ws_stop = False
        # Per-option-token last WS snap-quote update time (IST). Used to detect
        # stale WS option data and fall back to REST for those tokens.
        self._opt_ws_last_update: dict[str, datetime] = {}
        # Per-stock-symbol last WS option-tick time (IST). Stock options only.
        self._stock_opt_ws_fresh: dict[str, datetime] = {}

        # Live option chain streaming & RAM cache (SmartWebSocketV2 SNAP_QUOTE)
        self._opt_token_map: dict[str, dict] = {}  # token -> {index, expiry, strike, type, exchange}
        self._sensex_oi = sensex_oi.QuoteOI()
        self._live_opt_chain_cache: dict[str, dict] = {}  # (index, expiry, strike) -> {strike, call_oi, put_oi, call_ltp, put_ltp, call_volume, put_volume}
        self._opt_cache_lock = threading.Lock()
        self._opt_first_tick: dict[tuple[str, str], datetime] = {}  # (index, expiry) -> first quote since start
        self._opt_complete: set[tuple[str, str]] = set()  # chains that have been complete once (logged)
        self._ws_started_at: float | None = None  # monotonic

        # --- multi-connection WS feed (see app/data/angel_ws.py) -------------
        # slot index -> live SmartWebSocketV2 client of that connection.
        self._ws_clients: dict[int, object] = {}
        self._ws_sessions: list[WsAccountSession] = []
        self._ws_threads_started = False
        # Slots whose connect keeps being refused (Angel's per-account socket
        # limit is already used elsewhere). Their data is re-planned onto the
        # working slots; a refused slot only probes now and then to rejoin.
        self._ws_refused: set[int] = set()
        self._ws_refused_lock = threading.Lock()
        self._ws_open_slots: set[int] = set()   # slots with an accepted, open socket
        self._ws_last_rebalance = 0.0            # monotonic time of the last re-plan
        self._ws_gen = 0  # bumped per start; stale slot threads exit
        self._ws_last_plan_log: tuple | None = None
        # Index spot quotes from the WS: name -> {ltp, open, high, low, close, as_of}.
        self._ws_index: dict[str, dict] = {}
        # Stock futures quotes/OI from the WS: symbol -> {ltp, close, oi, as_of}.
        self._ws_fut: dict[str, dict] = {}
        # Index futures (OI build-up page): streamed so the page's futures price
        # and previous close never wait on a throttled REST quote.
        # token -> {index, exchange, expiry}; filled with the option index.
        self._idx_fut_token_map: dict[str, dict] = {}
        # token -> {ltp, close, as_of}
        self._ws_idx_fut: dict[str, dict] = {}
        # token -> {"HH:MM" 3-min bucket start -> last price seen in it}, today only.
        self._ws_idx_fut_series: dict[str, dict[str, float]] = {}
        self._ws_idx_fut_day = None
        self._idx_fut_lock = threading.Lock()
        # (token, day) -> (fresh_until monotonic, {"HH:MM": close}) from REST candles,
        # and when a failed candle read may be retried. Keeps the page poll off
        # the REST budget: one candle read per contract per ~90s at most.
        self._fut_series_cache: dict[tuple, tuple[float, dict]] = {}
        self._fut_series_retry_at: dict[tuple, float] = {}
        # (token, day) -> previous closes from a REST quote (they do not change intraday).
        self._fut_close_cache: dict[tuple, dict] = {}
        # Stock price-token quotes from the WS: symbol -> {ltp, close, high, low, as_of}.
        self._ws_quote: dict[str, dict] = {}
        # Set by the app: receives (symbol, exchange_ts, ltp, day_open,
        # day_high, day_low) for every stock price tick (exact SP tracker).
        self.on_day_quote = None
        # Last REST answers, used to fill the few entries the WS has not sent
        # (e.g. an index Angel does not stream) between REST refreshes.
        self._rest_indices: tuple[float, dict] | None = None   # (monotonic, data)
        self._rest_oi: tuple[float, dict] | None = None
        from app.core.indices import INDICES as _INDICES
        # index spot token -> (WS exchange type, index name)
        self._index_by_token: dict[str, tuple[int, str]] = {
            str(m["token"]): (EXCHANGE_TYPE.get(m.get("exchange", "NSE"), EXCH_NSE_CM), name)
            for name, m in _INDICES.items()
        }

    # --- auth -----------------------------------------------------------------

    def _login(self) -> None:
        """Legacy single-account login (the live feed now logs in per account
        through angel_ws.WsAccountSession; kept for scripts/back-compat).

        This is deliberately NOT routed through the account pool. The pool
        exists to ration rate-limited REST calls; the feed is a single
        long-lived socket that needs its own session (sharing one with the REST
        client makes Angel invalidate whichever logged in first). It always uses
        the PRIMARY account -- the feed is one connection, so there is nothing
        to fail over.

        Every REST call goes through one of the two dedicated pools:
        _general_pool for non-OI workloads, _oi_pool for the 3-minute
        OI analytics pipeline. Zero cross-failover between them.
        """
        import pyotp
        from SmartApi import SmartConnect  # type: ignore

        from app.data.angel_log_redact import install as _redact_angel_logs
        from app.data.angel_http import install as _keep_connections

        _redact_angel_logs()  # SDK logs request headers (API key) on errors
        _keep_connections()

        s = self.settings
        if not all([s.angel_api_key, s.angel_client_id, s.angel_password, s.angel_totp_secret]):
            raise RuntimeError(
                "Angel One credentials missing. Set ANGEL_* in .env, "
                "or run with REPLAY_MODE=true."
            )
        self._smart = SmartConnect(api_key=s.angel_api_key)
        totp = pyotp.TOTP(s.angel_totp_secret).now()
        data = self._smart.generateSession(s.angel_client_id, s.angel_password, totp)
        if not data.get("status"):
            raise RuntimeError(f"Angel One login failed: {data.get('message')}")
        self._auth_token = data["data"]["jwtToken"]
        self._feed_token = self._smart.getfeedToken()
        logger.info("Angel One session established for %s", s.angel_client_id)

    async def _market_data(self, *, mode: str, exchange_tokens: dict) -> dict:
        """getMarketData routed through _general_pool (non-OI pool).

        OI-specific fetch_option_chain* calls bypass this method
        and go directly through _oi_pool. See fetch_option_chain
        and fetch_option_chain_multi.
        """
        return await self._general_pool.execute(
            "getMarketData",
            lambda c: c.getMarketData(mode=mode, exchangeTokens=exchange_tokens),
            # Two loops asking for the same tokens at once share one request.
            dedupe_key=(mode, tuple(sorted((k, tuple(v)) for k, v in exchange_tokens.items()))),
        )

    async def rest_budget_low(self, threshold: float = 40.0, priority: str = "LOW") -> bool:
        """True when neither Angel account pool has per-minute budget left.

        Heavy, non-critical per-minute sweeps call this and skip a cycle
        when True, leaving headroom for critical calls (option history,
        index board, WS-stall fallback). Checks both pools: low only if
        _general_pool AND _oi_pool are drained.
        """
        for pool in self._pools:
            if not await pool.budget_low(threshold, priority):
                return False
        return True

    def rest_snapshot(self) -> dict:
        """Per-account / per-endpoint REST load and health (no secrets)."""
        snaps = [p.snapshot() for p in self._pools]
        return {
            "router_enabled": len(self._pools) == 1,
            "pools": [s["pool"] for s in snaps],
            "accounts": [a for s in snaps for a in s["accounts"]],
        }

    def ws_health(self) -> dict:
        """WebSocket feed health for the ops view."""
        sig = self._ws_last_plan_log or ()
        last = self._last_price_tick_at
        return {
            "sockets_open": len(self._ws_clients),
            "slots_total": self._ws_total_slots() if self._ws_sessions else 0,
            "refused_slots": sorted(self._ws_refused_now()),
            "tokens_planned": sig[2] if len(sig) > 2 else None,
            "last_price_tick_age_s": round((datetime.now(IST) - last).total_seconds(), 1) if last else None,
            "gaps_waiting_recovery": len(self.ws_gaps),
            "stock_tick_lag_s": self._feed_lag["last"],
        }

    def drain_request_log(self) -> list[dict]:
        """Completed per-minute call aggregates from every pool."""
        return [r for p in self._pools for r in p.stats.drain_minutes()]

    WS_GAP_SECONDS = 90

    async def _execute_retry_once(self, pool, op: str, fn, retry_on_rate_limit: bool = False,
                                  max_wait: float = 45.0, priority: int | None = None,
                                  deadline: float | None = None):
        """pool.execute() with ONE extra attempt if Angel throttles the call.

        Without it a single AB1021 left that batch's strikes out of the bucket.
        The retry waits a jittered 0.5-2 s, lands on another account (the
        router cooled the throttled one) and is bounded by `max_wait` and by the
        caller's `deadline` (a time.monotonic() value, e.g. the bucket end), so
        a late answer can never be stamped onto the wrong bucket.
        """
        import random as _random
        import time as _time

        try:
            return await pool.execute(op, fn, retry_on_rate_limit=retry_on_rate_limit,
                                      priority=priority, deadline=deadline)
        except Exception as e:  # noqa: BLE001 -- only throttles are retried
            if not (is_rate_limited(e) or "rate-limited" in str(e)):
                raise
            pause = 0.5 + 1.5 * _random.random()
            budget = max_wait
            if deadline is not None:
                budget = min(budget, deadline - _time.monotonic() - pause)
            if budget <= 1.0:
                raise
            logger.info("%s throttled; one in-bucket retry on another account", op)
            await asyncio.sleep(pause)
            return await asyncio.wait_for(
                pool.execute(op, fn, retry_on_rate_limit=retry_on_rate_limit,
                             priority=priority, deadline=deadline),
                timeout=budget)

    async def wait_for_rest_budget(self, max_wait: float = 60.0, threshold: float = 40.0) -> None:
        """Wait (bounded) until the REST budget has headroom, then return.

        Replaces "budget low -> skip this cycle": a skipped OI/sectorial cycle
        is a missing data point, while a short wait only delays it. Returns
        after `max_wait` even if the budget is still low -- the pool's gate then
        queues the calls, it never drops them.
        """
        waited = 0.0
        while waited < max_wait and await self.rest_budget_low(threshold=threshold):
            await asyncio.sleep(2.0)
            waited += 2.0

    # --- instruments ----------------------------------------------------------

    # Several loops need the contract file. After a refusal none of them asks again for this long.
    SCRIP_RETRY_SECONDS = 300

    async def _get_scrip_master(self) -> list:
        """Angel's scrip master (~30MB JSON), cached per IST calendar day and
        shared by load_instruments and the option-index builders. One boot pulls
        it once, not three times; a new day (a futures/option roll lands on one)
        re-downloads. This is the single biggest outbound payload per boot.

        Rows come back as `_Scrip`, not dict -- same reads, a quarter of the
        RAM. See `_Scrip` for why that matters here.
        """
        async with self._scrip_lock:    # callers at the same moment share one download
            return await self._scrip_master_of_today()

    async def _scrip_master_of_today(self) -> list:
        today = datetime.now(IST).date()
        if self._scrip_cache is not None and self._scrip_cache[0] == today:
            return self._scrip_cache[1]
        refused = self._scrip_refused_at
        if refused is not None and time.monotonic() - refused < self.SCRIP_RETRY_SECONDS:
            raise RuntimeError("Angel refused its contract file a moment ago; not asking again yet")
        reader = _ScripReader()
        try:
            async with (httpx.AsyncClient(timeout=60) as client,
                        client.stream("GET", INSTRUMENT_MASTER_URL) as resp):
                resp.raise_for_status()
                async for piece in resp.aiter_bytes(65_536):
                    reader.feed(piece)
                    await asyncio.sleep(0)      # health checks and prices go on in between
            scrips = reader.finish()
        except (httpx.HTTPError, ValueError):
            self._scrip_refused_at = time.monotonic()
            raise
        self._scrip_refused_at = None
        self._scrip_cache = (today, scrips)
        self._scrip_no += 1
        logger.info("Scrip master: %d contracts loaded (compact).", len(scrips))
        return scrips

    async def load_instruments(self, fresh: bool = False) -> list[Instrument]:
        """Today's F&O stocks: Angel's contract file joined with the sector map.

        `fresh` downloads the file again: one fetched just after midnight is still
        yesterday's, and would hide a stock on its first F&O day.
        """
        sector_map = load_sector_map()
        if not sector_map:
            return []
        kept = self._scrip_cache
        if fresh:
            self._scrip_cache = None
        try:
            scrips = await self._get_scrip_master()
        except Exception:
            self._scrip_cache = kept      # yesterday's file is better than none
            raise

        # Build symbol -> token from the NSE equity segment.
        token_by_symbol: dict[str, str] = {}
        for scrip in scrips:
            if scrip.get("exch_seg") == "NSE" and scrip.get("symbol", "").endswith("-EQ"):
                base_symbol = scrip["symbol"][:-3]  # strip "-EQ"
                token_by_symbol[base_symbol] = scrip["token"]

        # Build symbol -> nearest-expiry FUTURES token (NFO FUTSTK) for OI.
        fut_by_symbol, self._fut_expiry = self._build_futures_map(scrips)
        sector_map = self._todays_fno(sector_map, scrips)

        # Build the token->symbol maps in LOCALS, then swap them in atomically at
        # the end. This method re-runs on an intraday futures roll; mutating the
        # live dicts in place left a window where the WS tick thread read a
        # half-rebuilt map and dropped ticks for not-yet-inserted tokens.
        instruments: list[Instrument] = []
        token_symbol: dict[str, str] = {}
        fut_token_symbol: dict[str, str] = {}
        for symbol, meta in sector_map.items():
            token = token_by_symbol.get(symbol)
            if token is None:
                logger.warning("No Angel token for %s; skipping.", symbol)
                continue
            fut_token = fut_by_symbol.get(symbol, "")
            inst = Instrument(
                symbol=symbol,
                token=token,
                fut_token=fut_token,
                name=meta.get("name", symbol),
                sector=meta["sector"],
                is_nifty=meta.get("is_nifty", False),
                is_liquid=meta.get("is_liquid", False),
            )
            instruments.append(inst)
            token_symbol[token] = symbol
            if fut_token:
                fut_token_symbol[fut_token] = symbol

        self._instruments = instruments
        self._token_symbol = token_symbol
        self._fut_token_symbol = fut_token_symbol
        self.contracts_missing = False
        logger.info("Loaded %d instruments (%d with futures tokens).",
                    len(instruments), len(self._fut_token_symbol))
        return instruments

    def use_saved_instruments(self, saved: list[Instrument]) -> list[Instrument]:
        """Run on the stock list kept in the database while Angel refuses its contract file.

        The pages then show the last session instead of nothing. Futures and option
        contracts are only in the file: the live feed waits for it (stream_minute_candles).
        """
        rows = load_sector_map()
        self._instruments = [
            i.model_copy(update={k: rows[i.symbol][k] for k in ("sector", "is_nifty", "is_liquid")})
            if i.symbol in rows else i for i in saved
        ]
        self._token_symbol = {i.token: i.symbol for i in self._instruments}
        self.contracts_missing = True
        logger.warning("Running on the %d saved stocks until Angel gives its contract file.", len(self._instruments))
        return self._instruments

    @staticmethod
    def _todays_fno(sector_map: dict[str, dict], scrips: list) -> dict[str, dict]:
        """The rows of `sector_map` whose stock has a futures contract today, plus new ones.

        The exchange adds and drops F&O stocks every few weeks, and the contract
        file is that list: a stock appears on its first F&O day and goes after its
        last contract has expired, with no edit here. A stock the map does not know
        is kept under the sector "NEW" until data/sector_map.json gives it one.
        """
        today = datetime.now(IST).date()
        live = {
            s.get("name") for s in scrips
            if s.get("exch_seg") == "NFO" and s.get("instrumenttype") == "FUTSTK"
            and "NSETEST" not in (s.get("name") or "")
            and _expiry_date(s.get("expiry") or "") >= today
        }
        gone = sorted(set(sector_map) - live)
        if len(gone) > 0.2 * len(sector_map):  # a cut-off or odd file must not empty the site
            logger.error("Contract file has only %d of our %d stocks; keeping the whole list.",
                         len(sector_map) - len(gone), len(sector_map))
            return sector_map
        new = sorted(live - set(sector_map))
        if gone or new:
            logger.warning("F&O list: %d stocks today. New, sector to be set: %s. Not in F&O today: %s.",
                           len(live), ", ".join(new) or "none", ", ".join(gone) or "none")
        out = {sym: row for sym, row in sector_map.items() if sym in live}
        for sym in new:
            out[sym] = {"name": sym, "sector": UNASSIGNED, "is_nifty": False, "is_liquid": True}
        return out

    @staticmethod
    def _build_futures_map(scrips: list[dict]) -> tuple[dict[str, str], "date | None"]:
        """symbol -> nearest-expiry FUTSTK token + the earliest expiry date seen."""
        from datetime import date, datetime

        def expiry_key(s: dict):
            raw = s.get("expiry", "")
            for fmt in ("%d%b%Y", "%d-%b-%Y", "%d%b%y"):
                try:
                    return datetime.strptime(raw.upper(), fmt)
                except ValueError:
                    continue
            return datetime.max  # unparseable -> sort last

        cand: dict[str, list] = {}
        for s in scrips:
            if s.get("exch_seg") == "NFO" and s.get("instrumenttype") == "FUTSTK":
                cand.setdefault(s.get("name", ""), []).append(s)
        out: dict[str, str] = {}
        nearest: datetime | None = None
        for name, lst in cand.items():
            lst.sort(key=expiry_key)
            out[name] = lst[0]["token"]
            exp = expiry_key(lst[0])
            if exp != datetime.max and (nearest is None or exp < nearest):
                nearest = exp
        return out, nearest.date() if nearest else None

    # --- Open Interest --------------------------------------------------------

    async def fetch_oi(self) -> dict[str, dict]:
        """Fetch current futures OI + price for every tracked stock.

        Returns symbol -> {ltp, price_change, price_change_pct, oi}. Uses
        getMarketData FULL in batches (Angel caps ~50 tokens/call).

        Routed through the account pool, whose REST sessions are separate from
        the WebSocket stream's. Sharing one client causes Angel to invalidate
        the first session when the second logs in, which hangs getMarketData.
        """
        if not self._instruments:
            await self.load_instruments()
        # Auto-roll: if the nearest futures expiry has passed, tokens are stale.
        # Re-load instruments (re-downloads scrip master) to pick up new-month tokens.
        from datetime import date as _date
        if getattr(self, "_fut_expiry", None) and _date.today() > self._fut_expiry:
            logger.info("Futures expiry %s rolled; refreshing instrument tokens.", self._fut_expiry)
            await self.load_instruments()
            if self._ws_threads_started:
                self.restart_ws()  # resubscribe the new month's futures

        fut_tokens = [i.fut_token for i in self._instruments if i.fut_token]

        # WS first: futures stream in SNAP_QUOTE mode (OI included), so the
        # 60s OI loop normally costs no REST. Missing symbols are filled from a
        # REST answer no older than _REST_FILL_SECONDS.
        ws = self._ws_futures_oi()
        rest = self._rest_oi
        rest_age = (time.monotonic() - rest[0]) if rest else None
        if fut_tokens and len(ws) >= self._WS_MIN_COVERAGE * len(fut_tokens) and (
            rest_age is not None and rest_age < self._REST_FILL_SECONDS or len(ws) >= len(fut_tokens)
        ):
            merged = dict(rest[1]) if rest else {}
            merged.update(ws)
            return merged

        result: dict[str, dict] = {}

        def _parse(md: dict) -> None:
            for d in ((md.get("data") or {}).get("fetched") or []):
                sym = self._fut_token_symbol.get(str(d.get("symbolToken")))
                if not sym:
                    continue
                result[sym] = {
                    "ltp": float(d.get("ltp", 0) or 0),
                    "price_change": float(d.get("netChange", 0) or 0),
                    "price_change_pct": float(d.get("percentChange", 0) or 0),
                    "oi": float(d.get("opnInterest", 0) or 0),
                }

        # Angel allows up to 50 tokens per FULL request.
        for i in range(0, len(fut_tokens), 50):
            md = await self._market_data(
                mode="FULL", exchange_tokens={"NFO": fut_tokens[i:i + 50]})
            _parse(md)
        if result:
            self._rest_oi = (time.monotonic(), dict(result))
        result.update(ws)
        return result

    def _ws_futures_oi(self) -> dict[str, dict]:
        """Fresh futures OI/price from the WS, in fetch_oi's shape."""
        out: dict[str, dict] = {}
        for sym, q in self._fresh(self._ws_fut).items():
            oi = q.get("oi", 0.0)
            if oi <= 0:
                continue
            ltp, close = q["ltp"], q.get("close", 0.0)
            chg = ltp - close if close > 0 else 0.0
            out[sym] = {
                "ltp": ltp,
                "price_change": round(chg, 2),
                "price_change_pct": round(chg / close * 100.0, 2) if close > 0 else 0.0,
                "oi": oi,
            }
        return out

    async def fetch_historical_candles(
        self,
        from_dt: datetime,
        to_dt: datetime,
        symbols: list[str] | None = None,
        on_candles=None,
        pace: float = 0.6,
    ) -> int:
        """Backfill 1-minute OHLC via getCandleData, memory-safe + rate-limited.

        Instead of returning one giant list (which can OOM the 512MB free tier
        for 210 stocks x a full session), this ingests each stock's candles via
        the `on_candles(list[Candle])` callback and then drops them. Paces calls
        (~3/sec) with backoff on Angel's "exceeding access rate" so the SDK's
        blocking client + WS thread don't get starved. Returns total candles.
        """
        if to_dt <= from_dt:
            # Asked before the window opened (an 08:17 boot asking for 09:15
            # onwards). Angel can only fail it, and each failure was queued for
            # recovery again, so ~200 impossible fetches circled all session and
            # kept every account throttled for the repairs that mattered.
            return 0
        if not self._instruments:
            await self.load_instruments()

        wanted = set(symbols) if symbols else None
        futures = self.settings.use_futures_prices
        insts = [
            i for i in self._instruments
            if (i.fut_token if futures else i.token)
            and (wanted is None or i.symbol in wanted)
        ]
        frm = from_dt.strftime("%Y-%m-%d %H:%M")
        to = to_dt.strftime("%Y-%m-%d %H:%M")

        async def _one(inst) -> list[Candle]:
            params = {
                "exchange": "NFO" if futures else "NSE",
                "symboltoken": inst.fut_token if futures else inst.token,
                "interval": "ONE_MINUTE", "fromdate": frm, "todate": to,
            }
            # Routes to _general_pool (candle backfill is not an OI workload).
            r = await self._general_pool.execute(
                "getCandleData", lambda c: c.getCandleData(params)
            )
            # A non-throttle failure still comes back as a well-formed dict
            # ({'status': False, ...}); raise so the caller counts it as a
            # skipped symbol instead of reading it as "no candles".
            if isinstance(r, dict) and r.get("status") is False:
                raise RuntimeError(
                    f"getCandleData failed: {r.get('errorcode')} "
                    f"{r.get('message')}"
                )
            rows = r.get("data") or []
            candles = []
            for ts, o, h, low, c, _vol in rows:
                start = datetime.fromisoformat(ts)
                # Angel returns naive IST strings ("2026-07-20 09:15:00"). The WS
                # feed produces pytz-aware datetimes; normalise here so add_minute's
                # bisect comparison never hits a naive-vs-aware TypeError.
                start = start.astimezone(IST) if start.tzinfo else IST.localize(start)
                candles.append(Candle(
                    symbol=inst.symbol, start=start,
                    end=start + timedelta(minutes=1),
                    open=float(o), high=float(h), low=float(low), close=float(c),
                    volume=float(_vol or 0),
                ))
            # The earliest backfill candle is the 09:15 day-open; use it to seed
            # _open_price so pct_change is correct immediately after a restart,
            # even before a Quote tick delivers open_price_of_the_day.
            if candles:
                self._open_price[inst.symbol] = candles[0].open
            return candles

        # Angel's historical-data endpoint has a low burst allowance and this
        # backfill competes with the OI/indices/analytics loops for the same
        # per-account budget. The pool spaces and retries every call, so this
        # loop only adds the LOWEST-PRIORITY yielding on top. It's a one-shot
        # background recovery task, not latency-sensitive, so completing
        # reliably beats finishing fast. `pace` adds a little extra per-symbol
        # spacing for the large full-universe sweep.
        total = 0
        skipped = 0
        for inst in insts:
            # Backfill is the lowest-priority REST consumer. Yield to the 30s
            # scheduler loops: when the budget is low, wait for it to refill
            # before spending a token here instead of draining the bucket and
            # forcing Angel's AB1021 rejections (was ~11/210 symbols skipped
            # mid-session). Bounded to ~30s so a persistently-busy budget still
            # lets the sweep make progress. Threshold 90 (half the per-minute
            # capacity) leaves generous headroom for the critical loops.
            for _ in range(15):
                if not await self.rest_budget_low(threshold=90.0):
                    break
                await asyncio.sleep(2.0)
            candles = None
            try:
                candles = await _one(inst)
                total += len(candles)
            except Exception as e:
                # The pool already retried, backed off, and tried every healthy
                # account. Rate-limit exhaustion is expected under load and is
                # summarised below -- count it silently instead of one warning
                # per symbol (~210 lines during a storm). Real failures warn.
                if not is_rate_limited(e):
                    logger.warning("backfill %s failed: %s", inst.symbol, e)
                skipped += 1
                # Candles stay available on Angel: queue the interval so the
                # recovery worker re-fetches it (persisted, survives restarts).
                self.failed_candle_fetches.append((inst.symbol, from_dt, to_dt, str(e)[:200]))
            # on_candles is intentionally outside the API retry block so a
            # processing error (bad sink logic) is logged with its own traceback
            # and doesn't get retried as if it were a rate-limit rejection.
            if on_candles and candles:
                try:
                    on_candles(candles)
                except Exception:
                    logger.exception("backfill sink failed for %s", inst.symbol)
            if pace:
                await asyncio.sleep(pace)  # extra spacing on top of the shared gate
        if skipped:
            logger.warning("backfill: %d/%d symbols skipped (rate limits)", skipped, len(insts))
        return total

    async def fetch_day_volumes(self, symbol: str, first: date, last: date) -> dict[date, float]:
        """Shares traded per day from `first` to `last`, added up from 1-minute candles.

        Read only: unlike fetch_historical_candles, nothing reaches the candle books, the
        opening prices or the recovery queue."""
        futures = self.settings.use_futures_prices
        inst = next((i for i in self._instruments if i.symbol == symbol), None)
        token = inst and (inst.fut_token if futures else inst.token)
        if not token:
            return {}
        params = {
            "exchange": "NFO" if futures else "NSE", "symboltoken": token, "interval": "ONE_MINUTE",
            "fromdate": f"{first:%Y-%m-%d} 09:15", "todate": f"{last:%Y-%m-%d} 15:40",
        }
        r = await self._general_pool.execute("getCandleData", lambda c: c.getCandleData(params))
        if not isinstance(r, dict) or r.get("status") is False:
            raise RuntimeError(f"getCandleData failed: {r!r:.200}")
        out: dict[date, float] = {}
        for ts, *_ohlc, volume in r.get("data") or []:
            day = datetime.fromisoformat(ts).date()
            out[day] = out.get(day, 0.0) + float(volume or 0)
        return out

    # --- options chain --------------------------------------------------------
    # Index display name -> (OPTIDX 'name' in the scrip master, F&O exchange).
    # The exchange MATTERS: NSE index options live on NFO, BSE index options
    # (SENSEX/BANKEX/...) live on BFO. getMarketData must be queried on the
    # right segment or the tokens resolve to nothing.
    _OPT_UNDERLYING = {
        # NSE F&O (NFO)
        "NIFTY 50":        ("NIFTY", "NFO"),
        "BANK NIFTY":      ("BANKNIFTY", "NFO"),
        "FIN NIFTY":       ("FINNIFTY", "NFO"),
        "MIDCPNIFTY":      ("MIDCPNIFTY", "NFO"),
        "NIFTY NEXT 50":   ("NIFTYNXT50", "NFO"),
        # BSE F&O (BFO)
        "SENSEX":          ("SENSEX", "BFO"),
        "BANKEX":          ("BANKEX", "BFO"),
        "SENSEX 50":       ("SENSEX50", "BFO"),
        "S&P BSE INFORMATION TECHNOLOGY": ("FOCIT", "BFO"),
    }

    async def _index_contracts(self) -> dict[tuple[str, str, str], dict[str, list]]:
        """(exchange, "OPTIDX" | "FUTIDX", underlying) -> {EXPIRY: rows} of every index.

        One scan of the instrument master (~150k rows) per load, in a worker
        thread. The option index, each REST chain fetch and each futures read used
        to scan it again on the event loop; at start-up that alone held the loop
        for seconds on Render's CPU, right when /api/health is being watched.
        """
        scrips = await self._get_scrip_master()
        cached = getattr(self, "_idx_contracts", None)
        if cached is None or cached[0] is not scrips:
            wanted = {(ex, u) for u, ex in self._OPT_UNDERLYING.values()}

            def scan() -> dict:
                out: dict[tuple[str, str, str], dict[str, list]] = {}
                for s in scrips:
                    kind = s.get("instrumenttype")
                    if kind not in ("OPTIDX", "FUTIDX"):
                        continue
                    ex, name = s.get("exch_seg"), s.get("name")
                    if (ex, name) in wanted:
                        by_expiry = out.setdefault((ex, kind, name), {})
                        by_expiry.setdefault((s.get("expiry") or "").upper(), []).append(s)
                return out

            # The running scan is what gets shared: callers at start-up arrive together.
            cached = self._idx_contracts = (scrips, asyncio.ensure_future(asyncio.to_thread(scan)))
        return await asyncio.shield(cached[1])

    async def _ensure_option_index(self) -> None:
        """Download + cache the option contract list per index (nearest expiry)."""
        from datetime import datetime, date

        if getattr(self, "_opt_chains", None) is not None:
            # Auto-invalidate when any cached expiry has already passed.
            today = date.today()
            if any(
                datetime.strptime(e["expiry"].upper(), "%d%b%Y").date() < today
                for e in self._opt_chains.values()
                if e.get("expiry")
            ):
                self._opt_chains = None
                self._opt_rolled = True
        if self._opt_chains is not None:
            return

        contracts = await self._index_contracts()

        def ek(exp: str):
            try:
                return datetime.strptime(exp.upper(), "%d%b%Y")
            except ValueError:
                return datetime.max

        self._opt_chains: dict[str, dict] = {}
        for index, (underlying, exchange) in self._OPT_UNDERLYING.items():
            opts = contracts.get((exchange, "OPTIDX", underlying))
            if not opts:
                continue
            nearest = min(opts, key=ek)
            chain = opts[nearest]
            rows = []
            for o in chain:
                sym = o["symbol"]
                opt_type = "CE" if sym.endswith("CE") else "PE" if sym.endswith("PE") else None
                if opt_type is None:
                    continue
                strike_val = float(o["strike"]) / 100.0
                token_str = str(o["token"])
                rows.append({
                    "token": token_str, "strike": strike_val,
                    "type": opt_type,
                })
                # Register mapping for live WebSocket SNAP_QUOTE ingestion
                self._opt_token_map[token_str] = {
                    "index": index,
                    "expiry": nearest,
                    "strike": strike_val,
                    "type": opt_type,
                    "exchange": exchange,
                }
            # Carry the exchange so fetch_option_chain queries the right segment.
            self._opt_chains[index] = {"expiry": nearest, "exchange": exchange, "rows": rows}
        # Index futures to stream (current + next contract per index).
        today_d = date.today()
        fut_map: dict[str, dict] = {}
        for index, (underlying, exchange) in self._OPT_UNDERLYING.items():
            futs = sorted(
                (
                    s for rows in contracts.get((exchange, "FUTIDX", underlying), {}).values() for s in rows
                    if ek(s.get("expiry", "")).date() >= today_d
                ),
                key=lambda s: ek(s.get("expiry", "")),
            )
            for f in futs[:2]:
                fut_map[str(f["token"])] = {"index": index, "exchange": exchange, "expiry": f.get("expiry")}
        self._idx_fut_token_map = fut_map
        if getattr(self, "_opt_rolled", False):
            # Expired contracts leave the token map; the new expiry's chain is
            # only streamed after a resubscribe.
            self._opt_rolled = False
            live = {c["expiry"] for c in self._opt_chains.values()}
            self._opt_token_map = {t: m for t, m in self._opt_token_map.items() if m.get("expiry") in live}
            if self._ws_threads_started:
                self.restart_ws()

    def _contract_oi(self, index: str, token: str, d: dict) -> float:
        """OI of one contract in a getMarketData answer."""
        oi = float(d.get("opnInterest", 0) or 0)
        if index not in sensex_oi.INDICES:
            return oi
        # A contract that never traded has the epoch as its last trade time.
        traded = not str(d.get("exchTradeTime") or "").startswith("01-Jan-1970")
        return self._sensex_oi.read(token, oi, float(d.get("tradeVolume") or 0), traded)

    async def fetch_option_chain(
        self, index: str, strikes_around: int | None = None, spot: float | None = None,
        deadline: float | None = None,
    ) -> dict:
        """Fetch the strike-wise Call/Put OI chain for an index's nearest expiry.

        Returns {index, expiry, spot, strikes:[{strike, call_oi, put_oi,
        call_oi_change, put_oi_change, call_ltp, put_ltp, call_volume,
        put_volume}]}. `strikes_around` limits to N strikes either side of ATM.
        Pass None for full option chain (all strikes).
        """
        await self._ensure_option_index()

        chain = self._opt_chains.get(index)
        if not chain:
            return {"index": index, "expiry": "", "spot": 0.0, "strikes": []}

        if not spot:
            spot = (await self.fetch_indices()).get(index, {}).get("ltp", 0.0)

        all_strikes = sorted({r["strike"] for r in chain["rows"]})
        if strikes_around and spot and all_strikes:
            atm = min(all_strikes, key=lambda k: abs(k - spot))
            i = all_strikes.index(atm)
            lo, hi = max(0, i - strikes_around), i + strikes_around + 1
            keep = set(all_strikes[lo:hi])
        else:
            keep = set(all_strikes)

        rows = [r for r in chain["rows"] if r["strike"] in keep]
        tokens = [r["token"] for r in rows]
        tok_meta = {r["token"]: r for r in rows}
        exchange = chain.get("exchange", "NFO")   # NFO (NSE) or BFO (BSE)

        fetched: dict[str, dict] = {}

        # OI-specific call: routes to _oi_pool with dedicated OI credentials.
        # One in-bucket retry on AB1021 (bounded to 45s, see
        # _execute_retry_once) so a single throttle doesn't blank the bucket;
        # never a late fetch at 10:26 to fill a 10:25 bucket.
        for i in range(0, len(tokens), 50):
            md = await self._execute_retry_once(
                self._oi_pool, "getMarketData:OI",
                lambda c, ex=exchange, toks=tokens[i:i + 50]:
                    c.getMarketData(mode="FULL", exchangeTokens={ex: toks}),
                priority=1,  # index-OI bucket: ahead of sweeps and backfill
                deadline=deadline,
            )
            for d in ((md.get("data") or {}).get("fetched") or []):
                fetched[str(d.get("symbolToken"))] = d

        # Assemble per-strike rows merging CE + PE.
        by_strike: dict[float, dict] = {}
        for tok, meta in tok_meta.items():
            d = fetched.get(tok)
            if not d:
                continue
            k = meta["strike"]
            row = by_strike.setdefault(k, {"strike": k})
            oi = self._contract_oi(index, tok, d)
            ltp = float(d.get("ltp", 0) or 0)
            vol = float(d.get("tradeVolume", 0) or 0)
            if meta["type"] == "CE":
                row["call_oi"] = oi
                row["call_ltp"] = ltp
                row["call_volume"] = vol
            else:
                row["put_oi"] = oi
                row["put_ltp"] = ltp
                row["put_volume"] = vol

        return {
            "index": index, "expiry": chain["expiry"], "spot": spot,
            "strikes": sorted(by_strike.values(), key=lambda r: r["strike"]),
        }

    async def get_available_expiries(self, index: str) -> list[str]:
        """Get all available expiry dates for an index in Angel format (e.g. ['25AUG2026', '01SEP2026'])."""
        underlying, exchange = self._OPT_UNDERLYING.get(index, ("", ""))
        contracts = await self._index_contracts()
        return sorted((e for e in contracts.get((exchange, "OPTIDX", underlying), {}) if e), key=_expiry_date)

    async def fetch_option_chain_multi(
        self, index: str, expiries: list[str], strikes_around: int | None = None, spot: float | None = None,
        retry_on_rate_limit: bool = False, deadline: float | None = None,
    ) -> dict:
        """Fetch the strike-wise Call/Put OI chain for an index for MULTIPLE expiries.

        Returns {index, expiries: [...], spot, strikes_by_expiry: {expiry: [...]}}.
        `expiries` is a list of Angel-format expiry strings (e.g. ["25AUG2026", "01SEP2026"]).
        `strikes_around` limits to N strikes either side of ATM per expiry (pass None for full chain).
        """

        # Fetch indices to get spot if not provided
        if not spot:
            spot = (await self.fetch_indices()).get(index, {}).get("ltp", 0.0)

        underlying, exchange = self._OPT_UNDERLYING.get(index, ("", "NFO"))
        contracts = (await self._index_contracts()).get((exchange, "OPTIDX", underlying), {})

        # Build option chain data for each requested expiry
        strikes_by_expiry = {}
        valid_expiries = []

        def ek(exp: str):
            try:
                return datetime.strptime(exp.upper(), "%d%b%Y")
            except ValueError:
                return datetime.max

        expiry_rows: dict[str, list[dict]] = {}
        all_tokens_set: set[str] = set()

        for expiry in expiries:
            # Find all options for this expiry
            opts = contracts.get(expiry.upper())
            if not opts:
                continue

            valid_expiries.append(expiry)
            rows = []
            for o in opts:
                sym = o["symbol"]
                opt_type = "CE" if sym.endswith("CE") else "PE" if sym.endswith("PE") else None
                if opt_type is None:
                    continue
                rows.append({
                    "token": str(o["token"]), "strike": float(o["strike"]) / 100.0,
                    "type": opt_type,
                })

            # Limit to strikes near ATM (or full chain if strikes_around is None)
            all_strikes = sorted({r["strike"] for r in rows})
            if strikes_around and spot and all_strikes:
                atm = min(all_strikes, key=lambda k: abs(k - spot))
                i = all_strikes.index(atm)
                lo, hi = max(0, i - strikes_around), i + strikes_around + 1
                keep = set(all_strikes[lo:hi])
            else:
                keep = set(all_strikes)

            filtered_rows = [r for r in rows if r["strike"] in keep]
            expiry_rows[expiry] = filtered_rows
            for r in filtered_rows:
                all_tokens_set.add(r["token"])

        # Fetch market data for ALL tokens across all expiries in unified batches of 50
        all_tokens = list(all_tokens_set)
        fetched: dict[str, dict] = {}
        # fetch_option_chain_multi is an OI workload: dedicated _oi_pool.
        # One bounded in-bucket retry on AB1021 (_execute_retry_once).
        for i in range(0, len(all_tokens), 50):
            md = await self._execute_retry_once(
                self._oi_pool, "getMarketData:OI",
                lambda c, ex=exchange, toks=all_tokens[i:i + 50]:
                    c.getMarketData(mode="FULL", exchangeTokens={ex: toks}),
                retry_on_rate_limit=retry_on_rate_limit,
                priority=1,  # index-OI bucket: ahead of sweeps and backfill
                deadline=deadline,
            )
            for d in ((md.get("data") or {}).get("fetched") or []):
                fetched[str(d.get("symbolToken"))] = d

        # Assemble per-strike rows merging CE + PE for each expiry
        for expiry, rows in expiry_rows.items():
            by_strike: dict[float, dict] = {}
            for r in rows:
                tok = r["token"]
                d = fetched.get(tok)
                if not d:
                    continue
                k = r["strike"]
                row = by_strike.setdefault(k, {"strike": k})
                oi = self._contract_oi(index, tok, d)
                ltp = float(d.get("ltp", 0) or 0)
                vol = float(d.get("tradeVolume", 0) or 0)
                if r["type"] == "CE":
                    row["call_oi"] = oi
                    row["call_ltp"] = ltp
                    row["call_volume"] = vol
                else:
                    row["put_oi"] = oi
                    row["put_ltp"] = ltp
                    row["put_volume"] = vol

            strikes_by_expiry[expiry] = sorted(by_strike.values(), key=lambda r: r["strike"])

        return {
            "index": index,
            "expiries": valid_expiries,
            "spot": spot,
            "strikes_by_expiry": strikes_by_expiry,
        }

    async def _ensure_stock_option_index(self) -> None:
        """Download + cache the OPTSTK contract list per F&O stock (nearest expiry).

        Same scrip master as _ensure_option_index, but grouped by the stock's
        `name` (== its trading symbol, e.g. RELIANCE) instead of an index
        underlying. Only stocks in our tracked instrument universe are kept.
        Made again from every newer contract file (one each day before the open):
        the exchange adds and drops strikes overnight. On 31 Dec 2026 the server had
        run since the evening before and went on asking for the old list, so 186 of
        224 stocks had contracts nobody quotes and were left out of every pass.
        """
        if not self._instruments:
            await self.load_instruments()
        today = datetime.now(IST).date()    # the exchange's day; the server's clock is UTC
        made = self._stk_opt_chains
        usable = made is not None and not any(
            datetime.strptime(e["expiry"].upper(), "%d%b%Y").date() < today
            for e in made.values()
            if e.get("expiry")
        )
        try:
            scrips = await self._get_scrip_master()
        except Exception:
            if usable:      # yesterday's list still quotes most stocks
                return
            raise
        if usable and self._stk_opt_no == self._scrip_no:
            return

        universe = {i.symbol for i in self._instruments}
        # swapped in one step: other readers never see it empty
        self._stk_opt_chains = self._stock_chains(scrips, universe, today)
        self._stk_opt_no = self._scrip_no
        logger.info("Loaded OPTSTK chains for %d stocks.", len(self._stk_opt_chains))

    async def _read_contract_file_again(self) -> None:
        """Many stocks came back incomplete although no request failed: the contract
        list is out of date. Read the broker's file again, at most every 30 minutes."""
        last = self._stk_opt_healed_at
        if last is not None and time.monotonic() - last < 1800:
            return
        self._stk_opt_healed_at = time.monotonic()
        kept, self._scrip_cache = self._scrip_cache, None
        try:
            await self._get_scrip_master()
            await self._ensure_stock_option_index()
            logger.warning("stock-OI: contract list read again")
        except Exception as exc:
            self._scrip_cache = self._scrip_cache or kept
            logger.warning("stock-OI: contract list could not be read again: %r", exc)

    @staticmethod
    def _stock_chains(scrips: list, universe: set[str], on_or_after) -> dict[str, dict]:
        """symbol -> {expiry, rows} of its nearest option expiry on or after a day.

        Contracts that expired before that day are left out: Angel's file still lists
        them on the first morning after an expiry, and picking them as "nearest" asked
        for quotes of dead contracts, so no stock got a complete chain.
        """
        def expiry_day(exp: str):
            try:
                return datetime.strptime(exp.upper(), "%d%b%Y").date()
            except (ValueError, AttributeError):
                return None

        by_name: dict[str, list] = {}
        for s in scrips:
            if (s.get("exch_seg") == "NFO"
                    and s.get("instrumenttype") == "OPTSTK"
                    and s.get("name") in universe):
                by_name.setdefault(s["name"], []).append(s)

        chains: dict[str, dict] = {}
        for name, opts in by_name.items():
            days = {o.get("expiry"): expiry_day(o.get("expiry")) for o in opts}
            live = [e for e, d in days.items() if d is not None and d >= on_or_after]
            if not live:
                continue
            nearest = min(live, key=days.get)
            rows = []
            for o in opts:
                if o.get("expiry") != nearest:
                    continue
                sym = o["symbol"]
                opt_type = "CE" if sym.endswith("CE") else "PE" if sym.endswith("PE") else None
                if opt_type is None:
                    continue
                try:
                    lot = int(o.get("lotsize") or 1)
                except (TypeError, ValueError):
                    lot = 1
                rows.append({
                    "token": o["token"], "strike": float(o["strike"]) / 100.0,
                    "type": opt_type, "lot": lot,
                })
            chains[name] = {"expiry": nearest, "rows": rows}
            # Stock-option tokens are NOT added to the WS subscription: ~12k extra
            # tokens made the subscribe frame exceed Angel's 64 KB limit (close code
            # 1009), causing a 24/7 reconnect loop that leaked memory into OOM on
            # Render. fetch_stock_option_oi falls back to REST for these.
        return chains

    async def next_expiry_stock_chains(self, day) -> dict[str, dict]:
        """Each stock's option chain of the first expiry AFTER `day` (its next session's chain)."""
        if not self._instruments:
            await self.load_instruments()
        universe = {i.symbol for i in self._instruments}
        return self._stock_chains(await self._get_scrip_master(), universe, day + timedelta(days=1))

    async def fetch_stock_option_oi(
        self,
        spots: dict[str, float] | None = None,
        strikes_around: int | None = None,
        symbols: set[str] | list[str] | None = None,
        on_chunk=None,
        chunk_size: int = 20,
        retry_on_rate_limit: bool = True,
        last_saved: dict | None = None,
        chains: dict[str, dict] | None = None,
        with_prices: bool = True,
    ) -> dict[str, dict]:
        """Total Call/Put OI per F&O stock for its nearest OPTSTK expiry.

        Units: `call_oi` / `put_oi` are SHARES (Angel `opnInterest` is a
        quantity -- the unit Sensibull shows). Never multiplied by lot or price.
        `call_val` / `put_val` are the ₹ premium value sum(oi * ltp), shown
        separately as "OI value ₹".

        `strikes_around` 0/None = the FULL chain (default, matches Sensibull and
        keeps the strike set fixed all day). N > 0 = ATM +/- N strikes around
        `spots[symbol]`.

        `symbols` limits the fetch to those stocks (the 1-minute focus tier);
        None = every F&O stock (the sweep). Angel has no "total OI per stock"
        field: the total is the sum over every strike, so the cost is one quote
        per contract (50 per call) whatever is stored afterwards.

        `chains` reads those contracts instead of the nearest expiry's (the next
        series' closing OI on an expiry day); `with_prices=False` skips the spot
        and futures quotes.

        `last_saved` (symbol -> time of its newest stored row) fetches the stock
        with the oldest data first; a stock with no row today comes before all.

        `on_chunk(kept, dropped)` (async) is awaited every time `chunk_size`
        more symbols have ALL their batches back, so a long sweep saves as it
        goes and each chunk can be stamped with the minute it actually arrived.

        Every quote batch is independent: a failed batch only makes the symbols
        it covered incomplete, and incomplete symbols are DROPPED (see
        stock_oi_ingest.complete_only) instead of being saved low or as 0.
        `retry_on_rate_limit=True` lets the account pool wait out a throttle
        and retry the batch, so a throttle delays a symbol instead of dropping it.

        Spot (NSE equity) and futures (nearest FUTSTK) prices come from their own
        tokens, each with its own previous close (`close` in Angel's FULL quote).

        Returns symbol -> {call_oi, put_oi, call_val, put_val, strikes, expiry,
        spot, spot_prev, fut, fut_prev, expected, received} for every kept symbol.
        """
        from datetime import datetime as _dt

        from app.services.stock_oi_ingest import aggregate_quotes, complete_only

        own_list = chains is None
        if own_list:
            await self._ensure_stock_option_index()
            chains = self._stk_opt_chains
        settings = get_settings()
        if strikes_around is None:
            strikes_around = settings.stock_oi_strikes_around
        spots = spots or {}
        wanted = {s.upper() for s in symbols} if symbols is not None else None

        # token -> {symbol, strike, type, lot}; tokens stay grouped by symbol so a
        # symbol completes as soon as its own batches are back.
        tok_meta: dict[str, dict] = {}
        last_tok_index: dict[str, int] = {}
        ordered = list(chains.items())
        if last_saved:
            ordered.sort(key=lambda kv: last_saved[kv[0]].timestamp() if kv[0] in last_saved else 0.0)
        for symbol, chain in ordered:
            if wanted is not None and symbol not in wanted:
                continue
            rows = chain.get("rows") or []
            if not rows:
                continue
            keep = None
            if strikes_around and strikes_around > 0:
                spot = spots.get(symbol, 0.0)
                if not spot:
                    continue
                all_strikes = sorted({r["strike"] for r in rows})
                atm = min(all_strikes, key=lambda k: abs(k - spot))
                i = all_strikes.index(atm)
                keep = set(all_strikes[max(0, i - strikes_around): i + strikes_around + 1])
            for r in rows:
                if keep is not None and r["strike"] not in keep:
                    continue
                tok_meta[str(r["token"])] = {
                    "symbol": symbol, "strike": r["strike"], "type": r["type"],
                    "lot": int(r.get("lot") or 1),
                }
                last_tok_index[symbol] = len(tok_meta) - 1

        def _expiry_date(chain: dict):
            try:
                return _dt.strptime(str(chain.get("expiry", "")).upper(), "%d%b%Y").date()
            except (ValueError, TypeError):
                return None

        tokens = list(tok_meta)
        quotes: dict[str, dict] = {}  # token -> quote (a retried token counts once)
        failed_batches = 0
        result: dict[str, dict] = {}
        all_dropped: list[str] = []
        ready: list[str] = []
        done: set[str] = set()

        async def _flush(syms: list[str]) -> None:
            if not syms:
                return
            chunk_syms = set(syms)
            sub_meta = {t: m for t, m in tok_meta.items() if m["symbol"] in chunk_syms}
            agg = aggregate_quotes(sub_meta, [quotes[t] for t in sub_meta if t in quotes], settings.angel_oi_unit)
            kept, dropped = complete_only(agg, settings.stock_oi_min_coverage)
            all_dropped.extend(dropped)
            if kept:
                prices = await self._spot_and_futures_quotes(set(kept)) if with_prices else {}
                for sym, rec in kept.items():
                    rec["expiry"] = _expiry_date(chains.get(sym, {}))
                    p = prices.get(sym, {})
                    rec["spot"] = p.get("spot", 0.0)
                    rec["spot_prev"] = p.get("spot_prev", 0.0)
                    rec["fut"] = p.get("fut", 0.0)
                    rec["fut_prev"] = p.get("fut_prev", 0.0)
                result.update(kept)
            if on_chunk is not None:
                try:
                    await on_chunk(kept, dropped)
                except Exception:  # a failed save must not abort the sweep
                    logger.exception("stock-OI: chunk callback failed")

        for i in range(0, len(tokens), 50):
            batch = tokens[i:i + 50]
            try:
                # General pool: this sweep must not drain the OI key that the
                # 3-min index-OI buckets depend on.
                md = await self._execute_retry_once(
                    self._general_pool, "getMarketData:OI",
                    lambda c, toks=batch: c.getMarketData(mode="FULL", exchangeTokens={"NFO": toks}),
                    retry_on_rate_limit=retry_on_rate_limit,
                )
                fetched = ((md or {}).get("data") or {}).get("fetched") or []
                if not fetched:
                    failed_batches += 1
                now = _dt.now(IST)
                for q in fetched:
                    tok = str(q.get("symbolToken") or "")
                    if tok in tok_meta:
                        quotes[tok] = q
                        if q.get("tradeVolume") == 0:
                            self._stk_opt_idle[tok] = (now, float(q.get("opnInterest") or 0))
                        else:
                            self._stk_opt_idle.pop(tok, None)
            except Exception as exc:  # one bad batch must not sink the sweep
                failed_batches += 1
                logger.warning("stock-OI batch %d failed: %r", i // 50, exc)
            processed = i + len(batch)
            for sym, last in last_tok_index.items():
                if sym not in done and last < processed:
                    done.add(sym)
                    ready.append(sym)
            if len(ready) >= max(1, chunk_size):
                chunk, ready = ready, []
                await _flush(chunk)
        await _flush(ready)

        if all_dropped:
            logger.warning(
                "stock-OI: %d symbol(s) incomplete this pass (%d failed batches), not saved: %s",
                len(all_dropped), failed_batches, ",".join(sorted(all_dropped)[:15]),
            )
            silent = [m for t, m in tok_meta.items() if t not in quotes]
            logger.warning("stock-OI: %d of %d contracts not quoted, e.g. %s", len(silent), len(tok_meta),
                           ", ".join(f"{m['symbol']} {m['strike']:g} {m['type']}" for m in silent[:6]))
            if own_list and not failed_batches and len(all_dropped) > 5:
                await self._read_contract_file_again()
        return result

    async def _oi_minutes(self, symbol: str, tok: str, day, frm: str, to: str) -> list[tuple[int, float]]:
        """One getOIData call: [(minute, OI)] of one stock option on `day`, [] when it had no trade."""
        resp = await self._general_pool.execute(
            "getOIData",
            lambda c: c.getOIData({
                "exchange": "NFO", "symboltoken": tok,
                "interval": "ONE_MINUTE", "fromdate": frm, "todate": to,
            }),
        )
        if isinstance(resp, dict) and resp.get("errorcode") == "AB1012":    # no rows
            return []
        if not isinstance(resp, dict) or resp.get("status") is False:
            raise RuntimeError(f"getOIData failed for {symbol} {tok}: {resp!r:.200}")
        pts = []
        for d in resp.get("data") or []:
            t = datetime.fromisoformat(str(d.get("time")).replace("Z", "+00:00"))
            t = t.astimezone(IST) if t.tzinfo else IST.localize(t)
            if t.date() == day and d.get("oi") is not None:
                pts.append((t.hour * 60 + t.minute, float(d["oi"])))
        return sorted(pts)

    async def stock_option_open_oi(self, symbol: str, tokens: list[str], now) -> dict[str, float]:
        """token -> the OI a stock option opened today with, which is its previous close.

        Without a trade today that is the OI of its newest quote; otherwise the first row of
        today's history (the OI before that minute's trades are counted). A contract about
        which neither is known yet is left out.
        """
        day, out = now.date(), {}
        for tok in tokens:
            seen, oi = self._stk_opt_idle.get(tok, (None, 0.0))
            if seen is not None and seen.date() == day:
                out[tok] = oi
                continue
            pts = await self._oi_minutes(symbol, tok, day, f"{day.isoformat()} 09:15", f"{day.isoformat()} {now:%H:%M}")
            if pts:
                out[tok] = pts[0][1]
        return out

    async def stock_option_chains(self) -> tuple[int, dict[str, dict]]:
        """(number of the contract file, symbol -> {expiry, rows}) the stock OI is read with."""
        await self._ensure_stock_option_index()
        return self._stk_opt_no, self._stk_opt_chains or {}

    async def fetch_stock_option_oi_history(self, symbol: str, day, to_minute: int, at_once: int = 8) -> dict | None:
        """Per-minute OI history of one stock's FULL nearest-expiry chain, today.

        One getOIData (ONE_MINUTE) call per contract that traded today, `at_once` at a
        time (the account pool spaces them). A contract without a trade so far has had one
        OI all day, so it costs no call: it is `idle` and its history is empty. Used only
        to fill minutes the live collector never saw (stock_oi_backfill). Returns
            {expiry, contracts: [{token, strike, type}], history: token -> [(minute, oi)], idle: {token}}
        or None when the chain is unknown. Raises when a contract still fails after
        _HISTORY_ROUNDS tries: a partial chain must never be rebuilt.
        """
        from datetime import datetime as _dt

        from app.services.stock_oi_ingest import CLOSE_MINUTE, OPEN_MINUTE

        await self._ensure_stock_option_index()
        chain = self._stk_opt_chains.get(symbol.upper()) or {}
        rows = chain.get("rows") or []
        if not rows:
            return None
        try:
            expiry = _dt.strptime(str(chain.get("expiry", "")).upper(), "%d%b%Y").date()
        except (ValueError, TypeError):
            expiry = None
        to_minute = max(OPEN_MINUTE, min(int(to_minute), CLOSE_MINUTE))
        frm = f"{day.isoformat()} 09:15"
        to = f"{day.isoformat()} {to_minute // 60:02d}:{to_minute % 60:02d}"
        contracts = [{"token": str(r["token"]), "strike": r["strike"], "type": r["type"]} for r in rows]
        history: dict[str, list[tuple[int, float]]] = {c["token"]: [] for c in contracts}
        room = asyncio.Semaphore(at_once)

        async def _one(tok: str) -> None:
            async with room:
                history[tok] = await self._oi_minutes(symbol, tok, day, frm, to)

        def _idle(tok: str) -> bool:
            seen = self._stk_opt_idle.get(tok, (None,))[0]  # only a quote about as new as the minutes asked for
            return seen is not None and seen.date() == day and seen.hour * 60 + seen.minute >= to_minute - 10

        idle = {t for t in history if _idle(t)}
        todo = [t for t in history if t not in idle]
        for left in range(_HISTORY_ROUNDS - 1, -1, -1):
            res = await asyncio.gather(*(_one(t) for t in todo), return_exceptions=True)
            failed = [(t, r) for t, r in zip(todo, res) if isinstance(r, BaseException)]
            if not failed:
                break
            if not left or not isinstance(failed[0][1], Exception):
                raise failed[0][1]
            logger.info("stock-OI backfill %s: %d of %d contracts asked again (%r)",
                        symbol, len(failed), len(todo), failed[0][1])
            todo = [t for t, _ in failed]
            await asyncio.sleep(5.0)
        return {"expiry": expiry, "contracts": contracts, "history": history, "idle": idle}

    async def fetch_futures_minutes(self, symbol: str, day, to_minute: int, wait: float = 20.0) -> dict[int, float]:
        """minute -> futures price of today from getCandleData, for minutes our own database
        has none of (the server was down). Gives up after `wait` seconds: a price is an
        extra, the OI never waits for it."""
        from datetime import datetime as _dt

        if not self._instruments:
            await self.load_instruments()
        tok = next((i.fut_token for i in self._instruments if i.symbol == symbol.upper()), None)
        if not tok:
            return {}
        params = {"exchange": "NFO", "symboltoken": tok, "interval": "ONE_MINUTE",
                  "fromdate": f"{day.isoformat()} 09:15",
                  "todate": f"{day.isoformat()} {to_minute // 60:02d}:{to_minute % 60:02d}"}
        r = await self._general_pool.execute("getCandleData", lambda c: c.getCandleData(params),
                                             deadline=time.monotonic() + wait)
        out: dict[int, float] = {}
        for ts, _o, _h, _l, close, *_ in ((r.get("data") if isinstance(r, dict) else None) or []):
            t = _dt.fromisoformat(str(ts).replace("Z", "+00:00"))
            t = t.astimezone(IST) if t.tzinfo else IST.localize(t)
            if t.date() == day:
                out[t.hour * 60 + t.minute] = float(close)
        return out

    async def _spot_and_futures_quotes(self, symbols: set[str] | None = None) -> dict[str, dict]:
        """symbol -> {spot, spot_prev, fut, fut_prev} from the equity and futures tokens.

        ~10 FULL calls for all ~210 stocks, 2 for a small subset. A failure
        leaves the prices at 0 (the API then reports them as unavailable) -- it
        never substitutes one instrument's price for the other's.
        """
        if not self._instruments:
            await self.load_instruments()
        out: dict[str, dict] = {}
        insts = [i for i in self._instruments if symbols is None or i.symbol in symbols]
        # WS first: cash quotes (cash mode) and futures quotes are both streamed.
        # Only symbols the WS has nothing fresh for go to REST.
        cash_mode = not self.settings.use_futures_prices
        wq = self._fresh(self._ws_quote) if cash_mode else {}
        wf = self._fresh(self._ws_fut)
        need_eq, need_fut = [], []
        for inst in insts:
            rec = out.setdefault(inst.symbol, {})
            q = wq.get(inst.symbol)
            if q and q.get("close", 0) > 0:
                rec["spot"], rec["spot_prev"] = q["ltp"], q["close"]
            elif inst.token:
                need_eq.append(inst)
            f = wf.get(inst.symbol)
            if f and f.get("close", 0) > 0:
                rec["fut"], rec["fut_prev"] = f["ltp"], f["close"]
            elif inst.fut_token:
                need_fut.append(inst)
        out = {k: v for k, v in out.items() if v}
        eq = {i.token: i.symbol for i in need_eq}
        fut = {i.fut_token: i.symbol for i in need_fut}
        for exchange, tok_map, k, kp in (("NSE", eq, "spot", "spot_prev"), ("NFO", fut, "fut", "fut_prev")):
            toks = list(tok_map)
            for i in range(0, len(toks), 50):
                try:
                    md = await self._market_data(mode="FULL", exchange_tokens={exchange: toks[i:i + 50]})
                except Exception as exc:
                    logger.warning("stock-OI %s price batch failed: %r", exchange, exc)
                    continue
                for d in (((md or {}).get("data") or {}).get("fetched") or []):
                    sym = tok_map.get(str(d.get("symbolToken")))
                    if not sym:
                        continue
                    rec = out.setdefault(sym, {})
                    rec[k] = float(d.get("ltp", 0) or 0)
                    rec[kp] = float(d.get("close", 0) or 0)  # previous session close
        return out

    async def fetch_indices(self) -> dict[str, dict]:
        """Fetch live index data (NIFTY 50, BANK NIFTY, FINNIFTY, MIDCPNIFTY,
        SENSEX + sector indices) via getMarketData FULL on the REST client.

        Returns name -> {ltp, pct_change, change, high, low, open, sector}.
        Queries NSE and BSE in one call (SENSEX is on BSE).
        """
        from app.core.indices import INDICES, TOKEN_TO_INDEX, tokens_by_exchange


        def _parse(md: dict) -> dict[str, dict]:
            out: dict[str, dict] = {}
            for d in ((md.get("data") or {}).get("fetched") or []):
                name = TOKEN_TO_INDEX.get(str(d.get("symbolToken")))
                if not name:
                    continue
                ltp = float(d.get("ltp", 0) or 0)
                open_ = float(d.get("open", 0) or 0)
                pct = float(d.get("percentChange", 0) or 0)
                chg = float(d.get("netChange", 0) or 0)
                # Angel returns open==0 for indices it isn't maintaining live
                # (mostly some BSE tokens); in that state its netChange/
                # percentChange are computed off a stale previous close and are
                # nonsense (e.g. -7% on a flat day). Never surface a fabricated
                # move: zero out the change fields so the UI shows ltp only.
                if open_ <= 0:
                    pct = 0.0
                    chg = 0.0
                out[name] = {
                    "ltp": ltp,
                    "pct_change": pct,
                    "change": chg,
                    "high": float(d.get("high", 0) or 0),
                    "low": float(d.get("low", 0) or 0),
                    "open": open_,
                    "sector": INDICES[name]["sector"],
                }
            return out

        # WS first: index spots stream in QUOTE mode, so the board normally
        # costs no REST at all. REST only refreshes when too few indices are
        # live on the WS, and then at most every _REST_FILL_SECONDS.
        ws = self._ws_indices()
        rest = self._rest_indices
        rest_age = (time.monotonic() - rest[0]) if rest else None
        if len(ws) >= self._WS_MIN_COVERAGE * len(INDICES) and (
            rest_age is not None and rest_age < self._REST_FILL_SECONDS or len(ws) == len(INDICES)
        ):
            merged = dict(rest[1]) if rest else {}
            merged.update(ws)
            return merged

        md = await self._market_data(
            mode="FULL", exchange_tokens=tokens_by_exchange())
        out = _parse(md)
        if out:
            self._rest_indices = (time.monotonic(), out)
        merged = dict(out)
        merged.update(ws)  # a fresh tick beats a REST answer of the same age
        return merged

    # WS cache is trusted when it covers this share of the expected entries;
    # the rest are filled from a REST answer no older than _REST_FILL_SECONDS.
    _WS_MIN_COVERAGE = 0.75
    _REST_FILL_SECONDS = 300.0

    def _ws_indices(self) -> dict[str, dict]:
        """Fresh index quotes from the WS, in fetch_indices' shape."""
        from app.core.indices import INDICES

        out: dict[str, dict] = {}
        for name, q in self._fresh(self._ws_index).items():
            meta = INDICES.get(name)
            if not meta:
                continue
            ltp, open_, close = q["ltp"], q.get("open", 0.0), q.get("close", 0.0)
            chg = ltp - close if close > 0 else 0.0
            pct = chg / close * 100.0 if close > 0 else 0.0
            # Same rule as the REST parser: open==0 means Angel isn't
            # maintaining the index live -> never surface a fabricated move.
            if open_ <= 0:
                chg = pct = 0.0
            out[name] = {
                "ltp": ltp,
                "pct_change": round(pct, 2),
                "change": round(chg, 2),
                "high": q.get("high", 0.0),
                "low": q.get("low", 0.0),
                "open": open_,
                "sector": meta["sector"],
            }
        return out

    async def fetch_ltp_snapshot(self) -> dict[str, dict]:
        """Quick LTP snapshot for all tracked stocks (REST fallback for ticks).

        Uses the same price source as the WS feed (futures or cash) so a
        fallback candle is consistent with live ticks.
        """
        if not self._instruments:
            await self.load_instruments()

        futures = self.settings.use_futures_prices
        if futures:
            tokens = [i.fut_token for i in self._instruments if i.fut_token]
            exchange, tok_map = "NFO", self._fut_token_symbol
        else:
            tokens = [i.token for i in self._instruments if i.token]
            exchange, tok_map = "NSE", self._token_symbol
        result: dict[str, dict] = {}

        # FULL (not LTP) so the fallback candle carries the day-cumulative volume
        # (tradeVolume). Without it, fallback candles were volume=0, silently
        # corrupting VWAP / volume-ratio / MPI traded-value during any WS outage.
        for i in range(0, len(tokens), 50):
            md = await self._market_data(
                mode="FULL", exchange_tokens={exchange: tokens[i:i + 50]})
            for d in ((md.get("data") or {}).get("fetched") or []):
                sym = tok_map.get(str(d.get("symbolToken")))
                if sym:
                    result[sym] = {
                        "ltp": float(d.get("ltp", 0) or 0),
                        "vol": float(d.get("tradeVolume", 0) or 0),
                    }
        return result

    async def fetch_day_high_low(self) -> dict[str, tuple[float, float]]:
        """Authoritative day high/low for every tracked stock, CHEAPLY.

        getMarketData FULL batches 50 symbols/call (5 calls for the universe)
        and carries the exchange's official day-high/low. Comparing these
        against the in-memory books detects any minute where the tick-sampled
        WS feed missed an extreme -- then only THOSE symbols need a (per-symbol,
        expensive) getCandleData refetch. Same price source as the feed.
        """
        if not self._instruments:
            await self.load_instruments()

        futures = self.settings.use_futures_prices
        if futures:
            tokens = [i.fut_token for i in self._instruments if i.fut_token]
            exchange, tok_map = "NFO", self._fut_token_symbol
        else:
            tokens = [i.token for i in self._instruments if i.token]
            exchange, tok_map = "NSE", self._token_symbol
        result: dict[str, tuple[float, float]] = {}

        # WS first: SNAP_QUOTE packets carry the exchange's official day
        # high/low, so this needs no REST while the feed is healthy.
        ws = {
            sym: (q["high"], q["low"])
            for sym, q in self._fresh(self._ws_quote).items()
            if q.get("high", 0) > 0 and q.get("low", 0) > 0
        }
        if tokens and len(ws) >= 0.95 * len(tokens):
            return ws

        for i in range(0, len(tokens), 50):
            md = await self._market_data(
                mode="FULL", exchange_tokens={exchange: tokens[i:i + 50]})
            for d in ((md.get("data") or {}).get("fetched") or []):
                sym = tok_map.get(str(d.get("symbolToken")))
                if not sym:
                    continue
                hi = float(d.get("high", 0) or 0)
                lo = float(d.get("low", 0) or 0)
                if hi > 0 and lo > 0:
                    result[sym] = (hi, lo)
        return result

    # --- live feed ------------------------------------------------------------

    @staticmethod
    def _tick_minute_start(tick: dict) -> datetime | None:
        """The IST minute-bucket a tick belongs to, from the EXCHANGE clock.

        Angel's mode-2 packet carries `exchange_timestamp` (epoch ms). Bucketing
        by this -- not the server's wall clock -- is what makes our candles align
        to Angel's chart minute-for-minute: a tick the exchange stamped at
        09:15:59.8 that reaches us at 09:16:00.1 must still land in the 09:15
        candle. Returns None only when the field is missing/unparseable.
        """
        raw = tick.get("exchange_timestamp")
        if not raw:
            return None
        try:
            dt = datetime.fromtimestamp(int(raw) / 1000.0, tz=timezone.utc).astimezone(IST)
        except (ValueError, OverflowError, OSError):
            return None
        return dt.replace(second=0, microsecond=0)

    # How often waiting option / futures-OI packets are decoded into their caches.
    LATEST_DRAIN_SECONDS = 3.0

    def _set_priority_keys(self) -> None:
        """Tokens whose every packet matters: stock prices (each tick shapes a
        1-minute candle), index spots and index futures."""
        from app.core.indices import INDICES

        keys: dict[tuple[int, bytes], bool] = {}
        if self.settings.use_futures_prices:
            keys.update({(EXCH_NSE_FO, str(i.fut_token).encode()): True for i in self._instruments if i.fut_token})
        else:
            keys.update({(EXCH_NSE_CM, str(i.token).encode()): True for i in self._instruments if i.token})
        for m in INDICES.values():
            ex = EXCHANGE_TYPE.get(m.get("exchange"))
            if ex is not None and m.get("token"):
                keys.setdefault((ex, str(m["token"]).encode()), False)
        for t, m in list(self._idx_fut_token_map.items()):
            keys.setdefault((EXCHANGE_TYPE.get(m.get("exchange"), EXCH_NSE_FO), str(t).encode()), False)
        self._priority_keys = keys

    def _on_packet(self, data: bytes) -> None:
        """One raw WebSocket packet: stock prices now, everything else shortly.

        The instance has a fraction of a CPU and ~4,000 subscribed contracts, of
        which ~200 are the stocks a breakout is judged on. Decoding every packet
        in arrival order let stock ticks queue behind option quotes for minutes
        (2026-12-23: a 10:21 breakdown reached the board at 10:29). Stock, index
        and index-futures packets are handled immediately; for the rest only the
        newest packet per contract is kept, and _drain_latest decodes those.
        """
        try:
            key = packet_key(data)
            is_stock = self._priority_keys.get(key)
            if is_stock is None:
                self._feed_lag["other"] += 1
                self._latest_packets.put(key, data)
                return
            tick = parse_packet(data)
            if tick is not None:
                if is_stock:
                    self._note_stock_lag(tick)
                self._on_tick([tick])
        except Exception:
            # Never let one bad packet reach the SDK: it answers any callback
            # error by closing the socket.
            logger.exception("WS packet handling failed")

    # Packets are left to gather this long, then read in one go (see
    # angel_ws.read_waiting_packets): far cheaper than waking up for each one.
    STOCK_READ_SECONDS = 0.1
    OTHER_READ_SECONDS = 0.5

    def _on_ws_data(self, wsapp, data, kind: int, pause: float) -> None:
        """websocket-client's data callback, on that socket's own thread."""
        if kind != 2:       # 2 = binary; text is only the heartbeat's "pong"
            return
        self._on_packet(data)
        time.sleep(pause)
        read_waiting_packets(wsapp, self._on_packet)

    def _drain_latest(self) -> int:
        """Decode the newest waiting packet of each option / futures contract."""
        packets = self._latest_packets.take()
        for data in packets:
            try:
                tick = parse_packet(data)
                if tick is not None:
                    self._on_tick([tick])
            except Exception:
                logger.exception("WS packet handling failed")
        return len(packets)

    def _run_latest_drain(self, gen: int) -> None:
        """Background thread: drain every few seconds, report the feed's lag
        once a minute (the one number that says whether the page is live)."""
        next_report = time.monotonic() + 60
        drained = 0
        while not self._ws_stop and gen == self._ws_gen:
            time.sleep(self.LATEST_DRAIN_SECONDS)
            drained += self._drain_latest()
            if time.monotonic() < next_report:
                continue
            next_report = time.monotonic() + 60
            lag, self._feed_lag = self._feed_lag, {
                "last": self._feed_lag["last"], "max": 0.0, "stock": 0, "other": 0}
            if lag["stock"]:
                logger.info(
                    "stock feed lag: now %.1fs, worst %.1fs over %d stock ticks; "
                    "other contracts: %d packets, %d decoded",
                    lag["last"] or 0.0, lag["max"], lag["stock"], lag["other"], drained)
            drained = 0

    def _note_stock_lag(self, tick: dict) -> None:
        lag = round(time.time() - tick["exchange_timestamp"] / 1000.0, 1)
        f = self._feed_lag
        f["last"] = lag
        f["stock"] += 1
        if lag > f["max"]:
            f["max"] = lag

    def _on_tick(self, ticks: list[dict]) -> None:
        """SmartWebSocketV2 callback: fold ticks into 1-minute candles and update option chain RAM cache.

        Routes each tick's token to a symbol or option contract.
        In SNAP_QUOTE mode (mode 3), live open_interest, last_traded_price, and volume_trade_for_the_day
        are captured into the in-memory RAM cache for option analytics.
        """
        now_ist = datetime.now(IST)
        px = self._px
        for tick in ticks:
            token = str(tick.get("token", ""))
            try:
                exch = int(tick.get("exchange_type") or 0)
            except (TypeError, ValueError):
                exch = 0

            # Index spot tick (QUOTE mode) -> index board cache.
            idx_meta = self._index_by_token.get(token)
            if idx_meta is not None and (exch == 0 or exch == idx_meta[0]):
                ltp = px(tick, "last_traded_price")
                if ltp > 0:
                    self._ws_index[idx_meta[1]] = {
                        "ltp": ltp,
                        "open": px(tick, "open_price_of_the_day"),
                        "high": px(tick, "high_price_of_the_day"),
                        "low": px(tick, "low_price_of_the_day"),
                        "close": px(tick, "closed_price"),
                        "as_of": now_ist,
                    }
                continue

            # Index futures tick (QUOTE mode) -> futures price for the build-up page.
            fmeta = self._idx_fut_token_map.get(token) if exch in (0, 2, 4) else None
            if fmeta is not None and (exch == 0 or exch == EXCHANGE_TYPE.get(fmeta.get("exchange"), exch)):
                ltp = px(tick, "last_traded_price")
                if ltp > 0:
                    self._record_idx_fut(token, ltp, px(tick, "closed_price"), now_ist)
                continue

            # Option contract tick -> update RAM cache
            opt_info = self._opt_token_map.get(token) if exch in (0, 2, 4) else None
            if opt_info is not None:
                ltp = float(tick.get("last_traded_price", 0)) / 100.0
                oi = float(tick.get("open_interest", 0) or tick.get("opn_interest", 0) or 0)
                vol = float(tick.get("volume_trade_for_the_day", 0) or 0)
                if opt_info["index"] in sensex_oi.INDICES:
                    oi = self._sensex_oi.read(token, oi, vol, tick.get("last_traded_timestamp") != 0)
                pct = _oi_change_pct(tick.get("open_interest_change_percentage"))
                prev_oi = _prev_oi_from_pct(oi, pct) if oi > 0 and pct is not None else None

                index_name = opt_info["index"]
                expiry = opt_info["expiry"]
                strike = opt_info["strike"]
                opt_type = opt_info["type"]

                with self._opt_cache_lock:
                    key = (index_name, expiry, strike)
                    entry = self._live_opt_chain_cache.setdefault(key, {
                        "strike": strike,
                        "call_oi": 0.0, "put_oi": 0.0,
                        "call_ltp": 0.0, "put_ltp": 0.0,
                        "call_volume": 0.0, "put_volume": 0.0,
                    })
                    entry["call_seen" if opt_type == "CE" else "put_seen"] = True
                    if opt_type == "CE":
                        if ltp > 0:
                            entry["call_ltp"] = ltp
                        if oi > 0:
                            entry["call_oi"] = oi
                            entry["call_prev_oi"] = prev_oi
                        if vol > 0:
                            entry["call_volume"] = vol
                    else:
                        if ltp > 0:
                            entry["put_ltp"] = ltp
                        if oi > 0:
                            entry["put_oi"] = oi
                            entry["put_prev_oi"] = prev_oi
                        if vol > 0:
                            entry["put_volume"] = vol
                    entry["as_of"] = now_ist
                # Freshness: this token just got a WS snap-quote tick.
                self._opt_ws_last_update[token] = now_ist
                self._opt_first_tick.setdefault((index_name, expiry), now_ist)
                self._stock_opt_ws_fresh[opt_info["index"]] = now_ist
                continue

            # Stock futures tick in CASH mode -> futures OI/quote cache only.
            # It must NOT reach the candle builder, which runs on cash prices.
            if exch == EXCH_NSE_FO and not self.settings.use_futures_prices:
                fsym = self._fut_token_symbol.get(token)
                if fsym is not None:
                    fltp = px(tick, "last_traded_price")
                    if fltp > 0:
                        self._ws_fut[fsym] = {
                            "ltp": fltp,
                            "close": px(tick, "closed_price"),
                            "oi": float(tick.get("open_interest", 0) or 0),
                            "as_of": now_ist,
                        }
                    continue

            # Route by exchange: NSE cash and NFO tokens are separate number
            # spaces, so a bare token lookup could match the wrong instrument.
            if exch == EXCH_NSE_FO:
                symbol = self._fut_token_symbol.get(token)
            elif exch == EXCH_NSE_CM:
                symbol = self._token_symbol.get(token)
            else:
                symbol = self._fut_token_symbol.get(token) or self._token_symbol.get(token)
            if symbol is None:
                continue
            ltp = float(tick.get("last_traded_price", 0)) / 100.0  # paise -> rupees
            if ltp <= 0:
                continue

            # Bucket by the exchange clock. Drop anything the exchange stamped
            # outside the trading session (09:15-15:40, weekdays) -- this is what
            # eliminated the 02:00-06:00 IST junk candles from pre/post-market
            # quote packets. Fall back to the server clock only if the tick
            # lacks a timestamp (rare), still gated by the same window.
            minute_start = self._tick_minute_start(tick)
            if minute_start is None:
                minute_start = datetime.now(IST).replace(second=0, microsecond=0)
            t = minute_start.time()
            if not is_trading_day(minute_start.date()) or not (MARKET_OPEN <= t <= MARKET_CLOSE):
                if _holiday_trade(tick):
                    self.holiday_trades.add(symbol)
                continue

            # Use the day-open as the baseline when this is the first tick for
            # the symbol so the guard is active from tick 1, not tick 2.
            prev_ltp = self._last_price.get(symbol) or self._open_price.get(symbol)
            if prev_ltp and abs(ltp - prev_ltp) / prev_ltp > 0.20:
                rejects = self._spike_rejects.get(symbol, 0) + 1
                self._spike_rejects[symbol] = rejects
                # ponytail: 3-reject ceiling. <3 consecutive rejects -> treat as a
                # bad tick and drop. >=3 -> a sustained repricing (gap/news), so
                # accept and re-baseline instead of freezing the symbol forever.
                if rejects < 3:
                    logger.warning("spike rejected (%d): %s %.2f -> %.2f",
                                   rejects, symbol, prev_ltp, ltp)
                    continue
                logger.warning("spike guard: accepting %s after %d rejects (%.2f -> %.2f)",
                               symbol, rejects, prev_ltp, ltp)
            self._spike_rejects[symbol] = 0
            self._last_price[symbol] = ltp
            # Feed-gap detector: a silence of > WS_GAP_SECONDS between stock
            # price ticks in market hours means 1-min candles were missed; the
            # recovery worker re-fetches that window from getCandleData.
            prev_tick = self._last_price_tick_at
            self._last_price_tick_at = now_ist
            if (
                prev_tick is not None
                and (now_ist - prev_tick).total_seconds() > self.WS_GAP_SECONDS
                and dtime(9, 15) <= now_ist.time() <= dtime(15, 30)
                and prev_tick.date() == now_ist.date()
            ):
                self.ws_gaps.append((prev_tick, now_ist))
                logger.warning("WS price feed gap %s -> %s queued for candle recovery",
                               prev_tick.strftime("%H:%M:%S"), now_ist.strftime("%H:%M:%S"))
            # Exchange day quote for this symbol (official high/low/prev close),
            # read by fetch_day_high_low / stock-OI prices instead of REST.
            self._ws_quote[symbol] = {
                "ltp": ltp,
                "close": px(tick, "closed_price"),
                "high": px(tick, "high_price_of_the_day"),
                "low": px(tick, "low_price_of_the_day"),
                "as_of": now_ist,
            }
            # Exact SP: the 09:15-to-now candle is the exchange's own day
            # candle (day open/high/low + LTP). It is placed by the time of the
            # LAST TRADE (SNAP_QUOTE last_traded_timestamp), not the packet
            # time: a 09:19:59 trade whose packet lands at 09:20:00.3 is still
            # the 09:20 close (HINDPETRO 15 Dec: 388.50 vs Kite 388.20).
            cb = self.on_day_quote
            if cb is not None and minute_start is not None:
                xts = _trade_time(tick)
                if xts is not None:
                    try:
                        cb(symbol, xts, ltp,
                           px(tick, "open_price_of_the_day"),
                           px(tick, "high_price_of_the_day"),
                           px(tick, "low_price_of_the_day"))
                    except Exception:
                        logger.exception("on_day_quote failed for %s", symbol)
            if exch == EXCH_NSE_FO:  # futures mode: the price token IS the future
                self._ws_fut[symbol] = {
                    "ltp": ltp,
                    "close": px(tick, "closed_price"),
                    "oi": float(tick.get("open_interest", 0) or 0),
                    "as_of": now_ist,
                }
            # Seed the day-open from the AUTHORITATIVE field in the Quote-mode
            # (mode 2) tick, NOT the first tick's LTP. After a mid-session
            # restart the first tick arrives at the current price, so the old
            # setdefault(symbol, ltp) froze pct_change at ~0 for every stock.
            day_open = float(tick.get("open_price_of_the_day", 0) or 0) / 100.0
            if day_open > 0:
                self._open_price[symbol] = day_open
            else:
                self._open_price.setdefault(symbol, ltp)

            # Cumulative day-volume (contracts). Per-minute volume is the delta
            # from this symbol's cumulative at the start of the current minute.
            cum_vol = float(tick.get("volume_trade_for_the_day", 0) or 0)
            self._cum_vol[symbol] = cum_vol

            # _building is also read/mutated by flush_stale_building on the event
            # loop, so guard every access with the lock (uncontended, ~ns).
            with self._building_lock:
                agg = self._building.get(symbol)
                if agg is None or agg["start"] != minute_start:
                    # New minute: flush the previous candle.
                    if agg is not None:
                        self._flush_minute(symbol, agg)
                    self._building[symbol] = {
                        "start": minute_start, "o": ltp, "h": ltp, "l": ltp, "c": ltp,
                        "vol_open": cum_vol,   # cumulative day-volume at minute open
                        "vol_last": cum_vol,
                    }
                else:
                    agg["h"] = max(agg["h"], ltp)
                    agg["l"] = min(agg["l"], ltp)
                    agg["c"] = ltp
                    agg["vol_last"] = cum_vol

    # A live chain is usable once the stream has quoted this share of its
    # contracts. Angel sends one quote per contract right after subscribing, so a
    # (re)start needs a minute or two; what it had by then used to be stored as if
    # it were the whole chain (23 Dec 2026 15:40: NIFTY PCR 0.25, call OI -87%).
    OPT_MIN_COVERAGE = 0.98
    # After this long the burst is over: contracts still silent are just not
    # being quoted, so slightly less is accepted instead of polling REST all day.
    OPT_SETTLED_COVERAGE = 0.90
    OPT_SETTLE_SECONDS = 240
    OPT_CONNECT_SECONDS = 150   # login + connect + subscribe, before the first quote

    def _opt_expected_counts(self) -> dict[tuple[str, str], int]:
        """(index, expiry) -> how many option contracts the feed subscribes for it."""
        tokens = getattr(self, "_opt_token_map", None) or {}
        cached = getattr(self, "_opt_expected_cache", None)
        if cached is None or cached[0] is not tokens or cached[1] != len(tokens):
            counts: dict[tuple[str, str], int] = {}
            for m in list(tokens.values()):
                k = (m.get("index"), m.get("expiry"))
                counts[k] = counts.get(k, 0) + 1
            cached = self._opt_expected_cache = (tokens, len(tokens), counts)
        return cached[2]

    def option_chain_warming(self, index: str) -> bool:
        """True while a (re)started feed is still delivering this chain's first quotes:
        worth waiting for, instead of asking REST for the whole chain."""
        started = getattr(self, "_ws_started_at", None)
        if started is None or not any(i == index for i, _ in list(self._opt_expected_counts())):
            return False
        firsts = [t for (i, _), t in list(self._opt_first_tick.items()) if i == index]
        if not firsts:  # connected (or connecting), nothing quoted yet
            return time.monotonic() - started < self.OPT_CONNECT_SECONDS
        return (
            (datetime.now(IST) - max(firsts)).total_seconds() < self.OPT_SETTLE_SECONDS
            and self.get_live_option_chain(index) is None
        )

    def get_live_option_chain(self, index: str) -> dict | None:
        """The index's nearest-expiry chain from the RAM cache; None when it is stale or
        still incomplete (see OPT_MIN_COVERAGE), so callers wait or use REST."""
        with self._opt_cache_lock:
            if not self._live_opt_chain_cache:
                return None

            today = datetime.now(IST).date()
            exp_map: dict[str, list[dict]] = {}
            newest: dict[str, datetime] = {}
            seen: dict[str, int] = {}
            for (idx, expiry, strike), data in self._live_opt_chain_cache.items():
                if idx != index or _expiry_date(expiry) < today:
                    continue
                ts = data.get("as_of")
                if ts and (expiry not in newest or ts > newest[expiry]):
                    newest[expiry] = ts
                seen[expiry] = seen.get(expiry, 0) + bool(data.get("call_seen")) + bool(data.get("put_seen"))
                exp_map.setdefault(expiry, []).append({
                    "strike": data.get("strike", 0.0),
                    "call_oi": data.get("call_oi", 0.0),
                    "put_oi": data.get("put_oi", 0.0),
                    "call_ltp": data.get("call_ltp", 0.0),
                    "put_ltp": data.get("put_ltp", 0.0),
                    "call_volume": data.get("call_volume", 0.0),
                    "put_volume": data.get("put_volume", 0.0),
                    # Exchange-implied prev close OI; None when the tick had no usable %.
                    "call_prev_oi": data.get("call_prev_oi"),
                    "put_prev_oi": data.get("put_prev_oi"),
                })

            if not exp_map:
                return None

            # Nearest by DATE: a string sort put "05JAN2027" before "08DEC2026".
            expiry = min(exp_map, key=_expiry_date)
            now = datetime.now(IST)
            as_of = newest.get(expiry)
            # A dead socket leaves the cache frozen; let the caller use REST.
            if as_of is None or (now - as_of).total_seconds() > self.STALE_SECONDS:
                return None
            expected = self._opt_expected_counts().get((index, expiry), 0)
            if expected:
                first = self._opt_first_tick.get((index, expiry))
                settled = first is not None and (now - first).total_seconds() >= self.OPT_SETTLE_SECONDS
                need = self.OPT_SETTLED_COVERAGE if settled else self.OPT_MIN_COVERAGE
                if seen[expiry] < need * expected:
                    return None
                if first is not None and (index, expiry) not in self._opt_complete:
                    self._opt_complete.add((index, expiry))
                    logger.info("Live option chain complete: %s %s, %d of %d contracts quoted after %.0f s",
                                index, expiry, seen[expiry], expected, (now - first).total_seconds())
                    if index in sensex_oi.INDICES:
                        logger.info("%s OI: not counting the OI sent for %d contracts that never traded (%.0f in all)",
                                    index, *self._sensex_oi.left_over())
            strikes = sorted(exp_map[expiry], key=lambda r: r["strike"])
            # The index's own spot tick arrives on the same feed (0 here made the
            # lowest strike the ATM until the index board was filled again).
            spot = self._last_price.get(index) or (getattr(self, "_ws_index", {}).get(index) or {}).get("ltp", 0.0)

            return {
                "index": index,
                "expiry": expiry,
                "spot": spot,
                "strikes": strikes,
                "as_of": as_of.isoformat(),
            }

    # A futures read is part of a page poll: give up on a parked pool instead
    # of waiting out its 60s cooldown (the page keeps its last good value).
    _FUT_CALL_TIMEOUT_S = 15.0  # room for the 750 ms REST queue

    async def _fut_call(self, op: str, fn):
        """Page-request REST call: bounded wait, ONE retry on a throttle/timeout
        (a single AB1021 used to blank the futures panel for that poll)."""
        last: BaseException | None = None
        for attempt in range(2):
            try:
                return await asyncio.wait_for(
                    self._general_pool.execute(op, fn, retry_on_rate_limit=False, priority=0),
                    timeout=self._FUT_CALL_TIMEOUT_S,
                )
            except (Exception, asyncio.TimeoutError) as e:  # noqa: BLE001
                last = e
                if attempt == 0:
                    await asyncio.sleep(1.5)
        raise last  # type: ignore[misc]

    async def _index_future(self, index: str, opt_expiry: str) -> dict | None:
        """The index future of an option expiry: that month's contract, else the first
        one expiring after it."""
        underlying, exchange = self._OPT_UNDERLYING.get(index, ("", "NFO"))
        today = datetime.now(IST).date()
        target = _expiry_date(opt_expiry) if opt_expiry else today
        exp = lambda s: _expiry_date(s.get("expiry", ""))
        rows = (await self._index_contracts()).get((exchange, "FUTIDX", underlying), {})
        futs = sorted((s for lst in rows.values() for s in lst if exp(s) >= today), key=exp)
        if not futs:
            return None
        same = [s for s in futs if (exp(s).year, exp(s).month) == (target.year, target.month)]
        later = [s for s in futs if exp(s) >= target]
        return (same or later or futs)[0]

    async def fetch_index_futures(self, index: str, opt_expiry: str, day) -> dict:
        """Index futures + spot quote and the futures' 3-min series for `day`.

        The contract is the nearest FUTIDX expiring on/after the option expiry
        (the selected expiry's month). Returns {symbol, expiry, ltp, prev_close,
        spot_ltp, spot_prev_close, series: [{t: "HH:MM", ltp, open?}]}; `ltp` is the
        last price of that 3-min bucket, `open` its first (REST candles only).
        prev closes are Angel's `close` field, 0 when unknown: the PREVIOUS close
        only until today's own close is set (see services.oi_buildup.record_prev_closes).
        """
        from app.core.indices import INDICES

        _, exchange = self._OPT_UNDERLYING.get(index, ("", "NFO"))
        today = datetime.now(IST).date()
        fut = await self._index_future(index, opt_expiry)
        if fut is None:
            return {}
        spot = INDICES.get(index, {})
        tokens: dict[str, list[str]] = {exchange: [str(fut["token"])]}
        if spot:
            tokens.setdefault(spot["exchange"], []).append(spot["token"])
        fut_tok = str(fut["token"])
        is_today = day == today
        # 1) Live prices from the WebSocket (index futures + index spot are
        #    streamed). Only what the stream lacks is asked from REST, so a
        #    throttled REST pool no longer blanks the page's futures/spot.
        ws_fut, ws_series = self._idx_fut_ws(fut_tok) if is_today else (None, {})
        ws_spot = self._fresh(getattr(self, "_ws_index", {})).get(index) if is_today else None
        fq: dict = {"ltp": ws_fut["ltp"], "close": ws_fut.get("close", 0.0)} if ws_fut else {}
        sq: dict = {"ltp": ws_spot["ltp"], "close": ws_spot.get("close", 0.0)} if ws_spot else {}
        if not hasattr(self, "_fut_close_cache"):
            self._fut_close_cache, self._fut_series_cache, self._fut_series_retry_at = {}, {}, {}
        closes = self._fut_close_cache.get((fut_tok, day)) or {}
        if not fq.get("close") and closes.get("fut"):
            fq["close"] = closes["fut"]
        if not sq.get("close") and closes.get("spot"):
            sq["close"] = closes["spot"]
        live = bool(fq.get("ltp")) and bool(sq.get("ltp"))
        if not (fq.get("ltp") and fq.get("close") and sq.get("ltp") and sq.get("close")):
            # Quote and 3-min series are fetched independently and fail fast on a
            # throttle (no 60s pool wait inside a page request): one failing must
            # not blank the other, and a slow answer stalled the whole page poll.
            try:
                md = await self._fut_call(
                    "getMarketData", lambda c: c.getMarketData(mode="FULL", exchangeTokens=tokens))
                quotes = {str(d.get("symbolToken")): d for d in ((md or {}).get("data") or {}).get("fetched") or []}
                rfq, rsq = quotes.get(fut_tok, {}), quotes.get(spot.get("token"), {})
                for dst, src in ((fq, rfq), (sq, rsq)):
                    for k in ("ltp", "close"):
                        if not dst.get(k) and float(src.get(k) or 0) > 0:
                            dst[k] = float(src.get(k))
                if fq.get("close") or sq.get("close"):
                    self._fut_close_cache[(fut_tok, day)] = {
                        "fut": float(fq.get("close") or 0), "spot": float(sq.get("close") or 0)}
            except (Exception, asyncio.TimeoutError) as e:  # noqa: BLE001 -- degrade to series-only
                logger.warning("futures quote failed for %s: %r", index, e)

        # 2) 3-min series: the buckets the stream saw, REST candles only for the
        #    ones it missed (a restart), at most once per ~90s per contract; a
        #    failed read waits 60s. Reading them on every refresh spent the Angel
        #    budget the collectors need, for prices already in memory.
        key = (fut_tok, day)
        mono = time.monotonic()
        hit = self._fut_series_cache.get(key)
        candles: dict[str, tuple[float, float]] = dict(hit[1]) if hit else {}
        now = datetime.now(IST)
        done = min(940, now.hour * 60 + now.minute) if is_today else 940  # F&O trade until 15:40
        missing = any(
            f"{m // 60:02d}:{m % 60:02d}" not in candles and f"{m // 60:02d}:{m % 60:02d}" not in ws_series
            for m in range(555, done - 2, 3)  # completed buckets only
        )
        if missing and not (hit and hit[0] > mono) and mono >= self._fut_series_retry_at.get(key, 0.0):
            params = {
                "exchange": exchange, "symboltoken": fut_tok, "interval": "THREE_MINUTE",
                "fromdate": f"{day:%Y-%m-%d} 09:15", "todate": f"{day:%Y-%m-%d} 15:40",
            }
            try:
                r = await self._fut_call("getCandleData", lambda c: c.getCandleData(params))
                ok = isinstance(r, dict) and r.get("status") is not False
                rows = (r.get("data") or []) if ok else []
                got = {ts[11:16]: (float(o), float(c)) for ts, o, _h, _l, c, *_ in rows}
                if got:
                    candles = got
                    self._fut_series_cache[key] = (mono + (90.0 if is_today else 3600.0), got)
                else:
                    self._fut_series_retry_at[key] = mono + 60.0
            except (Exception, asyncio.TimeoutError) as e:  # noqa: BLE001 -- degrade to quote-only
                self._fut_series_retry_at[key] = mono + 60.0
                logger.warning("futures 3-min series failed for %s: %r", index, e)
        series = {t: {"t": t, "ltp": v} for t, v in ws_series.items()}
        # A REST candle wins where both exist, except in the bucket it was read in
        # (that candle was still forming).
        newest = max(candles, default="")
        series.update({t: {"t": t, "ltp": c, "open": o} for t, (o, c) in candles.items()
                       if t != newest or t not in series})
        return {
            "symbol": fut.get("symbol"),
            "expiry": fut.get("expiry"),
            "ltp": float(fq.get("ltp") or 0),
            "prev_close": float(fq.get("close") or 0),
            "spot_ltp": float(sq.get("ltp") or 0),
            "spot_prev_close": float(sq.get("close") or 0),
            # True when futures and spot prices are straight from the live stream.
            "live": live,
            "series": [series[t] for t in sorted(series)],
        }

    def index_day_closes(self, index: str) -> dict:
        """Previous closes carried by today's live stream for one index:
        {"spot": close, "fut": {EXPIRY: close}}; 0 / absent when nothing ticked."""
        today = datetime.now(IST).date()
        ticked = lambda q: bool(q) and q.get("as_of") is not None and q["as_of"].date() == today
        spot = self._ws_index.get(index)
        fut: dict[str, float] = {}
        with self._idx_fut_lock:
            for tok, m in self._idx_fut_token_map.items():
                q = self._ws_idx_fut.get(tok)
                if m.get("index") == index and ticked(q) and q.get("close"):
                    fut[str(m.get("expiry") or "").upper()] = float(q["close"])
        return {"spot": float(spot.get("close") or 0) if ticked(spot) else 0.0, "fut": fut}

    async def futures_prev_close(self, index: str, opt_expiry: str, day) -> float:
        """Close of the index future's last daily candle before `day` (0 = unknown).

        For when the live stream's own previous close was not kept for that day."""
        fut = await self._index_future(index, opt_expiry)
        if fut is None:
            return 0.0
        _, exchange = self._OPT_UNDERLYING.get(index, ("", "NFO"))
        params = {
            "exchange": exchange, "symboltoken": str(fut["token"]), "interval": "ONE_DAY",
            "fromdate": f"{day - timedelta(days=10):%Y-%m-%d} 09:15", "todate": f"{day:%Y-%m-%d} 15:40",
        }
        r = await self._fut_call("getCandleData", lambda c: c.getCandleData(params))
        rows = (r.get("data") or []) if isinstance(r, dict) and r.get("status") is not False else []
        before = [row for row in rows if str(row[0])[:10] < day.isoformat()]
        return float(before[-1][4]) if before else 0.0

    async def prev_day_oi(self, index: str, expiry: str) -> dict[float, dict]:
        """Previous trading day's closing OI per strike, from Angel's historical
        OI API (exchange data, same contracts). {strike: {call_oi, put_oi}}.

        One getOIData call per contract, so callers cache it per (index,
        expiry, day). Contracts with no prior-day row (newly listed) map to 0.
        """
        scrips = await self._get_scrip_master()
        underlying, exchange = self._OPT_UNDERLYING.get(index, ("", "NFO"))
        today = datetime.now(IST).date()
        start = (today - timedelta(days=10)).strftime("%Y-%m-%d 09:15")
        end = today.strftime("%Y-%m-%d 15:30")
        out: dict[float, dict] = {}
        last_day = None
        # Per-contract results survive a failed attempt, so a retry only asks
        # for the contracts still missing (a full restart re-spent ~300 calls
        # every 10 min and starved every other REST user).
        memo = getattr(self, "_prev_oi_memo", None)
        if memo is None or memo.get("day") != today:
            memo = self._prev_oi_memo = {"day": today}
        # Angel answers getOIData for BFO (SENSEX) options with AB1012 for every
        # contract, so a full pass spent ~300 calls of the shared general-pool
        # budget per expiry for nothing (and starved the stock-OI sweep). Probe a
        # few contracts first; if none has rows, give up for the day.
        unsupported_key = f"unsupported:{exchange}:{index}:{expiry}"
        if memo.get(unsupported_key):
            return {}
        probed = with_rows = 0
        for s in scrips:
            if (s.get("exch_seg") != exchange or s.get("instrumenttype") != "OPTIDX"
                    or s.get("name") != underlying or s.get("expiry", "").upper() != expiry.upper()):
                continue
            side = "call_oi" if s["symbol"].endswith("CE") else "put_oi" if s["symbol"].endswith("PE") else None
            if side is None:
                continue
            tok = str(s["token"])
            key = f"{exchange}:{tok}"
            if key in memo:
                prior = memo[key]
            else:
                # General pool: ~300 calls here must not eat the OI pool's budget.
                resp = await self._general_pool.execute(
                    "getOIData",
                    lambda c, tok=tok: c.getOIData({
                        "exchange": exchange, "symboltoken": tok,
                        "interval": "ONE_DAY", "fromdate": start, "todate": end,
                    }),
                )
                # AB1012 is Angel's answer for a contract with no OI rows in the
                # range (listed later / never traded): same as an empty answer.
                no_rows = isinstance(resp, dict) and resp.get("errorcode") == "AB1012"
                # Any other failure must not become "prev OI = 0" (change = full
                # OI): fail the baseline so the caller retries the rest later.
                if not no_rows and (not isinstance(resp, dict) or resp.get("status") is False):
                    raise RuntimeError(f"getOIData failed for {s['symbol']}: {resp!r:.200}")
                prior = [
                    r for r in ((resp.get("data") or []) if not no_rows else [])
                    if datetime.fromisoformat(r["time"]).date() < today
                ][-1:]
                memo[key] = prior
                probed += 1
                with_rows += 0 if no_rows else 1
                if exchange == "BFO" and probed >= 5 and with_rows == 0:
                    memo[unsupported_key] = True
                    logger.warning(
                        "getOIData returns no rows for %s %s (BFO); skipping prev-day OI for today",
                        index, expiry,
                    )
                    return {}
            strike = float(s["strike"]) / 100.0
            out.setdefault(strike, {"call_oi": 0.0, "put_oi": 0.0})[side] = (
                float(prior[-1]["oi"]) if prior else 0.0
            )
            if prior:
                day = datetime.fromisoformat(prior[-1]["time"]).date()
                last_day = day if last_day is None or day > last_day else last_day
        if last_day is not None:
            self.prev_oi_date[f"{index}:{expiry}"] = last_day
        return out

    # Stock-option OI read from the WS snap-quote RAM cache (free, no REST cost).
    # Returns None when the symbol has no WS option data or it's stale (> STALE_SECONDS),
    # so the caller falls back to REST for that symbol.
    STALE_SECONDS = 120
    WS_TOKEN_LIMIT = 1000  # Angel SmartWebSocketV2: max tokens per connection

    def get_live_stock_option_chain(self, symbol: str) -> dict | None:
        """Aggregate per-strike Call/Put OI from the WS snap-quote cache for one stock.

        Returns {symbol, expiry, strikes:[{strike, call_oi, put_oi, call_ltp, put_ltp, lot}]}
        or None when there is no WS data for this symbol or it is stale.
        """
        now = datetime.now(IST)
        fresh = self._stock_opt_ws_fresh.get(symbol)
        if fresh is None or (now - fresh).total_seconds() > self.STALE_SECONDS:
            return None
        with self._opt_cache_lock:
            if not self._live_opt_chain_cache:
                return None
            chain = self._stk_opt_chains.get(symbol)
            expiry = chain.get("expiry") if chain else ""
            lot_by_strike: dict[float, int] = {}
            if chain:
                for r in chain["rows"]:
                    lot_by_strike.setdefault(r["strike"], int(r.get("lot") or 1))
            strikes = []
            for (idx, exp, strike), data in self._live_opt_chain_cache.items():
                if idx != symbol:
                    continue
                lot = lot_by_strike.get(strike, 1)
                strikes.append({
                    "strike": float(data.get("strike", strike) or strike),
                    "call_oi": float(data.get("call_oi", 0) or 0),
                    "put_oi": float(data.get("put_oi", 0) or 0),
                    "call_ltp": float(data.get("call_ltp", 0) or 0),
                    "put_ltp": float(data.get("put_ltp", 0) or 0),
                    "lot": lot,
                })
            if not strikes:
                return None
            return {"symbol": symbol, "expiry": expiry, "strikes": strikes}

    def _flush_minute(self, symbol: str, agg: dict) -> None:
        # Per-minute volume = cumulative at last tick - cumulative at first tick
        # of the minute. Clamp to >= 0 (guards against a mid-minute restart where
        # vol_open was seeded from a later cumulative than vol_last).
        volume = max(0.0, agg.get("vol_last", 0.0) - agg.get("vol_open", 0.0))
        candle = Candle(
            symbol=symbol,
            start=agg["start"],
            end=agg["start"] + timedelta(minutes=1),
            open=agg["o"], high=agg["h"], low=agg["l"], close=agg["c"],
            volume=volume,
        )
        # Thread-safe handoff: the WS callback runs on a background thread, so
        # schedule the put on the loop that owns the queue.
        loop = self._loop
        if loop is None:
            return
        loop.call_soon_threadsafe(self._candle_queue.put_nowait, candle)

    IDLE_FLUSH_GRACE_SECONDS = 5

    def flush_stale_building(self, now: datetime) -> int:
        """Flush any in-progress candle whose minute has already closed.

        The tick path only flushes minute X when a tick for X+1 arrives. A sparse
        stock that doesn't tick every minute would leave its just-closed candle
        stuck in _building (SP/CZ then run a minute behind for it), and the final
        15:29 candle never closes because no 15:30 tick follows. A periodic caller
        (event loop) invokes this to flush every minute that the clock has passed.
        Shares _building_lock with the WS tick path so the two never double-flush
        or race the dict.
        """
        # Wait a few seconds past the minute before closing it: on a slow CPU
        # the WS thread is still working through that minute's last ticks.
        # (Ticks that come even later now MERGE into the stored minute, so this
        # only cuts down how often that happens.)
        cutoff = now.astimezone(IST) - timedelta(minutes=1, seconds=self.IDLE_FLUSH_GRACE_SECONDS)
        with self._building_lock:
            due = [(sym, agg) for sym, agg in self._building.items()
                   if agg["start"] <= cutoff]
            for sym, _ in due:
                del self._building[sym]
            for sym, agg in due:
                self._flush_minute(sym, agg)
        return len(due)

    async def stream_minute_candles(self) -> AsyncIterator[Candle]:
        """Login, subscribe, and yield 1-minute candles from the queue.

        The WebSocket runs in a background thread (SDK is blocking); ticks are
        marshalled onto an asyncio queue this coroutine drains.
        """
        self._loop = asyncio.get_running_loop()
        while self.contracts_missing:
            try:
                await self.load_instruments()
            except Exception as exc:
                logger.warning("Contract file still not available (%s); next try in %d s", exc, self.SCRIP_RETRY_SECONDS)
                await asyncio.sleep(self.SCRIP_RETRY_SECONDS)
        if not self._instruments:
            await self.load_instruments()
        if not hasattr(self, "_opt_chains") or self._opt_chains is None:
            await self._ensure_option_index()
        if not self._stk_opt_chains:
            await self._ensure_stock_option_index()

        # SmartWebSocketV2.connect() BLOCKS forever (runs the WS loop), so it
        # must run in its own daemon thread -- NOT awaited. The runner supervises
        # the socket: it logs in, connects, and when connect() returns (the
        # socket died) it re-logs-in and reconnects with backoff. Login lives
        # inside the runner (not here) so a startup login failure retries instead
        # of raising out of this generator and killing the consumer task.
        self._ws_stop = False
        self._start_ws()

        while True:
            candle = await self._candle_queue.get()
            yield candle

    # --- WebSocket feed: multi-account, multi-connection ---------------------

    def _ws_accounts(self) -> list[dict[str, str]]:
        """Accounts the feed may open sockets on, primary first."""
        s = self.settings
        accounts = s.angel_accounts if s.angel_ws_multi_account else s.angel_accounts[:1]
        if not accounts:
            raise RuntimeError(
                "Angel One credentials missing. Set ANGEL_* in .env, "
                "or run with REPLAY_MODE=true."
            )
        return accounts

    def _ws_groups(self) -> list[SubGroup]:
        """Everything the feed wants live, in priority order.

        1. stock price tokens (cash, or futures in futures mode) -> candles/SP/CZ
        2. index spot quotes -> index board, sector scope, option-chain spot
        3. stock futures (cash mode) -> futures OI build-up, no REST poll
        4. index option chains, WHOLE chains only, nearest expiry -> OI pages
        """
        s = self.settings
        groups: list[SubGroup] = []
        if s.use_futures_prices:
            groups.append(SubGroup("stocks(fut)", MODE_SNAP, EXCH_NSE_FO,
                                   [i.fut_token for i in self._instruments if i.fut_token], isolated=True))
        else:
            groups.append(SubGroup("stocks(cash)", MODE_SNAP, EXCH_NSE_CM,
                                   [i.token for i in self._instruments if i.token], isolated=True))
        if s.angel_ws_indices:
            from app.core.indices import INDICES
            nse = [m["token"] for m in INDICES.values() if m.get("exchange") == "NSE"]
            bse = [m["token"] for m in INDICES.values() if m.get("exchange") == "BSE"]
            groups.append(SubGroup("indices(NSE)", MODE_QUOTE, EXCH_NSE_CM, nse, isolated=True))
            groups.append(SubGroup("indices(BSE)", MODE_QUOTE, EXCH_BSE_CM, bse, isolated=True))
        if s.angel_ws_futures_oi and not s.use_futures_prices:
            groups.append(SubGroup("futures-oi", MODE_SNAP, EXCH_NSE_FO,
                                   [i.fut_token for i in self._instruments if i.fut_token]))
        by_index: dict[str, list[tuple[str, str]]] = {}
        for t, meta in list(self._opt_token_map.items()):
            by_index.setdefault(meta.get("index", ""), []).append((t, meta.get("exchange", "")))
        for idx in self._OPT_UNDERLYING:
            toks = by_index.get(idx, [])
            for ex in ("NFO", "BFO"):
                part = [t for t, e in toks if e == ex]
                if part:
                    groups.append(SubGroup(f"options:{idx}", MODE_SNAP, EXCHANGE_TYPE[ex], part, whole=True))
        # Index futures for the OI build-up page. Last on purpose: they only use
        # capacity left after everything above, so they never push data out.
        for ex in ("NFO", "BFO"):
            part = [t for t, m in list(self._idx_fut_token_map.items()) if m.get("exchange") == ex]
            if part:
                groups.append(SubGroup(f"index-futures({ex})", MODE_QUOTE, EXCHANGE_TYPE[ex], part))
        return groups

    # A slot whose connect never opens this many times in a row is treated as
    # refused (usually "Connection Limit Exceeded": the account's 3 sockets are
    # in use elsewhere) and its data moves to the slots that work.
    WS_REFUSE_AFTER = 2
    # How long a refused slot waits before probing whether Angel has a free
    # socket for it again.
    WS_REFUSED_PROBE_SECONDS = 180
    # Probe only after the feed has been calm this long: right after a re-plan
    # our own sockets are reconnecting, and a probe would just grab a spot one
    # of them is about to take back (endless swapping, no new capacity).
    WS_SETTLE_SECONDS = 60

    def _ws_total_slots(self) -> int:
        return len(self._ws_sessions) * max(1, self.settings.angel_ws_connections_per_account)

    def _ws_refused_now(self) -> frozenset[int]:
        with self._ws_refused_lock:
            return frozenset(self._ws_refused)

    def _ws_shard_index(self, slot: int) -> int | None:
        return ws_shard_for_slot(slot, self._ws_total_slots(), self._ws_refused_now())

    def _ws_can_probe(self, slot: int) -> bool:
        """A refused slot may test for a free socket only when it would prove
        REAL spare capacity: the feed is settled and every data-carrying slot
        of the same account already holds an open socket."""
        if time.monotonic() - self._ws_last_rebalance < self.WS_SETTLE_SECONDS:
            return False
        per_acct = max(1, self.settings.angel_ws_connections_per_account)
        acct = slot // per_acct
        try:
            shards = len(self._ws_plan().shards)
        except Exception:
            return False
        for k in range(acct * per_acct, (acct + 1) * per_acct):
            idx = self._ws_shard_index(k)
            if idx is not None and idx < shards and k not in self._ws_open_slots:
                return False
        return True

    def _ws_rebalance(self, reason: str, skip_slot: int | None = None) -> None:
        """Drop the open sockets so every working slot re-plans and subscribes
        its NEW shard (the set of working slots changed)."""
        self._ws_last_rebalance = time.monotonic()
        clients = [(k, ws) for k, ws in list(self._ws_clients.items()) if k != skip_slot]
        logger.warning("WS rebalance (%s): re-planning %d connection(s); refused slots: %s",
                       reason, len(clients), sorted(self._ws_refused_now()) or "none")
        for _k, ws in clients:
            try:
                ws.close_connection()
            except Exception:  # pragma: no cover - already closed
                pass

    def _ws_probe(self, slot: int, session: WsAccountSession) -> bool:
        """Open and immediately close one socket: True if Angel accepted it."""
        from SmartApi.smartWebSocketV2 import SmartWebSocketV2  # type: ignore

        try:
            auth, feed = session.tokens()
        except Exception:
            return False
        ws = make_ws(SmartWebSocketV2, auth, session.api_key, session.client_id, feed)
        opened = {"ok": False}

        def on_open(_ws, _client=ws):
            opened["ok"] = True
            try:
                _client.close_connection()
            except Exception:  # pragma: no cover
                pass

        ws.on_open = on_open
        ws.on_data = lambda *_: None
        ws.on_error = lambda *_: None
        ws.on_close = lambda *_a: None
        try:
            ws.connect()   # returns once closed (by on_open) or refused
        except Exception:
            pass
        return opened["ok"]

    def _ws_plan(self):
        s = self.settings
        # only the slots Angel is actually accepting carry data
        slots = max(0, self._ws_total_slots() - len(self._ws_refused_now()))
        per_conn = max(1, min(s.angel_ws_tokens_per_connection, self.WS_TOKEN_LIMIT))
        plan = plan_ws_shards(self._ws_groups(), slots, per_conn)
        sig = (tuple(plan.included), tuple(plan.skipped), plan.total, len(plan.shards))
        if sig != self._ws_last_plan_log:
            self._ws_last_plan_log = sig
            logger.info(
                "WS plan: %d tokens on %d/%d connection(s) across %d account(s); live: %s",
                plan.total, len(plan.shards), slots, len(self._ws_sessions),
                ", ".join(plan.included) or "none",
            )
            if plan.skipped:
                logger.warning("WS plan: no room for %s (served via REST)", ", ".join(plan.skipped))
        return plan

    def _start_ws(self) -> None:
        """Start one supervised thread per connection slot (idempotent)."""
        if self._ws_threads_started:
            return
        self._ws_sessions = [WsAccountSession(a) for a in self._ws_accounts()]
        self._ws_gen += 1
        self._ws_started_at = time.monotonic()
        gen = self._ws_gen
        per_acct = max(1, self.settings.angel_ws_connections_per_account)
        for a_idx, sess in enumerate(self._ws_sessions):
            for c in range(per_acct):
                slot = a_idx * per_acct + c
                threading.Thread(
                    target=self._run_ws_slot, args=(slot, sess, gen), daemon=True,
                    name=f"angel-ws-{sess.name}-{c}",
                ).start()
        threading.Thread(target=self._run_latest_drain, args=(gen,), daemon=True,
                         name="angel-ws-drain").start()
        self._ws_threads_started = True

    def _run_ws_forever(self) -> None:
        """Back-compat entry point: start every WS connection thread."""
        self._start_ws()

    def _run_ws_slot(self, slot: int, session: WsAccountSession, gen: int = 0) -> None:
        """Supervised lifecycle of ONE connection: login -> connect -> reconnect.

        Angel drops sockets on network blips and session expiry. The SDK's own
        retry is disabled (see angel_ws.make_ws) so this loop is the ONLY thing
        that reconnects -- one socket per slot, never a hidden second one. Each (re)connect recomputes
        the deterministic plan and subscribes this slot's shard, so a futures
        roll or option-index refresh is picked up on the next reconnect. A slot
        with nothing to carry opens no socket (it does not use up one of the
        account's 3 connections) and re-checks once a minute.
        """
        from SmartApi.smartWebSocketV2 import SmartWebSocketV2  # type: ignore
        import time as _time

        backoff = 2
        force_login = False
        never_opened = 0   # consecutive connects that Angel did not accept
        # Stagger the first connects: 6 sockets opening in the same second
        # look like a burst to Angel's gateway.
        _time.sleep(2.0 * slot)
        while not self._ws_stop and gen == self._ws_gen:
            if slot in self._ws_refused_now():
                # Refused: carry nothing, probe now and then; on success rejoin
                # and let every slot re-plan so this one gets a shard again.
                _time.sleep(self.WS_REFUSED_PROBE_SECONDS)
                if self._ws_stop or gen != self._ws_gen:
                    break
                if self._ws_can_probe(slot) and self._ws_probe(slot, session):
                    with self._ws_refused_lock:
                        self._ws_refused.discard(slot)
                    self._ws_rebalance(f"slot {slot} accepted again")
                continue
            try:
                plan = self._ws_plan()
                idx = self._ws_shard_index(slot)
            except Exception:
                logger.exception("WS slot %d: planning failed", slot)
                _time.sleep(30)
                continue
            if idx is None or idx >= len(plan.shards):
                _time.sleep(60)
                continue
            try:
                auth, feed = session.tokens(force=force_login)
            except Exception as e:
                logger.error("WS slot %d login failed: %s; retrying in %ss", slot, e, backoff)
                _time.sleep(backoff)
                backoff = min(backoff * 2, 60)
                continue

            ws = make_ws(SmartWebSocketV2, auth, session.api_key, session.client_id, feed)
            self._ws_clients[slot] = ws
            if slot == 0:
                self._ws = ws  # legacy attribute

            opened = {"ok": False}

            def on_open(_ws, _slot=slot, _client=ws):
                nonlocal backoff
                opened["ok"] = True
                self._ws_open_slots.add(_slot)
                backoff = 2  # connected cleanly -> reset the reconnect backoff
                shard = self._ws_plan().shards
                k_idx = self._ws_shard_index(_slot)
                if k_idx is None or k_idx >= len(shard):
                    return
                frames = subscribe_frames(shard[k_idx], self.settings.angel_ws_subscribe_chunk)
                n = 0
                for k, (mode, token_list) in enumerate(frames):
                    _client.subscribe(f"tp{_slot:02d}m{mode}{k:03d}"[:10], mode, token_list)
                    n += sum(len(x["tokens"]) for x in token_list)
                logger.info("WS slot %d (%s): subscribed %d tokens in %d frame(s) [shard %d]",
                            _slot, session.name, n, len(frames), k_idx)

            # The option / futures maps this reads are refreshed daily, so
            # rebuild it on every connect, together with the plan.
            self._set_priority_keys()
            ws.on_open = on_open
            ws.on_data = lambda _, msg: self._on_tick([msg])
            # connect() hands self._on_data to websocket-client, so this takes
            # the raw packet before the SDK decodes it (2 = binary frame).
            # Shard 0 carries the stock prices, so it is read most often.
            pause = self.STOCK_READ_SECONDS if idx == 0 else self.OTHER_READ_SECONDS
            ws._on_data = lambda app, data, kind, _cont, _p=pause: self._on_ws_data(app, data, kind, _p)
            ws.on_error = lambda _, e, _slot=slot: logger.error("WS slot %d error: %s", _slot, e)
            ws.on_close = lambda _ws, *a, _slot=slot: logger.warning("WS slot %d closed; reconnecting", _slot)

            try:
                logger.info("WS slot %d (%s) connecting", slot, session.name)
                ws.connect()   # blocks until the socket closes
            except Exception as e:
                logger.error("WS slot %d connect crashed: %s", slot, e)
            self._ws_open_slots.discard(slot)

            if self._ws_stop or gen != self._ws_gen:
                break
            if opened["ok"]:
                never_opened = 0
            else:
                never_opened += 1
                if never_opened >= self.WS_REFUSE_AFTER:
                    never_opened = 0
                    self._ws_clients.pop(slot, None)
                    with self._ws_refused_lock:
                        self._ws_refused.add(slot)
                    logger.warning(
                        "WS slot %d (%s): refused %d times in a row (account's socket limit "
                        "likely used elsewhere); moving its data to working connections",
                        slot, session.name, self.WS_REFUSE_AFTER,
                    )
                    self._ws_rebalance(f"slot {slot} refused", skip_slot=slot)
                    continue
            # Re-login before reconnecting so an expired session (midnight
            # logout, token expiry) can't keep the socket dead. The session
            # dedupes: sibling sockets dropping together share one login.
            force_login = True
            logger.warning("WS slot %d disconnected; reconnecting in %ss", slot, backoff)
            _time.sleep(backoff)
            backoff = min(backoff * 2, 60)

    def _ws_option_tokens(self, room: int) -> tuple[list[str], list[str], list[str]]:
        """Option tokens to subscribe within `room` WS slots: (nfo, bfo, indices).

        Kept for callers/tests of the single-connection era; the live feed now
        plans through `_ws_groups` / `plan_ws_shards`.
        """
        by_index: dict[str, list[tuple[str, str]]] = {}
        for t, meta in self._opt_token_map.items():
            by_index.setdefault(meta.get("index", ""), []).append((t, meta.get("exchange", "")))
        nfo, bfo, on_ws = [], [], []
        for idx in self._OPT_UNDERLYING:
            toks = by_index.get(idx, [])
            if not toks or len(toks) > room:
                continue
            room -= len(toks)
            on_ws.append(idx)
            for t, ex in toks:
                (bfo if ex == "BFO" else nfo).append(t)
        return nfo, bfo, on_ws

    def restart_ws(self) -> None:
        """Drop every socket so each slot re-logs-in and resubscribes.

        A silently stalled socket never fires on_close, so it never reconnected.
        """
        clients = list(self._ws_clients.values()) or ([self._ws] if self._ws else [])
        if clients:
            logger.warning("WS stalled; forcing reconnect of %d connection(s)", len(clients))
        for ws in clients:
            try:
                ws.close_connection()
            except Exception:  # pragma: no cover - already closed
                pass

    # --- WS quote caches (index spots, futures OI, stock day quotes) ---------

    def _record_idx_fut(self, token: str, ltp: float, close: float, now_ist: datetime) -> None:
        """Store an index futures tick and the last price of its 3-min bucket."""
        with self._idx_fut_lock:
            prev = self._ws_idx_fut.get(token) or {}
            self._ws_idx_fut[token] = {
                "ltp": ltp,
                "close": close if close > 0 else prev.get("close", 0.0),
                "as_of": now_ist,
            }
            mins = now_ist.hour * 60 + now_ist.minute
            if not (555 <= mins <= 940):  # 09:15-15:40 only (F&O hours since 3 Aug 2026)
                return
            day = now_ist.date()
            if self._ws_idx_fut_day != day:
                self._ws_idx_fut_series = {}
                self._ws_idx_fut_day = day
            b = 555 + (mins - 555) // 3 * 3
            self._ws_idx_fut_series.setdefault(token, {})[f"{b // 60:02d}:{b % 60:02d}"] = ltp

    def _idx_fut_ws(self, token: str) -> tuple[dict | None, dict]:
        """(fresh WS quote or None, today's WS 3-min series) for an index future."""
        lock = getattr(self, "_idx_fut_lock", None)
        if lock is None:
            return None, {}
        with lock:
            q = self._ws_idx_fut.get(token)
            series = dict(self._ws_idx_fut_series.get(token) or {})
        if q and (datetime.now(IST) - q["as_of"]).total_seconds() > self.STALE_SECONDS:
            q = None
        return (dict(q) if q else None), series

    @staticmethod
    def _px(tick: dict, field_name: str) -> float:
        """Paise -> rupees for a price field of a WS packet."""
        try:
            return float(tick.get(field_name, 0) or 0) / 100.0
        except (TypeError, ValueError):
            return 0.0

    def _fresh(self, cache: dict[str, dict]) -> dict[str, dict]:
        """Entries of a WS cache that ticked within STALE_SECONDS."""
        now = datetime.now(IST)
        out = {}
        for k, v in list(cache.items()):
            ts = v.get("as_of")
            if ts is not None and (now - ts).total_seconds() <= self.STALE_SECONDS:
                out[k] = v
        return out

    # --- single contracts (open positions of the trade journal) ---------------

    async def contract_rows(self, names: set[str]) -> dict[str, list] | None:
        """Contract-list rows of the given underlyings (names as journal_live.norm_name).

        NSE cash rows are found by their symbol without the series ("BAJAJ-AUTO-EQ"),
        everything else by `name`. None while the list is not loaded yet: this never
        starts the 30 MB download itself, the feed does that at start-up and daily.
        """
        if self._scrip_cache is None:
            return None
        scrips = self._scrip_cache[1]
        store = getattr(self, "_contract_rows", None)
        if store is None or store[0] is not scrips:
            store = self._contract_rows = (scrips, {})
        known = store[1]
        out = {n: known[n] for n in names if n in known}
        missing = frozenset(names - out.keys())
        if missing:
            found = await asyncio.to_thread(self._scan_contract_rows, scrips, missing)
            if len(known) > 300:  # names typed by users, most of them never asked again
                known.clear()
            known.update(found)
            out.update(found)
        return out

    @staticmethod
    def _scan_contract_rows(scrips: list, names: frozenset[str]) -> dict[str, list]:
        """One pass over ~150k rows, in a worker thread."""
        from app.services.journal_live import norm_name

        out: dict[str, list] = {n: [] for n in names}
        seen: dict[str, str] = {}
        for s in scrips:
            exch = s.exch_seg
            if exch == "NSE":
                base, _, series = (s.symbol or "").rpartition("-")
                if not base or series not in ("EQ", "BE", "BZ", "SM", "ST"):
                    continue
                key = norm_name(base)
            elif exch in ("NFO", "BFO") or (exch == "BSE" and not s.instrumenttype):
                raw = s.name or ""
                key = seen.get(raw)
                if key is None:
                    key = seen[raw] = norm_name(raw)
            else:
                continue
            if key in out:
                out[key].append(s)
        return out

    def live_contract_quotes(self, refs: list[tuple[str, str]]) -> dict[tuple[str, str], dict]:
        """(exchange, token) -> {ltp, at} for contracts that ticked within STALE_SECONDS.
        Read from RAM; contracts the feed does not carry are left out."""
        now = datetime.now(IST)
        out: dict[tuple[str, str], dict] = {}
        for exch, token in refs:
            q, ltp = None, 0.0
            if exch == "NSE":
                if not self.settings.use_futures_prices:  # else this cache holds futures prices
                    q = self._ws_quote.get(self._token_symbol.get(token, ""))
            else:
                meta = self._opt_token_map.get(token)
                if meta is not None and meta.get("exchange", "NFO") == exch:
                    with self._opt_cache_lock:
                        q = dict(self._live_opt_chain_cache.get((meta["index"], meta["expiry"], meta["strike"])) or {})
                    ltp = q.get("call_ltp" if meta["type"] == "CE" else "put_ltp", 0.0)
                elif exch == "NFO" and token in self._fut_token_symbol:
                    q = self._ws_fut.get(self._fut_token_symbol[token])
                else:
                    q, _ = self._idx_fut_ws(token)
            ltp = ltp or (q or {}).get("ltp", 0.0)
            at = (q or {}).get("as_of")
            if ltp > 0 and at is not None and (now - at).total_seconds() <= self.STALE_SECONDS:
                out[(exch, token)] = {"ltp": float(ltp), "at": at}
        return out

    async def fetch_contract_quotes(self, refs: list[tuple[str, str]]) -> dict[tuple[str, str], dict]:
        """The same, asked from the broker (up to 50 contracts per request). `at` is the
        time of the contract's last trade."""
        out: dict[tuple[str, str], dict] = {}
        for i in range(0, len(refs), 50):
            tokens: dict[str, list[str]] = {}
            for exch, token in refs[i:i + 50]:
                tokens.setdefault(exch, []).append(token)
            md = await self._market_data(mode="FULL", exchange_tokens=tokens)
            if md.get("status") is False:
                raise RuntimeError(f"getMarketData failed: {md.get('errorcode')} {md.get('message')}")
            for d in ((md.get("data") or {}).get("fetched") or []):
                at = None
                for field_name in ("exchTradeTime", "exchFeedTime"):
                    try:
                        at = IST.localize(datetime.strptime(d.get(field_name) or "", "%d-%b-%Y %H:%M:%S"))
                        break
                    except ValueError:
                        continue
                if at is not None and at.year < 2000:  # "01-Jan-1970": never traded
                    at = None
                ref = (str(d.get("exchange")), str(d.get("symbolToken")))
                if ref in refs:
                    out[ref] = {"ltp": float(d.get("ltp", 0) or 0), "at": at}
        return out

    async def index_pct_changes(self) -> dict[str, float]:
        return dict(self._index_pct)

    def seed_day_baseline(self, opens: dict[str, float], lasts: dict[str, float]) -> int:
        """Seed day-open / last-price from stored candles (restart recovery).

        The live paths that fill `_open_price` both need market data: a Quote
        tick's `open_price_of_the_day`, or the first backfill candle. Neither
        runs on a restart after close, so without this the day-open is unknown
        for every symbol. Only fills gaps -- a live tick always wins.
        """
        seeded = 0
        for symbol, op in opens.items():
            if op and symbol not in self._open_price:
                self._open_price[symbol] = op
                seeded += 1
        for symbol, last in lasts.items():
            if last:
                self._last_price.setdefault(symbol, last)
        return seeded

    def live_stock_quotes(self) -> dict[str, dict]:
        """Fresh per-stock WS quotes, read from RAM (no REST): {symbol: {ltp,
        close, as_of}} where close is the exchange's official previous close.
        Only quotes that ticked within STALE_SECONDS; empty in futures-price
        mode (those prices are futures, not the cash stocks)."""
        if self.settings.use_futures_prices:
            return {}
        return {
            sym: {"ltp": q["ltp"], "close": q.get("close", 0.0), "as_of": q["as_of"]}
            for sym, q in self._fresh(self._ws_quote).items()
            if q.get("ltp", 0) > 0
        }

    async def snapshot_pct_changes(self) -> dict[str, float]:
        """Day % change per symbol, measured against the 09:15 open.

        Symbols whose day-open is genuinely unknown are OMITTED rather than
        reported as 0.00%. Defaulting the open to the last price made every
        stock read exactly 0.00% after a post-close restart, which silently
        flattened every sector to strength 0 -- and since `sector_is_bearish`
        is `strength < 0`, that made CZ BREAKDOWN unreachable (BD always 0).
        A missing entry is visible; a fabricated 0.00% is not.
        """
        out: dict[str, float] = {}
        # Snapshot: the WS thread inserts new symbols into _last_price at the open
        # and on a futures roll; iterating the live dict can raise "dictionary
        # changed size during iteration" and drop a whole pct_changes cycle.
        for symbol, last in list(self._last_price.items()):
            op = self._open_price.get(symbol)
            if not op or not last:
                continue
            out[symbol] = round((last - op) / op * 100.0, 2)
        return out

    def close_ws(self) -> int:
        """Close every Angel WebSocket right now; returns how many were closed.

        Called as the FIRST shutdown step (before tasks are cancelled and
        awaited): on Render a deploy / restart often ends in a SIGKILL before
        the rest of shutdown finishes, and a socket that is never closed keeps
        counting against the account's 3-socket limit on Angel's side for a
        while -> the next process gets "Connection Limit Exceeded".
        Stops the supervisors first so nothing reconnects. Safe to call twice.
        """
        self._ws_stop = True
        clients = list(self._ws_clients.values()) or ([self._ws] if self._ws is not None else [])
        n = 0
        for ws in clients:
            try:
                ws.close_connection()
                n += 1
            except Exception:  # pragma: no cover - already closed
                pass
        self._ws_clients.clear()
        self._ws_open_slots.clear()
        self._ws_threads_started = False
        return n

    async def close(self) -> None:
        # Sockets first (no-op if close_ws already ran at the start of shutdown).
        await asyncio.to_thread(self.close_ws)
        # Close both independent pools (no cross-consumption between them).
        await self._general_pool.aclose()
        await self._oi_pool.aclose()


# --- options chain --------------------------------------------------------

# Index display name -> (OPTIDX 'name' in the scrip master, F&O exchange).
# The exchange MATTERS: NSE index options live on NFO, BSE index options
# (SENSEX/BANKEX/...) live on BFO. getMarketData must be queried on the
# right segment or the tokens resolve to nothing.
OPT_UNDERLYING = {
    # NSE F&O (NFO)
    "NIFTY 50":        ("NIFTY", "NFO"),
    "BANK NIFTY":      ("BANKNIFTY", "NFO"),
    "FIN NIFTY":       ("FINNIFTY", "NFO"),
    "MIDCPNIFTY":      ("MIDCPNIFTY", "NFO"),
    "NIFTY NEXT 50":   ("NIFTYNXT50", "NFO"),
    # BSE F&O (BFO)
    "SENSEX":          ("SENSEX", "BFO"),
    "BANKEX":          ("BANKEX", "BFO"),
    "SENSEX 50":       ("SENSEX50", "BFO"),
    "S&P BSE INFORMATION TECHNOLOGY": ("FOCIT", "BFO"),
}
