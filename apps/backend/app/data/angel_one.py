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
import json
import logging
import random
import threading
import time
from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from app.core.config import get_settings
from app.core.timeframes import IST, MARKET_CLOSE, MARKET_OPEN
from app.models.domain import Candle, Instrument

logger = logging.getLogger(__name__)

INSTRUMENT_MASTER_URL = (
    "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"
)
SECTOR_MAP_FILE = "data/sector_map.json"

# Angel SmartAPI throttles the REST endpoints (getMarketData, getCandleData)
# hard: exceeding the burst allowance returns a plain-text
# "Access denied because of exceeding access rate" body that the SDK can't
# parse. Every one of our loops -- index refresh (15s), OI (60s), the watchdog,
# the hl-detector, the pre-sweep -- shares ONE _oi_smart client, so their calls
# must be serialised through a single global gate that guarantees a minimum
# spacing between requests. 3 req/s is Angel's documented historical ceiling;
# we stay just under it.
_MIN_REQUEST_INTERVAL = 0.34  # seconds between any two _oi_smart REST calls (~2.9/s)
# Hard per-minute budget on TOP of the spacing. Spacing caps the BURST rate but
# not total volume: steady-state load is ~130 calls/min and mostly succeeds, but
# overlapping bursts (pre-sweep 210, SP reconciles 210 each, restart backfill)
# push demand past 300/min and Angel rejects EVERYTHING. This bucket clips those
# spikes while leaving steady-state headroom. Calibration knob -- lower it if
# 429s persist, raise it once loop volume is cut (lever 3).
_MAX_REQUESTS_PER_MIN = 180


def _is_rate_limited(err: object) -> bool:
    """True if an exception represents Angel throttling the request.

    Angel signals a rate limit in three shapes we've observed:
      - a plain-text body "Access denied because of exceeding access rate"
        that the SDK can't JSON-decode (surfaces as a parse error),
      - a structured reply {'errorcode': 'AB1021', 'message': 'Too many
        requests'} (raised as RuntimeError by _one),
      - the SDK's own "Too many requests" log/exception text.
    Match any of them so callers back off rather than giving up.
    """
    msg = str(err).lower()
    return (
        "access rate" in msg
        or "too many requests" in msg
        or "ab1021" in msg
    )


def _is_invalid_token(resp: object) -> bool:
    """True if a getMarketData reply signals an expired/invalid Angel session.

    Angel invalidates a SmartAPI session daily (and on some other events); after
    that EVERY market-data call returns {'success': False, 'errorCode':
    'AG8001', 'message': 'Invalid Token'} across all segments. Detect it so the
    caller can drop the dead client, re-login, and retry -- otherwise the feed
    stays dead until the process is restarted. Matches both the structured
    errorCode and the message text (and works whether `resp` is the dict or an
    exception str the SDK raised).
    """
    if isinstance(resp, dict):
        code = str(resp.get("errorCode") or resp.get("errorcode") or "").upper()
        if code == "AG8001":
            return True
        msg = str(resp.get("message") or "").lower()
        return "invalid token" in msg
    text = str(resp).lower()
    return "ag8001" in text or "invalid token" in text


class _RateGate:
    """Async gate enforcing a minimum wall-clock interval between REST calls.

    Shared across every coroutine that touches the REST client, so concurrent
    scheduler jobs and polling loops can't collectively burst past Angel's
    limit. Serialises via a lock and sleeps out whatever time remains before the
    next call is allowed; monotonic clock so it's immune to NTP steps.
    """

    def __init__(
        self,
        min_interval: float = _MIN_REQUEST_INTERVAL,
        max_per_min: int = _MAX_REQUESTS_PER_MIN,
    ) -> None:
        self._min_interval = min_interval
        self._lock = asyncio.Lock()
        self._next_allowed = 0.0
        # Token bucket for the per-minute budget: `capacity` tokens, refilled at
        # capacity/60 per second. Each call spends one; when empty, callers wait
        # for a token to refill. This is the hard total-volume cap that spacing
        # alone can't provide.
        self._capacity = float(max_per_min)
        self._tokens = float(max_per_min)
        self._refill_per_sec = max_per_min / 60.0
        self._last_refill = time.monotonic()

    def _refill(self, now: float) -> None:
        self._tokens = min(
            self._capacity,
            self._tokens + (now - self._last_refill) * self._refill_per_sec,
        )
        self._last_refill = now

    async def wait(self) -> None:
        async with self._lock:
            now = time.monotonic()
            self._refill(now)
            # Per-minute budget spent: sleep until one token refills.
            if self._tokens < 1.0:
                await asyncio.sleep((1.0 - self._tokens) / self._refill_per_sec)
                now = time.monotonic()
                self._refill(now)
            # Minimum spacing between consecutive calls (burst control).
            if now < self._next_allowed:
                await asyncio.sleep(self._next_allowed - now)
                now = time.monotonic()
            self._tokens -= 1.0
            self._next_allowed = now + self._min_interval

    async def tokens_available(self) -> float:
        """Current per-minute budget left (refilled to now). Non-consuming --
        heavy non-critical loops poll this to decide whether to skip a cycle so
        critical calls (index board, WS-stall fallback) keep their headroom."""
        async with self._lock:
            self._refill(time.monotonic())
            return self._tokens


class AngelOneDataSource:
    def __init__(self, sector_map_file: str = SECTOR_MAP_FILE) -> None:
        self.settings = get_settings()
        self.sector_map_file = Path(sector_map_file)
        self._smart = None          # SmartConnect client (for the WS feed/login)
        self._oi_smart = None       # separate SmartConnect client for OI REST
        # One shared gate for ALL _oi_smart REST calls, so concurrent loops
        # (indices/OI/watchdog/hl-detector/pre-sweep) can't collectively exceed
        # Angel's rate limit.
        self._rest_gate = _RateGate()
        # Serialises OI-client (re-)login so concurrent loops that hit an
        # expired session don't all try to re-authenticate at once.
        self._oi_login_lock = asyncio.Lock()
        self._ws = None             # SmartWebSocketV2 client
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
        self._scrip_cache: "tuple[object, list] | None" = None  # (date, scrips)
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

        # Live option chain streaming & RAM cache (SmartWebSocketV2 SNAP_QUOTE)
        self._opt_token_map: dict[str, dict] = {}  # token -> {index, expiry, strike, type, exchange}
        self._live_opt_chain_cache: dict[str, dict] = {}  # (index, expiry, strike) -> {strike, call_oi, put_oi, call_ltp, put_ltp, call_volume, put_volume}
        self._opt_cache_lock = threading.Lock()

    # --- auth -----------------------------------------------------------------

    def _login(self) -> None:
        """Synchronous SmartAPI login (run in a thread by callers)."""
        import pyotp
        from SmartApi import SmartConnect  # type: ignore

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

    def _login_oi_client(self):
        """Log in a SEPARATE SmartConnect client used only for OI REST polling,
        so it never shares/invalidates the WebSocket feed's session.
        """
        import pyotp
        from SmartApi import SmartConnect  # type: ignore

        s = self.settings
        client = SmartConnect(api_key=s.angel_api_key)
        totp = pyotp.TOTP(s.angel_totp_secret).now()
        data = client.generateSession(s.angel_client_id, s.angel_password, totp)
        if not data.get("status"):
            raise RuntimeError(f"OI client login failed: {data.get('message')}")
        logger.info("Angel One OI REST client established")
        return client

    async def _ensure_oi_client(self, *, force: bool = False):
        """Return a logged-in OI REST client, creating one if needed.

        `force=True` discards the current (dead) client and logs in fresh --
        used to recover from an expired session (AG8001). Serialised so two
        concurrent loops hitting an expired session don't double-login.
        """
        async with self._oi_login_lock:
            if force:
                self._oi_smart = None
            if self._oi_smart is None:
                self._oi_smart = await asyncio.to_thread(self._login_oi_client)
            return self._oi_smart

    async def _market_data(self, *, mode: str, exchange_tokens: dict) -> dict:
        """getMarketData with automatic re-login on an expired session.

        Angel expires the SmartAPI session daily; afterwards every call returns
        AG8001 "Invalid Token". On that response we drop the dead client, log in
        again, and retry ONCE so the feed self-heals without a process restart.

        Angel throttles this endpoint the same two ways it throttles
        getCandleData: a plain-text "exceeding access rate" body (the SDK raises
        a JSON parse error) or a {'status': False, 'errorcode': 'AB1021'} dict.
        Neither used to be handled here -- the exception propagated (the caller
        logged a traceback and lost the cycle) and the AB1021 dict fell through
        _parse as "no data", so every loop kept hammering at full rate. We now
        back off (exponential + jitter, up to 4 tries) exactly like
        fetch_historical_candles, so the shared funnel self-heals instead of
        cascading. Rate-limit spacing/budget is enforced by callers via
        self._rest_gate. Runs the blocking SDK call in a worker thread.
        """
        await self._ensure_oi_client()

        def _call():
            return self._oi_smart.getMarketData(mode=mode, exchangeTokens=exchange_tokens)

        for attempt in range(4):
            try:
                md = await asyncio.to_thread(_call)
            except Exception as e:
                # Throttle surfaced as an exception (unparseable body): back off
                # and retry rather than dropping the whole cycle.
                if _is_rate_limited(e) and attempt < 3:
                    await asyncio.sleep(1.5 * (attempt + 1) + random.random())
                    continue
                # The SDK raises (rather than returning a dict) on some auth
                # failures; treat an invalid-token exception the same way.
                if not _is_invalid_token(e):
                    raise
                md = {"success": False, "errorCode": "AG8001"}

            # Throttle surfaced as a well-formed dict ({'errorcode': 'AB1021'}):
            # retry instead of letting _parse read it as an empty result set.
            if _is_rate_limited(md) and attempt < 3:
                await asyncio.sleep(1.5 * (attempt + 1) + random.random())
                continue

            if _is_invalid_token(md):
                logger.warning("Angel session invalid (AG8001); re-logging in and retrying")
                await self._ensure_oi_client(force=True)
                md = await asyncio.to_thread(_call)
            # Retries exhausted but still throttled (AB1021 dict on the final
            # attempt): raise so the caller logs one rate-limit warning and skips
            # the cycle, instead of _parse reading this as an empty result set.
            if _is_rate_limited(md):
                raise RuntimeError(f"getMarketData rate-limited after retries: {md}")
            return md
        return md

    async def rest_budget_low(self, threshold: float = 40.0, priority: str = "LOW") -> bool:
        """True when the shared REST budget is nearly spent. Heavy, non-critical
        per-minute sweeps call this and skip a cycle when it's True, leaving bucket
        headroom so critical calls (option history, index board, WS-stall fallback)
        keep their headroom."""
        effective_threshold = 10.0 if priority == "HIGH" else threshold
        return (await self._rest_gate.tokens_available()) < effective_threshold

    # --- instruments ----------------------------------------------------------

    def _load_sector_map(self) -> dict[str, dict]:
        if not self.sector_map_file.exists():
            logger.warning("Sector map %s not found; instruments will be empty.",
                           self.sector_map_file)
            return {}
        return json.loads(self.sector_map_file.read_text(encoding="utf-8"))

    async def _get_scrip_master(self) -> list[dict]:
        """Angel's scrip master (~30MB JSON), cached per IST calendar day and
        shared by load_instruments and the option-index builders. One boot pulls
        it once, not three times; a new day (a futures/option roll lands on one)
        re-downloads. This is the single biggest outbound payload per boot."""
        today = datetime.now(IST).date()
        if self._scrip_cache is not None and self._scrip_cache[0] == today:
            return self._scrip_cache[1]
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.get(INSTRUMENT_MASTER_URL)
            resp.raise_for_status()
            scrips = resp.json()
        self._scrip_cache = (today, scrips)
        return scrips

    async def load_instruments(self) -> list[Instrument]:
        """Join Angel's scrip master with the local sector map.

        Only symbols present in the sector map are kept (that's the F&O
        universe the user wants to track).
        """
        sector_map = self._load_sector_map()
        if not sector_map:
            return []

        scrips = await self._get_scrip_master()

        # Build symbol -> token from the NSE equity segment.
        token_by_symbol: dict[str, str] = {}
        for scrip in scrips:
            if scrip.get("exch_seg") == "NSE" and scrip.get("symbol", "").endswith("-EQ"):
                base_symbol = scrip["symbol"][:-3]  # strip "-EQ"
                token_by_symbol[base_symbol] = scrip["token"]

        # Build symbol -> nearest-expiry FUTURES token (NFO FUTSTK) for OI.
        fut_by_symbol, self._fut_expiry = self._build_futures_map(scrips)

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
        logger.info("Loaded %d instruments (%d with futures tokens).",
                    len(instruments), len(self._fut_token_symbol))
        return instruments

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

        Uses a SEPARATE SmartConnect client from the WebSocket stream. Sharing
        one client causes Angel to invalidate the first session when the second
        logs in, which hangs getMarketData. A dedicated REST client avoids that.
        """
        if not self._instruments:
            await self.load_instruments()
        # Auto-roll: if the nearest futures expiry has passed, tokens are stale.
        # Re-load instruments (re-downloads scrip master) to pick up new-month tokens.
        from datetime import date as _date
        if getattr(self, "_fut_expiry", None) and _date.today() > self._fut_expiry:
            logger.info("Futures expiry %s rolled; refreshing instrument tokens.", self._fut_expiry)
            await self.load_instruments()
        await self._ensure_oi_client()

        fut_tokens = [i.fut_token for i in self._instruments if i.fut_token]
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
            await self._rest_gate.wait()
            md = await self._market_data(
                mode="FULL", exchange_tokens={"NFO": fut_tokens[i:i + 50]})
            _parse(md)
        return result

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
        if not self._instruments:
            await self.load_instruments()
        await self._ensure_oi_client()

        wanted = set(symbols) if symbols else None
        futures = self.settings.use_futures_prices
        insts = [
            i for i in self._instruments
            if (i.fut_token if futures else i.token)
            and (wanted is None or i.symbol in wanted)
        ]
        frm = from_dt.strftime("%Y-%m-%d %H:%M")
        to = to_dt.strftime("%Y-%m-%d %H:%M")

        def _one(inst) -> list[Candle]:
            params = {
                "exchange": "NFO" if futures else "NSE",
                "symboltoken": inst.fut_token if futures else inst.token,
                "interval": "ONE_MINUTE", "fromdate": frm, "todate": to,
            }
            r = self._oi_smart.getCandleData(params)
            # A throttle reply comes back as a well-formed dict, not an
            # exception: {'status': False, 'errorcode': 'AB1021', 'data': None}.
            # Raise so the retry/backoff loop below handles it instead of
            # silently treating it as "no candles" and dropping the symbol.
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
        # backfill shares _oi_smart with the OI/indices/analytics loops. The
        # shared _rest_gate already spaces EVERY REST call (across all loops)
        # under Angel's limit, so a rate-limit rejection here is now rare; when
        # one still slips through we back off HARD (exponential, up to 5 tries).
        # This is a one-shot background recovery task, not latency-sensitive, so
        # completing reliably beats finishing fast. `pace` adds a little extra
        # per-symbol spacing on top of the gate for the large full-universe sweep.
        total = 0
        skipped = 0
        for inst in insts:
            # Backfill is the lowest-priority REST consumer (background recovery,
            # not latency-sensitive). Yield to the 30s scheduler loops: when the
            # shared budget is low, wait for it to refill before spending a token
            # here instead of draining the bucket and forcing Angel's AB1021
            # rejections (was ~11/210 symbols skipped mid-session). Bounded to
            # ~30s so a persistently-busy budget still lets the sweep make
            # progress and lean on the backoff below. Threshold 90 (half the
            # per-minute capacity) leaves generous headroom for the critical loops.
            for _ in range(15):
                if not await self.rest_budget_low(threshold=90.0):
                    break
                await asyncio.sleep(2.0)
            candles = None
            for attempt in range(5):
                try:
                    await self._rest_gate.wait()
                    candles = await asyncio.to_thread(_one, inst)
                    total += len(candles)
                    break
                except Exception as e:
                    # Angel signals throttling several ways: a plain-text
                    # "exceeding access rate" body the SDK fails to JSON-parse,
                    # or a structured {'errorcode': 'AB1021', 'message': 'Too
                    # many requests'}. Match all of them so we back off (and
                    # retry) instead of skipping the symbol.
                    if _is_rate_limited(e) and attempt < 4:
                        await asyncio.sleep(2.0 * (attempt + 1))   # 2,4,6,8s backoff
                        continue
                    # Expired session (AG8001): re-login once, then retry this
                    # symbol so a daily token expiry mid-sweep doesn't skip the
                    # rest of the universe.
                    if _is_invalid_token(e) and attempt < 4:
                        logger.warning("backfill: Angel session invalid; re-logging in")
                        await self._ensure_oi_client(force=True)
                        continue
                    # Rate-limit exhaustion is expected under load and already
                    # summarised below -- count it silently instead of emitting
                    # one warning per symbol (~210 lines during a storm). Real
                    # (non-throttle) failures still get their own warning.
                    if not _is_rate_limited(e):
                        logger.warning("backfill %s failed: %s", inst.symbol, e)
                    skipped += 1
                    break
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
        if self._opt_chains is not None:
            return

        scrips = await self._get_scrip_master()

        def ek(exp: str):
            try:
                return datetime.strptime(exp.upper(), "%d%b%Y")
            except ValueError:
                return datetime.max

        self._opt_chains: dict[str, dict] = {}
        for index, (underlying, exchange) in self._OPT_UNDERLYING.items():
            opts = [
                s for s in scrips
                if s.get("exch_seg") == exchange
                and s.get("instrumenttype") == "OPTIDX"
                and s.get("name") == underlying
            ]
            if not opts:
                continue
            nearest = min((o.get("expiry", "") for o in opts), key=ek)
            chain = [o for o in opts if o.get("expiry") == nearest]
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

    async def fetch_option_chain(
        self, index: str, strikes_around: int | None = None, spot: float | None = None
    ) -> dict:
        """Fetch the strike-wise Call/Put OI chain for an index's nearest expiry.

        Returns {index, expiry, spot, strikes:[{strike, call_oi, put_oi,
        call_oi_change, put_oi_change, call_ltp, put_ltp, call_volume,
        put_volume}]}. `strikes_around` limits to N strikes either side of ATM.
        Pass None for full option chain (all strikes).
        """
        await self._ensure_option_index()
        await self._ensure_oi_client()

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

        for i in range(0, len(tokens), 50):
            await self._rest_gate.wait()
            md = await self._market_data(
                mode="FULL", exchange_tokens={exchange: tokens[i:i + 50]})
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
            oi = float(d.get("opnInterest", 0) or 0)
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
        scrips = await self._get_scrip_master()
        underlying, exchange = self._OPT_UNDERLYING.get(index, ("", "NFO"))

        expiries = set()
        for s in scrips:
            if (s.get("exch_seg") == exchange
                    and s.get("instrumenttype") == "OPTIDX"
                    and s.get("name") == underlying):
                exp = s.get("expiry", "").upper()
                if exp:
                    expiries.add(exp)

        # Sort by date
        def ek(exp: str):
            try:
                return datetime.strptime(exp.upper(), "%d%b%Y")
            except ValueError:
                return datetime.max

        return sorted(expiries, key=ek)

    async def fetch_option_chain_multi(
        self, index: str, expiries: list[str], strikes_around: int | None = None, spot: float | None = None
    ) -> dict:
        """Fetch the strike-wise Call/Put OI chain for an index for MULTIPLE expiries.

        Returns {index, expiries: [...], spot, strikes_by_expiry: {expiry: [...]}}.
        `expiries` is a list of Angel-format expiry strings (e.g. ["25AUG2026", "01SEP2026"]).
        `strikes_around` limits to N strikes either side of ATM per expiry (pass None for full chain).
        """
        await self._ensure_oi_client()

        # Fetch indices to get spot if not provided
        if not spot:
            spot = (await self.fetch_indices()).get(index, {}).get("ltp", 0.0)

        scrips = await self._get_scrip_master()
        underlying, exchange = self._OPT_UNDERLYING.get(index, ("", "NFO"))

        # Build option chain data for each requested expiry
        strikes_by_expiry = {}
        valid_expiries = []

        def ek(exp: str):
            try:
                return datetime.strptime(exp.upper(), "%d%b%Y")
            except ValueError:
                return datetime.max

        for expiry in expiries:
            # Find all options for this expiry
            opts = [
                s for s in scrips
                if s.get("exch_seg") == exchange
                and s.get("instrumenttype") == "OPTIDX"
                and s.get("name") == underlying
                and s.get("expiry", "").upper() == expiry.upper()
            ]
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
                    "token": o["token"], "strike": float(o["strike"]) / 100.0,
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

            rows = [r for r in rows if r["strike"] in keep]
            tokens = [r["token"] for r in rows]
            tok_meta = {r["token"]: r for r in rows}

            # Fetch market data for these tokens
            fetched: dict[str, dict] = {}
            for i in range(0, len(tokens), 50):
                await self._rest_gate.wait()
                md = await self._market_data(
                    mode="FULL", exchange_tokens={exchange: tokens[i:i + 50]})
                for d in ((md.get("data") or {}).get("fetched") or []):
                    fetched[str(d.get("symbolToken"))] = d

            # Assemble per-strike rows merging CE + PE
            by_strike: dict[float, dict] = {}
            for tok, meta in tok_meta.items():
                d = fetched.get(tok)
                if not d:
                    continue
                k = meta["strike"]
                row = by_strike.setdefault(k, {"strike": k})
                oi = float(d.get("opnInterest", 0) or 0)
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
        Auto-invalidates when the cached expiry has passed.
        """
        from datetime import date, datetime

        if not self._instruments:
            await self.load_instruments()
        universe = {i.symbol for i in self._instruments}

        if getattr(self, "_stk_opt_chains", None) is not None:
            today = date.today()
            if any(
                datetime.strptime(e["expiry"].upper(), "%d%b%Y").date() < today
                for e in self._stk_opt_chains.values()
                if e.get("expiry")
            ):
                self._stk_opt_chains = None
        if self._stk_opt_chains is not None:
            return

        scrips = await self._get_scrip_master()

        def ek(exp: str):
            try:
                return datetime.strptime(exp.upper(), "%d%b%Y")
            except ValueError:
                return datetime.max

        by_name: dict[str, list] = {}
        for s in scrips:
            if (s.get("exch_seg") == "NFO"
                    and s.get("instrumenttype") == "OPTSTK"
                    and s.get("name") in universe):
                by_name.setdefault(s["name"], []).append(s)

        self._stk_opt_chains: dict[str, dict] = {}
        for name, opts in by_name.items():
            nearest = min((o.get("expiry", "") for o in opts), key=ek)
            rows = []
            for o in opts:
                if o.get("expiry") != nearest:
                    continue
                sym = o["symbol"]
                opt_type = "CE" if sym.endswith("CE") else "PE" if sym.endswith("PE") else None
                if opt_type is None:
                    continue
                rows.append({
                    "token": o["token"], "strike": float(o["strike"]) / 100.0,
                    "type": opt_type,
                })
            self._stk_opt_chains[name] = {"expiry": nearest, "rows": rows}
        logger.info("Loaded OPTSTK chains for %d stocks.", len(self._stk_opt_chains))

    async def fetch_stock_option_oi(
        self, spots: dict[str, float], strikes_around: int = 5
    ) -> dict[str, dict]:
        """Total Call/Put OI per F&O stock, summed over ATM +/- N strikes.

        `spots` is symbol -> last-known price (futures/equity LTP) used only to
        centre the strike window; deep-OTM OI is thin so ATM +/- 5 captures ~95%
        of the chain while keeping the sweep under Angel's rate limit. Collects
        near-ATM OPTSTK tokens across ALL stocks and batches getMarketData FULL
        50/call GLOBALLY (not per stock), so a full sweep is ~80 calls, not ~180.

        Returns symbol -> {call_oi, put_oi, spot}.
        """
        await self._ensure_stock_option_index()
        await self._ensure_oi_client()

        # Collect near-ATM tokens across every stock into one flat list.
        tok_meta: dict[str, dict] = {}   # token -> {symbol, type}
        for symbol, chain in self._stk_opt_chains.items():
            spot = spots.get(symbol, 0.0)
            if not spot or not chain["rows"]:
                continue
            all_strikes = sorted({r["strike"] for r in chain["rows"]})
            atm = min(all_strikes, key=lambda k: abs(k - spot))
            i = all_strikes.index(atm)
            lo, hi = max(0, i - strikes_around), i + strikes_around + 1
            keep = set(all_strikes[lo:hi])
            for r in chain["rows"]:
                if r["strike"] in keep:
                    tok_meta[r["token"]] = {"symbol": symbol, "type": r["type"]}

        tokens = list(tok_meta.keys())
        result: dict[str, dict] = {
            s: {"call_oi": 0.0, "put_oi": 0.0, "spot": spots.get(s, 0.0)}
            for s in self._stk_opt_chains
        }

        for i in range(0, len(tokens), 50):
            await self._rest_gate.wait()
            md = await self._market_data(
                mode="FULL", exchange_tokens={"NFO": tokens[i:i + 50]})
            for d in ((md.get("data") or {}).get("fetched") or []):
                meta = tok_meta.get(str(d.get("symbolToken")))
                if not meta:
                    continue
                oi = float(d.get("opnInterest", 0) or 0)
                row = result[meta["symbol"]]
                if meta["type"] == "CE":
                    row["call_oi"] += oi
                else:
                    row["put_oi"] += oi

        # Drop stocks we never got a spot for (no tokens queried).
        return {s: r for s, r in result.items()
                if r["call_oi"] or r["put_oi"]}

    async def fetch_indices(self) -> dict[str, dict]:
        """Fetch live index data (NIFTY 50, BANK NIFTY, FINNIFTY, MIDCPNIFTY,
        SENSEX + sector indices) via getMarketData FULL on the REST client.

        Returns name -> {ltp, pct_change, change, high, low, open, sector}.
        Queries NSE and BSE in one call (SENSEX is on BSE).
        """
        from app.core.indices import INDICES, TOKEN_TO_INDEX, tokens_by_exchange

        await self._ensure_oi_client()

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

        await self._rest_gate.wait()
        md = await self._market_data(
            mode="FULL", exchange_tokens=tokens_by_exchange())
        return _parse(md)

    async def fetch_ltp_snapshot(self) -> dict[str, dict]:
        """Quick LTP snapshot for all tracked stocks (REST fallback for ticks).

        Uses the same price source as the WS feed (futures or cash) so a
        fallback candle is consistent with live ticks.
        """
        if not self._instruments:
            await self.load_instruments()
        await self._ensure_oi_client()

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
            await self._rest_gate.wait()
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
        await self._ensure_oi_client()

        futures = self.settings.use_futures_prices
        if futures:
            tokens = [i.fut_token for i in self._instruments if i.fut_token]
            exchange, tok_map = "NFO", self._fut_token_symbol
        else:
            tokens = [i.token for i in self._instruments if i.token]
            exchange, tok_map = "NSE", self._token_symbol
        result: dict[str, tuple[float, float]] = {}

        for i in range(0, len(tokens), 50):
            await self._rest_gate.wait()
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

    def _on_tick(self, ticks: list[dict]) -> None:
        """SmartWebSocketV2 callback: fold ticks into 1-minute candles and update option chain RAM cache.

        Routes each tick's token to a symbol or option contract.
        In SNAP_QUOTE mode (mode 3), live open_interest, last_traded_price, and volume_trade_for_the_day
        are captured into the in-memory RAM cache for option analytics.
        """
        for tick in ticks:
            token = str(tick.get("token", ""))

            # Option contract tick -> update RAM cache
            opt_info = self._opt_token_map.get(token)
            if opt_info is not None:
                ltp = float(tick.get("last_traded_price", 0)) / 100.0
                oi = float(tick.get("open_interest", 0) or tick.get("opn_interest", 0) or 0)
                vol = float(tick.get("volume_trade_for_the_day", 0) or 0)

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
                    if opt_type == "CE":
                        if ltp > 0:
                            entry["call_ltp"] = ltp
                        if oi > 0:
                            entry["call_oi"] = oi
                        if vol > 0:
                            entry["call_volume"] = vol
                    else:
                        if ltp > 0:
                            entry["put_ltp"] = ltp
                        if oi > 0:
                            entry["put_oi"] = oi
                        if vol > 0:
                            entry["put_volume"] = vol
                continue

            symbol = self._fut_token_symbol.get(token) or self._token_symbol.get(token)
            if symbol is None:
                continue
            ltp = float(tick.get("last_traded_price", 0)) / 100.0  # paise -> rupees
            if ltp <= 0:
                continue

            # Bucket by the exchange clock. Drop anything the exchange stamped
            # outside the trading session (09:15-15:30, weekdays) -- this is what
            # eliminated the 02:00-06:00 IST junk candles from pre/post-market
            # quote packets. Fall back to the server clock only if the tick
            # lacks a timestamp (rare), still gated by the same window.
            minute_start = self._tick_minute_start(tick)
            if minute_start is None:
                minute_start = datetime.now(IST).replace(second=0, microsecond=0)
            t = minute_start.time()
            if minute_start.weekday() >= 5 or not (MARKET_OPEN <= t <= MARKET_CLOSE):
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

    def get_live_option_chain(self, index: str) -> dict | None:
        """Construct an option-chain payload for `index` directly from the RAM cache."""
        with self._opt_cache_lock:
            if not self._live_opt_chain_cache:
                return None

            exp_map: dict[str, list[dict]] = {}
            for (idx, expiry, strike), data in self._live_opt_chain_cache.items():
                if idx != index:
                    continue
                exp_map.setdefault(expiry, []).append({
                    "strike": data.get("strike", 0.0),
                    "call_oi": data.get("call_oi", 0.0),
                    "put_oi": data.get("put_oi", 0.0),
                    "call_ltp": data.get("call_ltp", 0.0),
                    "put_ltp": data.get("put_ltp", 0.0),
                    "call_volume": data.get("call_volume", 0.0),
                    "put_volume": data.get("put_volume", 0.0),
                })

            if not exp_map:
                return None

            expiry = sorted(exp_map.keys())[0]
            strikes = sorted(exp_map[expiry], key=lambda r: r["strike"])
            spot = self._last_price.get(index, 0.0)

            return {
                "index": index,
                "expiry": expiry,
                "spot": spot,
                "strikes": strikes,
            }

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
        cutoff = now.astimezone(IST).replace(second=0, microsecond=0)
        with self._building_lock:
            due = [(sym, agg) for sym, agg in self._building.items()
                   if agg["start"] < cutoff]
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
        if not self._instruments:
            await self.load_instruments()
        if not hasattr(self, "_opt_chains") or self._opt_chains is None:
            await self._ensure_option_index()

        # SmartWebSocketV2.connect() BLOCKS forever (runs the WS loop), so it
        # must run in its own daemon thread -- NOT awaited. The runner supervises
        # the socket: it logs in, connects, and when connect() returns (the
        # socket died) it re-logs-in and reconnects with backoff. Login lives
        # inside the runner (not here) so a startup login failure retries instead
        # of raising out of this generator and killing the consumer task.
        self._ws_stop = False
        threading.Thread(target=self._run_ws_forever, daemon=True, name="angel-ws").start()

        while True:
            candle = await self._candle_queue.get()
            yield candle

    def _run_ws_forever(self) -> None:
        """Supervised WS lifecycle: (re)login -> connect -> on drop, reconnect.

        Angel drops the socket on network blips and periodic session expiry, and
        SmartWebSocketV2 has no reconnect of its own. Without this a single drop
        left the feed dead for the rest of the session (the consumer just blocked
        on an empty queue). We re-login every attempt so an expired token can't
        keep the socket permanently dead, and back off (2..60s) between tries.
        """
        from SmartApi.smartWebSocketV2 import SmartWebSocketV2  # type: ignore
        import time as _time

        s = self.settings
        backoff = 2
        while not self._ws_stop:
            try:
                # Fresh session each (re)connect refreshes _auth_token/_feed_token.
                self._login()
            except Exception as e:
                logger.error("WS login failed: %s; retrying in %ss", e, backoff)
                _time.sleep(backoff)
                backoff = min(backoff * 2, 60)
                continue

            self._ws = SmartWebSocketV2(
                self._auth_token, s.angel_api_key, s.angel_client_id, self._feed_token
            )
            # Futures mode: subscribe the FUTSTK contracts on NFO (exchangeType 2).
            # Cash mode: the NSE equity tokens (exchangeType 1).
            if s.use_futures_prices:
                tokens = [i.fut_token for i in self._instruments if i.fut_token]
                exchange_type = 2   # NFO (derivatives)
            else:
                tokens = [i.token for i in self._instruments]
                exchange_type = 1   # NSE (cash)

            def on_open(_):
                nonlocal backoff
                backoff = 2  # connected cleanly -> reset the reconnect backoff

                payloads = []
                if tokens:
                    payloads.append({"exchangeType": exchange_type, "tokens": tokens})

                # Option contract tokens grouped by exchange segment (NFO=2, BFO=4)
                nfo_opts = [t for t, meta in self._opt_token_map.items() if meta.get("exchange") == "NFO"]
                bfo_opts = [t for t, meta in self._opt_token_map.items() if meta.get("exchange") == "BFO"]

                if nfo_opts:
                    payloads.append({"exchangeType": 2, "tokens": nfo_opts})
                if bfo_opts:
                    payloads.append({"exchangeType": 4, "tokens": bfo_opts})

                logger.info(
                    "Subscribing SmartWebSocketV2 (SNAP_QUOTE mode 3) with %d stock/futures tokens and %d option tokens",
                    len(tokens), len(nfo_opts) + len(bfo_opts),
                )
                self._ws.subscribe("doge_snap", 3, payloads)

            self._ws.on_open = on_open
            self._ws.on_data = lambda _, msg: self._on_tick([msg])
            self._ws.on_error = lambda _, e: logger.error("WS error: %s", e)
            self._ws.on_close = lambda _ws, *a: logger.warning("WS closed; reconnecting")

            try:
                logger.info("WS connecting")
                self._ws.connect()   # blocks until the socket closes
            except Exception as e:
                logger.error("WS connect crashed: %s", e)

            if self._ws_stop:
                break
            logger.warning("WS disconnected; reconnecting in %ss", backoff)
            _time.sleep(backoff)
            backoff = min(backoff * 2, 60)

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

    async def close(self) -> None:
        # Stop the supervisor FIRST so it doesn't reconnect after we close the
        # socket, then close the client we captured (the runner may reassign
        # self._ws on a concurrent reconnect).
        self._ws_stop = True
        ws = self._ws
        if ws is not None:
            try:
                await asyncio.to_thread(ws.close_connection)
            except Exception:  # pragma: no cover
                pass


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
