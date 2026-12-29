"""Engine orchestrator -- the central session state and pipeline runner.

Holds:
  - the instrument universe,
  - one SymbolCandleBook per symbol (fed by the data source),
  - the latest computed views for each strategy part.

The scheduler calls the `run_*` methods at the documented IST moments. The API
reads the cached `state` snapshots. Everything is in-memory and rebuilt each
trading day.

The Breakout Filter (Part 3) and CZ engine (Part 4) are run independently, per
the user's instruction that they are separate subsystems.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import date, datetime, time, timedelta

from app.core.timeframes import (
    CZ_FINAL_SCAN,
    CZ_LAST_HOUR_SCAN,
    CZ_START,
    HOUR_CANDLES,
    IST,
    MARKET_CLOSE,
    Timeframe,
    session_day,
)
from app.engine.aggregator import SymbolCandleBook
from app.engine.breakout_filter import build_breakout_filter
from app.engine.sp_live import TF_SLOT, SpTracker, resolve_slots
from app.engine.sp_official import OfficialSlots
from app.engine.cz_engine import (
    cz_close_call,
    evaluate_symbol_cz,
    latest_cz_per_number,
    same_cz_zone,
)
from app.engine.prev_close import PrevCloses
from app.engine.sector_scope import (
    compute_sector_strength,
    determine_market_direction,
    rank_sector_stocks,
)
from app.engine.oi_engine import aggregate_sector_oi, build_stock_oi
from app.engine.sp_engine import build_sp_snapshot
from app.models.domain import Candle, CZStatus, Instrument, MarketDirection

logger = logging.getLogger(__name__)


class EngineState:
    """Mutable snapshot of everything the API can serve."""

    def __init__(self) -> None:
        self.market_direction: MarketDirection = MarketDirection.BULLISH
        self.sector_strength: list = []
        self.sector_stocks: dict[str, list] = {}  # sector -> ranked stocks
        self.sp_view: dict = {}  # build_sp_snapshot output
        self.breakout_filter: list = []
        # IST date the breakout scan last ran for. The Sector Scope board
        # must show the LIVE scan (which retracts a break whose zone was
        # later repaired) rather than the append-only BreakoutEvent table,
        # but only once the scan has actually run for today -- before that
        # (and while books rehydrate after a restart) the DB rows are all
        # there is. This field is that "has the engine judged today?" flag.
        self.breakout_scan_date = None
        self.cz_events: dict[str, list] = {}  # symbol -> CZ events
        self.sp_finalized: bool = False  # has 1H rank been set?
        self.stock_oi: list = []  # list[StockOI]
        self.sector_oi: list = []  # list[SectorOI]
        self.oi_updated_at: datetime | None = None
        # Options OI analytics per index: name -> OIAnalytics dump.
        self.oi_analytics: dict[str, dict] = {}
        # Intraday OI build-up: index -> [{time, total_call_oi, total_put_oi,
        # pcr_oi, max_pain}] snapshots through the day.
        self.oi_buildup: dict[str, list] = {}
        self.updated_at: datetime | None = None
        # DMPE / MPI
        self.nifty_expected_move: float = 0.0  # user-supplied NIFTY expected % move
        self.mpi_external_inputs: dict = {}  # {vix, fii_net_cr, dii_net_cr}
        self.mpi_state: object | None = None  # MPIResult
        self.mpi_history: list = []  # [{score, classification, updated_at}]
        self.dmpe_rankings: list = []  # list[DMPEResult]


class Orchestrator:
    def __init__(self) -> None:
        self.instruments: list[Instrument] = []
        self.scz_liquid: frozenset[str] = frozenset()   # NON NIFTY LIQUID of the SCZ page (services/scz_groups.py)
        self.books: dict[str, SymbolCandleBook] = {}
        self.index_pct: dict[str, float] = {}
        # Live index data: name -> {ltp, pct_change, sector}.
        self.indices: dict[str, dict] = {}
        # When indices were last actually FETCHED (not when the engine recomputed).
        # The API/broadcast expose this so a frozen index board (fetch failing
        # during a throttle storm) is shown stale instead of masquerading as live
        # behind the engine's advancing updated_at.
        self.indices_updated_at: datetime | None = None
        self.pct_changes: dict[str, float] = {}
        self.last_prices: dict[str, float] = {}
        self.state = EngineState()
        self._sector_is_bearish: dict[str, bool] = {}
        # Breakout-scan memo: symbol -> ((book revision, sector, is_bearish),
        # BreakoutEntry | None). Lets run_breakout_filter fire several times a
        # minute -- so a break reaches the Sector Scope board within seconds
        # instead of up to a minute -- without rescanning every candle of every
        # unchanged book. Invalidated automatically by the book's revision, so
        # a repaired candle is always rescanned.
        self._breakout_scan_cache: dict = {}
        # symbol -> (trade_date, high, low, close): the 09:15-10:15 zone taken
        # from an EXACT source (broker minutes / exchange day OHLC) via
        # sp_live.resolve_slots. Once a symbol has one for today the first
        # hour is closed and frozen, so it is never recomputed -- only the
        # symbols still waiting on the first-hour repair are re-resolved,
        # which keeps a 15s scan over ~200 books off the hot path.
        self._breakout_zones: dict[str, tuple] = {}
        # Last reported (date, n_exact) for the zone-coverage log, so the
        # line is written when coverage MOVES rather than four times a
        # minute. A stock whose zone is still tick-built is skipped by the
        # scan, and silence is exactly how that would go unnoticed.
        self._breakout_zone_reported: tuple | None = None
        # Same memo, for the CZ scan: symbol -> ((book revision, sector),
        # [CZEvent]). evaluate_symbol_cz is pure over the book's candles
        # (sector is only a label -- CZ is direction-neutral), so while the
        # revision is unchanged the stored events are still the right answer.
        # Without this the CZ scan re-walked every 1-minute candle of ~200
        # books on every tick and took 12-16s on Render's instance (measured
        # in prod logs 2026-12-17), which capped the scan at once a minute and
        # showed a breakout up to ~76s after it printed. A repaired candle
        # bumps the revision, so a correction is never hidden by the cache.
        self._cz_scan_cache: dict = {}
        # Set by run_cz: did this scan change anything a client or the DB can
        # see? The WS push and the CZ persist both skip a scan that changed
        # nothing. Starts True so the very first scan after a restart always
        # broadcasts and saves.
        self.cz_changed: bool = True
        self._last_cz_signature = None
        # The exchange's day (high, low) at each 1H close: symbol -> (date, [6]).
        # Frozen once our ticks are past that close, and stored for restarts.
        self._cz_marks: dict[str, tuple[date, list]] = {}
        self._cz_marks_unsaved = False
        # Zones of today that were on the page and are not any more, or whose
        # break was withdrawn: (symbol, cz_number) -> what the DB row must say
        # now (None = zone gone). Drained by the next save.
        self.cz_corrections: dict[tuple[str, int], object] = {}
        # True while the server rebuilds today from the DB after a (re)start: the
        # zones are incomplete then, and must not be scanned, saved or shown.
        self.restoring = False
        # Prev-day OI baseline (symbol -> OI at last session close), used to
        # compute the OI change that drives buildup classification. Seeded from
        # the DB on startup; falls back to the session's first OI reading.
        self.prev_day_oi: dict[str, float] = {}
        self._latest_oi_raw: dict[str, dict] = {}  # symbol -> last fetch_oi row
        # Previous trading day's closing OI per "index:expiry" -> strike ->
        # {call_oi, put_oi}; set by the OI loop from Angel's historical OI API.
        # Change in OI is measured against this (as Sensibull/NSE do), never
        # against our own previous poll.
        self.prev_close_oi: dict[str, dict[float, dict]] = {}
        # "index:expiry" -> trading day that baseline closed on (shown in the UI).
        self.prev_close_date: dict[str, object] = {}
        # Feed health: when did we last ingest a candle, and via what source.
        self.last_candle_at: datetime | None = None
        self.feed_source: str = "websocket"  # "websocket" | "rest_fallback"
        # In-progress fallback minute aggregation (when REST-polling LTP).
        self._fallback_building: dict[str, dict] = {}
        # Serializes update_oi_analytics across worker threads.
        self._oi_lock = threading.Lock()
        # Exact first-hour SP candles from the exchange's day OHLC (live ticks).
        self.sp_tracker = SpTracker()
        # The official first-hour candles, each locked once for the day; they come
        # before everything the tracker and the books know (engine/sp_official.py).
        self.sp_official = OfficialSlots()
        # Previous closes behind the Sector Scope board's day %.
        self.prev_closes = PrevCloses()

    # --- ingestion ------------------------------------------------------------

    def set_instruments(self, instruments: list[Instrument]) -> None:
        self.instruments = instruments
        for inst in instruments:
            self.books.setdefault(inst.symbol, SymbolCandleBook(inst.symbol))

    # Sources whose OHLC is the broker's own (getCandleData): they replace a
    # stored minute. Everything else is the live feed and merges into it.
    AUTHORITATIVE_SOURCES = frozenset({"reconcile", "backfill"})

    def ingest_minute(self, candle, source: str = "websocket"):
        """Store a 1-minute candle; returns the candle now stored for that
        minute (the merged one when a live piece completed an earlier piece)."""
        book = self.books.get(candle.symbol)
        if book is None:
            book = SymbolCandleBook(candle.symbol)
            self.books[candle.symbol] = book
        stored = book.add_minute(candle, live=source not in self.AUTHORITATIVE_SOURCES)
        # close of the NEWEST minute: a late piece of an older minute must not
        # roll the last price back
        self.last_prices[candle.symbol] = book.last_price
        self.last_candle_at = datetime.now(IST)
        self.feed_source = source
        return stored

    def ingest_ltp_snapshot(self, snapshot: dict[str, dict]) -> int:
        """REST fallback: fold an LTP snapshot into the current minute candle.

        When the WebSocket stalls, a poller calls this every ~15-30s with fresh
        LTPs. We accumulate them into the current minute's OHLC and flush the
        completed minute when the clock rolls over -- mirroring the WS path so
        SP/breakout/CZ keep working off REST data.
        """
        now = datetime.now(IST)
        minute_start = now.replace(second=0, microsecond=0)
        flushed = 0
        for symbol, row in snapshot.items():
            ltp = row.get("ltp", 0)
            if ltp <= 0:
                continue
            vol = row.get("vol", 0.0)  # day-cumulative; per-minute = delta
            self.last_prices[symbol] = ltp
            agg = self._fallback_building.get(symbol)
            if agg is None or agg["start"] != minute_start:
                if agg is not None:
                    self.ingest_minute(
                        Candle(
                            symbol=symbol,
                            start=agg["start"],
                            end=agg["start"] + timedelta(minutes=1),
                            open=agg["o"],
                            high=agg["h"],
                            low=agg["l"],
                            close=agg["c"],
                            volume=max(0.0, agg.get("vol_last", 0.0) - agg.get("vol_open", 0.0)),
                        ),
                        source="rest_fallback",
                    )
                    flushed += 1
                self._fallback_building[symbol] = {
                    "start": minute_start,
                    "o": ltp,
                    "h": ltp,
                    "l": ltp,
                    "c": ltp,
                    "vol_open": vol,
                    "vol_last": vol,
                }
            else:
                agg["h"] = max(agg["h"], ltp)
                agg["l"] = min(agg["l"], ltp)
                agg["c"] = ltp
                agg["vol_last"] = vol
        # Mark the feed alive on REST fallback even before a full minute flushes,
        # so feed_health reflects recovery immediately and the watchdog stops
        # re-triggering. (Without this, last_candle_at only advances on a minute
        # roll-over, leaving the feed "stale" for up to ~60s after failover.)
        if snapshot:
            self.last_candle_at = datetime.now(IST)
            self.feed_source = "rest_fallback"
        return flushed

    def feed_health(self) -> dict:
        """Snapshot of feed health for the /api/feed-status endpoint."""
        age = None
        if self.last_candle_at is not None:
            age = (datetime.now(IST) - self.last_candle_at).total_seconds()
        return {
            "source": self.feed_source,
            "last_candle_at": self.last_candle_at,
            "seconds_since_last_candle": round(age, 1) if age is not None else None,
            "candles_ingested": sum(len(b._minutes) for b in self.books.values()),
            "stocks_with_price": sum(1 for p in self.last_prices.values() if p > 0),
        }

    def update_market_data(
        self, index_pct: dict[str, float], pct_changes: dict[str, float]
    ) -> None:
        self.index_pct = index_pct
        self.pct_changes = pct_changes

    def seed_index_board(self, indices: dict[str, dict]) -> None:
        """Last session's index quotes, loaded while the market is closed.

        Fills the board only; unlike `update_indices` it does not feed the
        market-direction logic, which is for live quotes.
        """
        self.indices = indices
        self.indices_updated_at = datetime.now(IST)

    def update_indices(self, indices: dict[str, dict]) -> None:
        """Store live index data (name -> {ltp, pct_change, sector}) and feed the
        broad-index % changes into market-direction logic.
        """
        from app.core.indices import DIRECTION_INDICES

        self.indices = indices
        self.indices_updated_at = datetime.now(IST)
        self.index_pct = {
            name: data["pct_change"] for name, data in indices.items() if name in DIRECTION_INDICES
        }

    # --- Part 1: Sector Scope -------------------------------------------------

    def run_sector_scope(self) -> None:
        direction = determine_market_direction(self.index_pct)
        self.state.market_direction = direction
        strengths = compute_sector_strength(self.instruments, self.pct_changes, direction)
        self.state.sector_strength = strengths

        # A sector is "bearish" (for SP inversion) when its strength is negative.
        self._sector_is_bearish = {s.sector: s.strength < 0 for s in strengths}

        self.state.sector_stocks = {
            s.sector: rank_sector_stocks(
                s.sector,
                self.instruments,
                self.pct_changes,
                self.last_prices,
                self._sector_is_bearish.get(s.sector, False),
            )
            for s in strengths
        }
        self._touch()

    # --- Part 2: SP ranking ---------------------------------------------------

    def run_sp(self, finalized: bool) -> None:
        """Compute the SP view. `finalized=True` after the 1H candle closes.

        Each stock's bias is derived from its own 1st 5M candle (Part 2.3), so
        SP no longer depends on sector direction here.
        """
        self.state.sp_view = build_sp_snapshot(
            self.instruments,
            self.books,
            self.pct_changes,
            finalized,
            self.cumulative_first_candles(),
        )
        self.state.sp_finalized = finalized
        self._touch()

    def resolved_slots(self, symbol: str, now: datetime | None = None) -> dict:
        """Best 09:15-to-close candle per 5M slot for one stock: the locked official
        one, else the best sp_live has."""
        now, book = now or datetime.now(IST), self.books.get(symbol)
        days = [d for d in (self.sp_tracker.trade_date, book.trading_date if book else None) if d]
        return self.sp_official.apply(
            symbol, max(days, default=None), now,
            lambda: resolve_slots(book, self.sp_tracker, symbol, now),
        )

    def cumulative_first_candles(self) -> dict[str, dict]:
        """symbol -> {timeframe label: Candle} for every CLOSED timeframe, from
        the exact sources (broker minutes / exchange day OHLC). Timeframes not
        closed yet are left to the book's own first candle."""

        now = datetime.now(IST)
        out: dict[str, dict] = {}
        for inst in self.instruments:
            r = self.resolved_slots(inst.symbol, now)
            if r["date"] is None:
                continue
            per: dict = {}
            for tf, idx in TF_SLOT.items():
                c = r["slots"][idx]
                if c is None:
                    continue
                start = IST.localize(datetime.combine(r["date"], time(9, 15)))
                per[tf] = Candle(
                    symbol=inst.symbol, start=start,
                    end=start + timedelta(minutes=5 * (idx + 1)),
                    open=c[0], high=c[1], low=c[2], close=c[3],
                )
            if per:
                out[inst.symbol] = per
        return out

    # --- Part 3: Breakout Filter (independent) --------------------------------

    def _exact_first_hour_zones(self, now: datetime) -> dict[str, tuple]:
        """symbol -> (high, low, close) of 09:15-10:15, exact sources only.

        resolve_slots' last slot (index 11) IS the cumulative 09:15-10:15
        candle, and it reports which source filled it. Only "broker"
        (getCandleData minutes) and "exchange" (the exchange's own day OHLC)
        are trustworthy; "ticks" means our tick-sampled candles, whose high sits
        below the real one and whose low sits above it. Feeding a tick zone to
        the breakout scan invents breaks the market never printed, so those
        symbols are left out and the scan skips them until the first-hour
        repair makes them exact.
        """
        from app.engine.sp_live import SLOT_COUNT, SRC_BROKER, SRC_EXCHANGE, slot_close

        today = session_day(now)
        out: dict[str, tuple] = {}
        for inst in self.instruments:
            sym = inst.symbol
            cached = self._breakout_zones.get(sym)
            if cached is not None and cached[0] == today:
                out[sym] = cached[1:]
                continue
            try:
                r = self.resolved_slots(sym, now)
            except Exception:  # one bad book must not stop the whole scan
                continue
            if r.get("date") != today:
                continue
            i = SLOT_COUNT - 1  # 09:15-10:15
            slot, src = r["slots"][i], r["src"][i]
            if slot is None or src not in (SRC_BROKER, SRC_EXCHANGE):
                continue
            if src == SRC_EXCHANGE:
                # The zone is frozen for the day below, so take it only once
                # this stock's own ticks have moved past 10:15. Until then ticks
                # of 10:10-10:15 may still be on the way and the high / low can
                # still widen; freezing early kept the narrower zone all day.
                # After the session no tick will come: a restart in the evening
                # takes the slot saved in the morning if the feed reached 10:15.
                live = self.sp_tracker.live(sym)
                passed = live is not None and live[4] >= slot_close(today, i)
                over = ((today != now.astimezone(IST).date() or now.astimezone(IST).time() > MARKET_CLOSE)
                        and not (r.get("stale") or [True])[-1])
                if not passed and not over:
                    continue
            zone = (slot[1], slot[2], slot[3])  # (o, h, l, c) -> high, low, close
            self._breakout_zones[sym] = (today, *zone)
            self._zones_unsaved = True
            out[sym] = zone

        total = len(self.instruments)
        if total and self._breakout_zone_reported != (today, len(out)):
            self._breakout_zone_reported = (today, len(out))
            if len(out) < total:
                logger.info(
                    "breakout zones: %d/%d exact; %d stock(s) skipped until the "
                    "first-hour repair makes their 09:15-10:15 zone exact",
                    len(out), total, total - len(out),
                )
            else:
                logger.info("breakout zones: all %d exact", total)
        return out

    # Zones added since the last save (see dump_breakout_zones).
    _zones_unsaved = False

    def dump_breakout_zones(self) -> tuple[date, str] | None:
        """(day, JSON) of today's exact zones when there are new ones to save."""
        if not self._zones_unsaved:
            return None
        self._zones_unsaved = False
        zones = dict(self._breakout_zones)
        day = max(z[0] for z in zones.values())
        return day, json.dumps({s: z[1:] for s, z in zones.items() if z[0] == day}, separators=(",", ":"))

    def load_breakout_zones(self, day: date, raw: str) -> int:
        """Restore zones saved earlier in `day`. Without them a restart left every
        stock unjudged until its next tick, and the board stayed empty."""
        n = 0
        for sym, v in json.loads(raw or "{}").items():
            high, low, close = (float(x) for x in v)
            if high >= low > 0:
                self._breakout_zones.setdefault(sym, (day, high, low, close))
                n += 1
        return n

    def breakout_judged(self, symbol: str, day: date) -> bool:
        """Did the scan really look at this stock on `day`? It skips a stock whose
        09:15-10:15 zone is not exact yet or whose book is still on another day;
        "skipped" must not be shown as "no break"."""
        zone, book = self._breakout_zones.get(symbol), self.books.get(symbol)
        return zone is not None and zone[0] == day and book is not None and book.trading_date == day

    # Ticks are folded into minutes in exchange order, but a minute is closed by
    # the clock. A stock's minute is complete once we have processed one of its
    # trades from after it; a stock that rarely trades is complete once the whole
    # feed is past it by more than the 5s cycle that stores leftover ticks.
    OWN_TICK_MARGIN = timedelta(seconds=2)
    FEED_MARGIN = timedelta(seconds=6)
    FEED_SILENT = timedelta(seconds=60)
    _feed_mark: tuple = (None, None)     # (newest trade seen by the last scan, when it last moved)

    def _settled(self, now: datetime):
        """symbol -> (complete up to, newest trade) for ``detect_breakout``; None when
        there is no live feed today yet (just restarted, replay)."""
        tracker = getattr(self, "sp_tracker", None)
        newest = getattr(tracker, "feed_last", None)
        if newest is None or newest.astimezone(IST).date() != now.date():
            return None
        if newest != self._feed_mark[0]:
            self._feed_mark = (newest, now)
        # Feed down (REST prices take over), or the session is over: nothing more is
        # on its way, so no margin. Only the minute it stopped in stays unfinished.
        down = self.feed_source == "rest_fallback" or now - self._feed_mark[1] > self.FEED_SILENT
        whole_feed = newest if down else newest - self.FEED_MARGIN

        def reach(symbol: str) -> tuple[datetime, datetime]:
            own = tracker.live(symbol)
            upto = max(whole_feed, own[4] - self.OWN_TICK_MARGIN) if own is not None else whole_feed
            return upto, newest

        return reach

    # Breaks found by the last scan: (symbol, direction) -> time.
    _last_breaks: dict = {}

    # The regular 15s scan and the quick one can fire together, and both write
    # the breakout caches.
    _breakout_lock = threading.Lock()

    def run_breakout_filter(self) -> None:
        with self._breakout_lock:
            self._scan_breakouts()
        self._touch()

    def run_breakout_quick(self) -> bool:
        """Same scan, for the seconds in between: reports (and wakes the push)
        only when a break appeared, changed or was withdrawn. Returns that."""
        with self._breakout_lock:
            changed = self._scan_breakouts()
        if changed:
            self._touch()
        return changed

    def _scan_breakouts(self) -> bool:
        """Refresh state.breakout_filter; True when the set of breaks moved."""
        before = self._last_breaks
        triples = [
            (inst.symbol, inst.sector, self._sector_is_bearish.get(inst.sector, False))
            for inst in self.instruments
        ]
        now = datetime.now(IST)
        today = session_day(now)        # closed: the last session's breaks stay on the board
        first_today = self.state.breakout_scan_date != today
        self.state.breakout_filter = build_breakout_filter(
            triples,
            self.books,
            cache=self._breakout_scan_cache,
            trading_date=today,
            zones=self._exact_first_hour_zones(now),
            require_exact_zone=True,
            settled=self._settled(now),
        )
        # Record that the engine has now judged today, even when the scan found
        # nothing: "no breaks yet" is a real answer and the payload builder must
        # be able to tell it apart from "the engine has not looked".
        self.state.breakout_scan_date = today

        after = {(e.symbol, e.direction): e.breakout_time for e in self.state.breakout_filter}
        self._last_breaks = after
        if not first_today:
            gone = [k for k in before if k not in after]
            if gone:
                logger.info("breakout board: %d withdrawn (candle or zone corrected): %s", len(gone),
                            ", ".join(f"{s} {before[(s, d)].astimezone(IST):%H:%M}" for s, d in gone[:15]))
            # One line per new break with the delay a trader would feel.
            new = [k for k in after if k not in before]
            if len(new) > 15:       # books just reloaded after a restart
                logger.info("breakout board: %d breaks on the board", len(after))
                new = []
            for sym, direction in new:
                t = after[(sym, direction)]
                logger.info("breakout board: %s %s closed %s, on the board %.0fs later",
                            sym, direction, t.astimezone(IST).strftime("%H:%M"),
                            (datetime.now(IST) - t).total_seconds())
        return after != before

    # --- live prices for the Sector Scope board -------------------------------

    def newest_price(self, symbol: str) -> tuple[float | None, datetime | None]:
        """(price, trade time) of the last trade we know for a stock.

        ``last_prices`` is the close of the last finished minute, so it runs up to
        a minute behind the day % (which reads every tick). The tracker has each
        stock's newest trade. While prices come from REST it is the older one."""
        lv = self.sp_tracker.live(symbol)
        price = self.last_prices.get(symbol) or None
        if lv is not None and (self.feed_source != "rest_fallback" or not price):
            return lv[3], lv[4]
        return price, None

    def day_open(self, symbol: str, day: date) -> float | None:
        """Today's opening price: the exchange's, else that of our first candle."""
        if self.sp_tracker.trade_date == day:
            known = self.sp_tracker.live(symbol) or next((c for c in self.sp_tracker.slots(symbol) if c), None)
            if known:
                return known[0]
        book = self.books.get(symbol)
        return book.day_open(day) if book is not None else None

    # --- Part 4: Consolidation Zone (independent) -----------------------------

    # The timed scan and the ones after a candle repair can overlap; both rewrite
    # state.cz_events from what they read of it.
    _cz_lock = threading.Lock()

    def run_cz(self, force: bool = False) -> None:
        """Rescan every stock's zones. ``force``: also while the server is starting."""
        if self.restoring and not force:
            self.cz_changed = False
            return
        with self._cz_lock:
            self._scan_cz()

    def _day_marks(self, symbol: str, today: date, closes: list[datetime], reach) -> list:
        """The exchange's day (high, low) at each 1H close of today, None where unknown."""
        day, marks = self._cz_marks.get(symbol, (None, None))
        if day != today:
            marks = [None] * len(closes)
            self._cz_marks[symbol] = (today, marks)
        for i, close in enumerate(closes):
            if marks[i] is None and reach is not None and reach[0] >= close:
                marks[i] = self.sp_tracker.hour_mark(symbol, i)
                self._cz_marks_unsaved |= marks[i] is not None
        zone = self._breakout_zones.get(symbol)     # exact 09:15-10:15, kept over restarts
        if zone is not None and zone[0] == today:
            return [zone[1:3], *marks[1:]]
        return list(marks)

    def dump_cz_marks(self) -> tuple[date, str] | None:
        """(day, JSON) of today's hour marks when there are new ones to save."""
        if not self._cz_marks_unsaved:
            return None
        self._cz_marks_unsaved = False
        rows = dict(self._cz_marks)
        day = max(d for d, _ in rows.values())
        return day, json.dumps({s: m for s, (d, m) in rows.items() if d == day and any(m)},
                               separators=(",", ":"))

    def load_cz_marks(self, day: date, raw: str) -> int:
        """Restore marks saved earlier in `day`: hours that closed before a restart
        keep their exact high / low."""
        n = 0
        for sym, saved in json.loads(raw or "{}").items():
            marks = [(float(m[0]), float(m[1])) if m else None for m in saved]
            if len(marks) == len(HOUR_CANDLES):
                self._cz_marks.setdefault(sym, (day, marks))
                n += 1
        return n

    def cz_close_calls(self) -> list[str]:
        """Stocks with a zone decision that one missed tick could flip, the closest
        call first (more are found than the broker's rate limit lets us check)."""
        from app.engine.sp_live import hour_close

        today = datetime.now(IST).date()
        closes = [hour_close(today, i) for i in range(len(HOUR_CANDLES))]
        out = []
        for inst in self.instruments:
            book = self.books.get(inst.symbol)
            if book is None or book.trading_date != today:
                continue
            marks = self._day_marks(inst.symbol, today, closes, None)
            gap = cz_close_call(inst.symbol, inst.sector, book, day_marks=marks)
            if gap is not None:
                out.append((gap, inst.symbol))
        return [sym for _gap, sym in sorted(out)]

    def cz_unconfirmed(self, margin_pct: float = 0.1) -> list[str]:
        """Stocks on the page whose zone the broker's candle should settle now:

        * the last finished minute closed outside an active zone, but no break is
          recorded (our sampled close and the scan disagree);
        * the breaking close is within ``margin_pct`` % of the edge and only
          tick-sampled, so the real close may well be inside;
        * the minute before the break is missing (a restart, a feed gap): the zone
          may have broken in it, so the time shown is too late."""
        today = datetime.now(IST).date()
        out = []
        for sym, evts in list(self.state.cz_events.items()):
            book = self.books.get(sym)
            if book is None or book.last_price <= 0 or book.trading_date != today:
                continue
            for e in evts:
                if e.breakout_time is None:
                    if not e.base_low <= book.last_price <= e.base_high:
                        out.append(sym)
                        break
                    continue
                start = e.breakout_time - timedelta(minutes=1)
                minute = book.minute_at(start)
                edge = e.base_low if e.status is CZStatus.BREAKDOWN else e.base_high
                if (minute is not None and not book.is_exact(minute.start)
                        and (abs(minute.close - edge) <= e.base_high * margin_pct / 100.0
                             or book.minute_at(start - timedelta(minutes=1)) is None)):
                    out.append(sym)
                    break
        return out

    def _scan_cz(self) -> None:
        from app.engine.sp_live import hour_close

        cz: dict[str, list] = {}
        now = datetime.now(IST)
        today = now.date()
        old = self.state.cz_events
        if not any(b.trading_date == today for b in list(self.books.values())) and not any(
            e.formation_time.astimezone(IST).date() == today for evts in old.values() for e in evts
        ):
            # No trading today (holiday), or not yet: keep the last session's zones.
            self.cz_changed = False
            return
        # Terminal states are sticky: once a BREAKOUT/BREAKDOWN has been shown it
        # does not vanish because a tick-built candle was merged with a late tick.
        # The engine is direction-neutral and deterministic, so when it DOES
        # report a break for the same zone, its result wins; the prior break is
        # only kept when the engine now says the zone is still active. The one
        # exception: the broker's own candle for the breaking minute is in, and
        # it closed inside the zone. Then there was no break. "Same zone" = same
        # CZ number AND same base, so a stale break is never pasted onto a
        # different zone.
        _TERMINAL = frozenset(("BREAKOUT", "BREAKDOWN"))
        prev_terminal: dict[tuple[str, int], object] = {
            (e.symbol, e.cz_number): e
            for evts in old.values()
            for e in evts
            if e.status.value in _TERMINAL
        }
        # ponytail: seed from prior state's today-events for EVERY symbol so a
        # per-tick recompute never wipes DB-restored events the engine can't
        # rebuild — symbols outside self.instruments (replay subset), or with no
        # book / no fresh events. Recompute below overwrites per symbol.
        # Yesterday's events are dropped here on day rollover.
        for sym, evts in old.items():
            carried = [
                e for e in evts if e.formation_time.astimezone(IST).date() == today
            ]
            if carried:
                cz[sym] = carried
        closes = [hour_close(today, i) for i in range(len(HOUR_CANDLES))]
        settled = self._settled(now)
        clock_now = now.time()
        for inst in self.instruments:
            book = self.books.get(inst.symbol)
            if book is None or book.trading_date != today:
                continue        # nothing of today yet -> keep the carried events
            clock = book.latest_minute_end()
            # clock is already a time in IST (from _ist_time), compare directly.
            # No 1m data before CZ_START → keep the carried-forward events above.
            if clock is None or clock < CZ_START:
                continue
            reach = settled(inst.symbol) if settled is not None else None
            if reach is not None and clock_now >= CZ_LAST_HOUR_SCAN:
                # Trading stopped at 15:15 (auction), so no later trade will ever
                # confirm the last hour's final minute. The clock does.
                reach = (max(reach[0], closes[-1]), reach[1])
            marks = self._day_marks(inst.symbol, today, closes, reach)
            if clock_now >= CZ_FINAL_SCAN:
                reach = None    # same for the 15:30 close: every stored minute counts
            # Every stock is scanned for both directions; the sector's live
            # bullish/bearish state is deliberately NOT an input to CZ.
            # Memoised on everything the result depends on: the candles (book
            # revision), how many of the newest minutes are not complete yet, and
            # the exchange's hour marks. Rescanning the same input can only give
            # the same answer, so only books that printed or repaired a minute
            # are walked again. This is what makes a sub-minute scan affordable.
            # `today` is part of the key as well: the cached list is already
            # date-filtered, so a book that printed no new candle across a day
            # rollover must never serve yesterday's events as today's.
            key = (book.revision, inst.sector, today, tuple(marks),
                   book.unsettled(reach[0]) if reach is not None else 0)
            hit = self._cz_scan_cache.get(inst.symbol)
            if hit is not None and hit[0] == key:
                cached = hit[1]
            else:
                events = evaluate_symbol_cz(inst.symbol, inst.sector, book, day_marks=marks, reach=reach)
                # Only keep events from today to prevent stale carry-over
                # when books still hold yesterday's rehydrated candles.
                todays_events = [
                    e for e in events if e.formation_time.astimezone(IST).date() == today
                ]
                # [] = judged, no zone; None = no 1st hour in the book yet
                cached = latest_cz_per_number(todays_events) if todays_events else (
                    [] if book.hour_candle(0) is not None else None)
                self._cz_scan_cache[inst.symbol] = (key, cached)
            if cached:
                # Copy before the sticky-terminal merge below: the cached list
                # must stay exactly what the engine returned, or a carried-over
                # status would be baked into it and replayed on every later hit.
                collapsed = [e.model_copy(deep=True) for e in cached]
                for e in collapsed:
                    prior = prev_terminal.get((e.symbol, e.cz_number))
                    if (
                        prior is not None
                        and e.status.value not in _TERMINAL
                        and same_cz_zone(prior, e)
                        and not book.is_exact(prior.breakout_time - timedelta(minutes=1))
                    ):
                        e.status = prior.status
                        e.signal = prior.signal
                        e.breakout_time = prior.breakout_time
                cz[inst.symbol] = collapsed
            elif cached is not None:
                # Engine had a valid base (1st hour closed) and formed nothing:
                # its verdict is authoritative for this symbol. Purge any
                # DB-restored/carried ghost — a zone the old partial-hour logic
                # once stamped (e.g. formed=11:09) that the fixed engine no
                # longer reproduces. Without this the ghost is served all day.
                cz.pop(inst.symbol, None)
            # else: no valid base yet (book rehydrating) -> keep carried events.
        self.state.cz_events = cz
        self._note_cz_moves(old, cz, today)
        self._log_cz_summary(cz)

        # Only report "state moved" when the CZ rows actually moved.
        #
        # _touch() is not free: it bumps state.updated_at, which wakes the
        # full-state broadcaster into rebuilding the ~200-stock payload + the
        # CZ payload + SP meta and pushing all three. At the 15s scan cadence
        # that ran four times a minute and starved the event loop on a 0.1-CPU /
        # 512Mi instance -- Render killed the service on "health check timed
        # out" every few minutes on 2026-12-17.
        #
        # The scan itself is cheap (memoised per book revision), so the cadence
        # can stay at 15s as long as the EXPENSIVE half only runs when there is
        # something new to send.
        signature = self._cz_signature(cz)
        self.cz_changed = signature != getattr(self, "_last_cz_signature", None)
        if self.cz_changed:
            self._last_cz_signature = signature
            self._touch()

    def _note_cz_moves(self, old: dict[str, list], cz: dict[str, list], today: date) -> None:
        """Log what a trader sees change, with its delay, and remember the stored
        rows that are no longer true (see ``cz_corrections``)."""
        def rows(state):
            return {(e.symbol, e.cz_number): e for evts in state.values() for e in evts
                    if e.formation_time.astimezone(IST).date() == today}

        before, after = rows(old), rows(cz)
        gone, withdrawn, fresh = [], [], []
        for key, e in before.items():
            cur = after.get(key)
            if cur is None:
                self.cz_corrections[key] = None
                gone.append(f"{e.symbol} CZ{e.cz_number}")
            elif e.breakout_time is not None and cur.breakout_time is None:
                self.cz_corrections[key] = cur
                withdrawn.append(f"{e.symbol} CZ{e.cz_number} {e.breakout_time.astimezone(IST):%H:%M}")
        for key, e in after.items():
            prev = before.get(key)
            if prev is None:
                self.cz_corrections.pop(key, None)
            if e.breakout_time is not None and (prev is None or prev.breakout_time is None):
                self.cz_corrections.pop(key, None)
                fresh.append(e)
        if gone:
            logger.info("CZ: %d zone(s) removed (candles corrected): %s", len(gone), ", ".join(gone[:20]))
        if withdrawn:
            logger.info("CZ: %d break(s) withdrawn (the minute closed inside the zone): %s",
                        len(withdrawn), ", ".join(withdrawn[:20]))
        if len(fresh) > 15 or not before:       # just restarted, or an hour of repairs
            if fresh:
                logger.info("CZ: %d breaks on the page", len(fresh))
            return
        now = datetime.now(IST)
        for e in fresh:
            logger.info("CZ: %s CZ%d %s closed %s, on the page %.0fs later", e.symbol, e.cz_number,
                        e.status.value, e.breakout_time.astimezone(IST).strftime("%H:%M"),
                        (now - e.breakout_time).total_seconds())

    @staticmethod
    def _cz_signature(cz: dict[str, list]):
        """Everything about the CZ rows that a client or the DB can observe.

        Covers every CZEvent field that reaches build_cz_payload and
        save_cz_events, so no visible change can slip through unbroadcast.
        (`category` is derived from the static instrument list, not from the
        event, so it cannot change without one of these changing too.)
        """
        return tuple(
            (
                sym,
                tuple(
                    (
                        e.cz_number,
                        e.base_high,
                        e.base_low,
                        e.cz_range,
                        e.formation_time,
                        e.last_seen_time,
                        e.breakout_time,
                        e.status,
                        e.signal,
                        e.sector,
                    )
                    for e in evts
                ),
            )
            for sym, evts in sorted(cz.items())
        )

    def _log_cz_summary(self, cz: dict[str, list]) -> None:
        """One INFO line whenever the CZ scanner's totals change (not every
        minute), so production logs show what the scanner holds."""
        counts = {"ACTIVE": 0, "BREAKOUT": 0, "BREAKDOWN": 0}
        for evts in cz.values():
            for e in evts:
                counts[e.status.value] = counts.get(e.status.value, 0) + 1
        summary = (len(cz), tuple(sorted(counts.items())))
        if summary == getattr(self, "_last_cz_summary", None):
            return
        self._last_cz_summary = summary
        logger.info(
            "CZ scan: %d stocks with zones | active=%d breakout=%d breakdown=%d",
            len(cz), counts["ACTIVE"], counts["BREAKOUT"], counts["BREAKDOWN"],
        )

    # --- Open Interest --------------------------------------------------------

    def update_oi(self, oi_raw: dict[str, dict]) -> None:
        """Fold a fresh OI fetch (symbol -> {ltp, price_change, ..., oi}) into
        classified per-stock + per-sector buildup views.

        Baseline for OI change is prev_day_oi; if absent for a symbol (first
        run, no DB seed), we seed it with the current OI so the first reading is
        NEUTRAL rather than a spurious huge change.
        """
        self._latest_oi_raw = oi_raw
        sector_of = {i.symbol: i.sector for i in self.instruments}

        stock_oi = []
        for symbol, row in oi_raw.items():
            sector = sector_of.get(symbol)
            if sector is None:
                continue
            prev = self.prev_day_oi.get(symbol)
            if prev is None:
                # No baseline yet -> seed with current so today's change starts
                # at 0 (NEUTRAL) until a real prev-day close is available.
                self.prev_day_oi[symbol] = row["oi"]
                prev = row["oi"]
            stock_oi.append(
                build_stock_oi(
                    symbol=symbol,
                    sector=sector,
                    ltp=row["ltp"],
                    price_change=row["price_change"],
                    price_change_pct=row["price_change_pct"],
                    oi=row["oi"],
                    prev_oi=prev,
                )
            )

        # Aggregate per sector.
        by_sector: dict[str, list] = {}
        for s in stock_oi:
            by_sector.setdefault(s.sector, []).append(s)
        sector_oi = [aggregate_sector_oi(sec, lst) for sec, lst in by_sector.items()]
        sector_oi.sort(key=lambda x: x.total_oi, reverse=True)

        self.state.stock_oi = stock_oi
        self.state.sector_oi = sector_oi
        self.state.oi_updated_at = datetime.now(IST)
        self._touch()

    def set_prev_day_oi(self, baseline: dict[str, float]) -> None:
        """Seed the prev-day OI baseline (from the DB on startup)."""
        self.prev_day_oi.update(baseline)

    def _prev_close_day(self, index: str, expiry: str, basis: str) -> str | None:
        """ISO date of the baseline's closing session, when known."""
        day = self.prev_close_date.get(f"{index}:{expiry}")
        return day.isoformat() if day is not None and basis != "unavailable" else None

    def _with_prev_close_change(self, index: str, expiry: str, raw_strikes: list[dict]):
        """Attach call/put OI change = current OI - previous day's CLOSING OI, per strike.

        The baseline is `prev_close_oi[index:expiry]`: the previous session's
        stored closing chain (loaded from our own DB), or Angel's getOIData daily
        close when that is not stored. See app/engine/oi_prev_close.py.

        The WebSocket `open_interest_change_percentage` is NOT used: Angel does
        not support OI change in its feeds, and that field produced prev ~=
        current (changes ~0), which made "Prev Total" equal "Current Total".

        Returns (rows, basis): basis "prev_close" when a baseline exists, else
        "unavailable" with every change 0 -- a wrong baseline is worse than none,
        so callers must not present those zeros as real.
        """
        from app.engine import sensex_oi
        from app.engine.oi_prev_close import rebase_strikes

        base = self.prev_close_oi.get(f"{index}:{expiry}")
        if base and index in sensex_oi.INDICES:
            base = self.prev_close_oi[f"{index}:{expiry}"] = sensex_oi.with_untraded(base, raw_strikes)
        rows = []
        for r in raw_strikes:
            row = {**r}
            row.pop("call_prev_oi", None)
            row.pop("put_prev_oi", None)
            row["call_oi_change"] = row["put_oi_change"] = 0.0
            rows.append(row)
        if not base:
            return rows, "unavailable"
        return rebase_strikes(rows, base), "prev_close"

    def update_oi_analytics(self, index: str, chain: dict) -> None:
        # Callers run this in worker threads (CPU-heavy); the lock keeps two
        # loops updating the same index one at a time, as on the event loop.
        with self._oi_lock:
            self._update_oi_analytics(index, chain)

    def _update_oi_analytics(self, index: str, chain: dict) -> None:
        """Fold a fresh option chain into PCR/MaxPain analytics + append a
        build-up snapshot for the intraday time series.

        Supports both single-expiry (legacy) and multi-expiry chain format:
        - Single: {expiry, spot, strikes: [...]}
        - Multi: {expiries: [...], spot, strikes_by_expiry: {expiry: [...]}}
        """
        from app.engine.oi_analytics import StrikeRow, build_oi_analytics

        now = datetime.now(IST)
        bucket = now.strftime("%H:00")

        # Detect multi-expiry format
        if "strikes_by_expiry" in chain:
            # Multi-expiry format
            spot = chain.get("spot", 0.0)
            first_expiry = None
            for expiry, raw_strikes in chain.get("strikes_by_expiry", {}).items():
                if not raw_strikes:
                    continue
                if first_expiry is None:
                    first_expiry = expiry

                enriched, basis = self._with_prev_close_change(index, expiry, raw_strikes)

                rows = [StrikeRow(**r) for r in enriched]
                analytics = build_oi_analytics(index, expiry, spot, rows)
                analytics.change_basis = basis
                analytics.prev_close_date = self._prev_close_day(index, expiry, basis)
                analytics.as_of = chain.get("as_of") or now.isoformat()
                # Store per-expiry analytics
                self.state.oi_analytics[f"{index}:{expiry}"] = analytics.model_dump()

                # Append build-up point per expiry
                series = self.state.oi_buildup.setdefault(f"{index}:{expiry}", [])
                point = {
                    "time": bucket,
                    "total_call_oi": analytics.total_call_oi,
                    "total_put_oi": analytics.total_put_oi,
                    "pcr_oi": analytics.pcr_oi,
                    "max_pain": analytics.max_pain,
                }
                if series and series[-1]["time"] == bucket:
                    series[-1] = point
                else:
                    series.append(point)

            if first_expiry and f"{index}:{first_expiry}" in self.state.oi_analytics:
                self.state.oi_analytics[index] = self.state.oi_analytics[f"{index}:{first_expiry}"]
                self.state.oi_buildup[index] = self.state.oi_buildup.get(f"{index}:{first_expiry}", [])
        else:
            # Single-expiry format (legacy)
            raw_strikes = chain.get("strikes", [])
            if not raw_strikes:
                return

            enriched, basis = self._with_prev_close_change(index, chain.get("expiry", ""), raw_strikes)

            rows = [StrikeRow(**r) for r in enriched]
            analytics = build_oi_analytics(index, chain.get("expiry", ""), chain.get("spot", 0.0), rows)
            analytics.change_basis = basis
            analytics.prev_close_date = self._prev_close_day(index, chain.get("expiry", ""), basis)
            analytics.as_of = chain.get("as_of") or now.isoformat()
            self.state.oi_analytics[index] = analytics.model_dump()

            # Append one build-up point per ~hour bucket (dedupe by HH:00).
            series = self.state.oi_buildup.setdefault(index, [])
            point = {
                "time": bucket,
                "total_call_oi": analytics.total_call_oi,
                "total_put_oi": analytics.total_put_oi,
                "pcr_oi": analytics.pcr_oi,
                "max_pain": analytics.max_pain,
            }
            if series and series[-1]["time"] == bucket:
                series[-1] = point  # update current bucket
            else:
                series.append(point)

        self.state.oi_updated_at = now
        self._touch()

    # --- DMPE / MPI -----------------------------------------------------------

    def run_mpi(self) -> None:
        """Compute the Market Participation Index from current orchestrator state."""
        from app.engine.mpi_engine import compute_mpi
        from app.engine.technical_engine import compute_vwap_score, detect_structure

        ext = self.state.mpi_external_inputs
        nifty_pct = self.index_pct.get("NIFTY 50", 0.0)
        banknifty_pct = self.index_pct.get("BANK NIFTY", 0.0)
        finnifty_pct = self.index_pct.get("FIN NIFTY", 0.0)
        midcap_pct = self.index_pct.get("MIDCPNIFTY", self.index_pct.get("MIDCAP SELECT", 0.0))

        pct_vals = list(self.pct_changes.values())
        advancing = sum(1 for p in pct_vals if p > 0.1)
        declining = sum(1 for p in pct_vals if p < -0.1)

        strengths = [s.strength for s in self.state.sector_strength]
        positive_secs = sum(1 for s in strengths if s > 0)

        oi_counts: dict[str, int] = {}
        for s in self.state.stock_oi:
            oi_counts[s.buildup.value] = oi_counts.get(s.buildup.value, 0) + 1

        # Walk every book to compute structure counts + above-VWAP count.
        orb_count = bos_count = choch_count = fakeout_count = inside_count = 0
        above_vwap_list: list[bool] = []
        range_pcts: list[float] = []
        completed_hour_count = 0
        total_vol = 0.0

        for inst in self.instruments:
            book = self.books.get(inst.symbol)
            if book is None or not book._minutes:
                continue
            ltp = self.last_prices.get(inst.symbol, 0.0)
            structure, _ = detect_structure(book)
            if structure == "ORB_BREAKOUT":
                orb_count += 1
            elif structure in {"BOS_BULLISH", "BOS_BEARISH"}:
                bos_count += 1
            elif structure == "CHOCH":
                choch_count += 1
            elif structure == "FAKEOUT":
                fakeout_count += 1
            elif structure == "INSIDE_BAR":
                inside_count += 1

            if ltp > 0:
                above_vwap, _, _ = compute_vwap_score(book, ltp)
                above_vwap_list.append(above_vwap)

            lme = book.latest_minute_end()
            if lme is not None:
                from app.core.timeframes import HOUR_CANDLES

                n = sum(1 for _, end in HOUR_CANDLES if end <= lme)
                if n > completed_hour_count:
                    completed_hour_count = n

            # Estimate traded value: last hour volume × ltp
            # ponytail: traded value approximation — last-minute volume × ltp × 210 stocks
            if book._minutes:
                total_vol += book._minutes[-1].volume * max(ltp, 1)

            # Avg range: last 1H high-low / ltp as pct
            if ltp > 0:
                h1 = (
                    book.hour_candle(completed_hour_count - 1) if completed_hour_count > 0 else None
                )
                if h1 is not None:
                    range_pcts.append((h1.high - h1.low) / ltp * 100.0)

        above_vwap_pct = (
            (sum(above_vwap_list) / len(above_vwap_list) * 100.0) if above_vwap_list else 50.0
        )
        # ponytail: total_traded_value_cr is an LTP×volume estimate in INR; dividing by 1e7 gives crores
        total_value_cr = total_vol / 1e7

        result = compute_mpi(
            nifty_pct=nifty_pct,
            banknifty_pct=banknifty_pct,
            finnifty_pct=finnifty_pct,
            midcap_pct=midcap_pct,
            advancing=advancing,
            declining=declining,
            positive_sector_count=positive_secs,
            total_sector_count=max(len(self.state.sector_strength), 1),
            sector_strengths=strengths,
            oi_buildup_counts=oi_counts,
            above_vwap_pct=above_vwap_pct,
            index_volume_ratio=ext.get("index_volume_ratio", 1.0),
            vix=ext.get("vix"),
            fii_net_cr=ext.get("fii_net_cr"),
            dii_net_cr=ext.get("dii_net_cr"),
            completed_hour_count=completed_hour_count,
            orb_breakout_count=orb_count,
            bos_count=bos_count,
            choch_count=choch_count,
            pct_hhhl=ext.get("pct_hhhl", 0.0),
            roc_pct=nifty_pct,
            atr_expansion_ratio=ext.get("atr_expansion_ratio", 1.0),
            failed_breakouts=fakeout_count,
            inside_bar_count=inside_count,
            range_pct=sum(range_pcts) / len(range_pcts) if range_pcts else 1.0,
            total_traded_value_cr=max(total_value_cr, 1.0),
            avg_market_depth_score=ext.get("avg_market_depth_score", 65.0),
            total_stocks=len(self.instruments),
        )
        self.state.mpi_state = result
        # Keep a rolling history (max 60 entries — full session at 1/min)
        entry = {
            "score": result.score,
            "classification": result.classification,
            "ad_ratio": result.ad_ratio,
            "above_vwap_pct": result.above_vwap_pct,
            "updated_at": result.updated_at,
        }
        h = self.state.mpi_history
        h.append(entry)
        if len(h) > 60:
            h.pop(0)
        self._touch()

    def run_dmpe(self) -> None:
        """Score every tracked F&O stock with DMPE and update state.dmpe_rankings."""
        from app.engine.beta_engine import get_beta
        from app.engine.dmpe_engine import DMPEResult, evaluate_stock_dmpe, _momentum_score_from_pct
        from app.engine.technical_engine import (
            compute_atr_pct,
            compute_remaining_atr_pct,
            compute_rs_score,
            compute_vwap,
            compute_vwap_score,
            compute_volume_ratio,
            detect_structure,
        )

        nifty_pct = self.index_pct.get("NIFTY 50", 0.0)
        mpi_score = self.state.mpi_state.score if self.state.mpi_state else 50.0
        nifty_move = self.state.nifty_expected_move

        oi_by_symbol: dict[str, str] = {s.symbol: s.buildup.value for s in self.state.stock_oi}
        sector_strength_map: dict[str, float] = {
            s.sector: s.strength for s in self.state.sector_strength
        }

        results: list[DMPEResult] = []
        for inst in self.instruments:
            book = self.books.get(inst.symbol)
            ltp = self.last_prices.get(inst.symbol, 0.0)
            if book is None or ltp <= 0:
                continue

            pct = self.pct_changes.get(inst.symbol, 0.0)
            beta = get_beta(inst.symbol)
            sec_str = sector_strength_map.get(inst.sector, 0.0)
            oi_type = oi_by_symbol.get(inst.symbol, "NEUTRAL")

            atr_pct = compute_atr_pct(book)
            rem_atr = compute_remaining_atr_pct(book, pct, atr_pct)
            vol_ratio = compute_volume_ratio(book)
            structure, struct_score = detect_structure(book)
            above_vwap, vwap_dist, vwap_sc = compute_vwap_score(book, ltp)
            vwap_val = compute_vwap(book) or ltp
            rs_ratio, rs_sc = compute_rs_score(pct, nifty_pct)
            momentum = _momentum_score_from_pct(pct, atr_pct)

            # ponytail: liquidity_score from category; no live market depth available
            if inst.is_nifty:
                liq_score = 85.0
            elif inst.is_liquid:
                liq_score = 70.0
            else:
                liq_score = 55.0

            try:
                r = evaluate_stock_dmpe(
                    symbol=inst.symbol,
                    sector=inst.sector,
                    is_nifty=inst.is_nifty,
                    is_liquid=inst.is_liquid,
                    nifty_expected_move=nifty_move,
                    beta=beta,
                    sector_strength=sec_str,
                    current_pct_change=pct,
                    ltp=ltp,
                    vwap=vwap_val,
                    above_vwap=above_vwap,
                    vwap_distance_pct=vwap_dist,
                    vwap_score=vwap_sc,
                    rs_score=rs_sc,
                    rs_ratio=rs_ratio,
                    volume_ratio=vol_ratio,
                    atr_pct=atr_pct,
                    remaining_atr_pct=rem_atr,
                    structure=structure,
                    structure_score=struct_score,
                    oi_type=oi_type,
                    liquidity_score=liq_score,
                    momentum_score=momentum,
                    mpi_score=mpi_score,
                )
                results.append(r)
            except Exception:
                logger.exception("DMPE eval failed for %s", inst.symbol)

        results.sort(key=lambda x: x.dmpe_score, reverse=True)
        for i, r in enumerate(results, 1):
            r.rank = i
        self.state.dmpe_rankings = results
        self._touch()

    def _touch(self) -> None:
        self.state.updated_at = datetime.now(IST)
