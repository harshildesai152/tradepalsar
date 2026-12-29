"""Reads the official 09:15-10:15 candles of every stock for the SP Structure board.

Source: Upstox's candle API, which is open to everyone (no login, no key). The same
candles as Angel's getCandleData, but Angel answers 3-6 stocks a minute from our server
and this one all of them within a minute. While it does not answer, the candles Angel
has given us so far are used, and the live feed's value stays for the rest.

``OfficialCandles.step`` runs every minute (scheduler). It does nothing once every closed
slot of the session is locked. See ``engine/sp_official.py`` for what is kept and why.
"""
from __future__ import annotations

import asyncio
import codecs
import json
import logging
import re
import time as _time
import zlib
from collections import deque
from collections.abc import Callable, Iterable
from datetime import date, datetime, time, timedelta
from urllib.parse import quote

import httpx

from app.core.timeframes import IST, is_market_open, session_day
from app.engine.sp_live import SLOT_COUNT, TF_SLOT
from app.engine.sp_math import BEARISH, long_short_sp, resolve_bias
from app.engine.sp_official import AnotherShare, exact_rows, fold_rows, late_slots, with_opening_price

logger = logging.getLogger(__name__)
# httpx logs every request: 218 lines a look would bury the rest of the log.
logging.getLogger("httpx").addFilter(lambda record: "api.upstox.com" not in record.getMessage())

CANDLES = "https://api.upstox.com/v3/historical-candle"
# Stock lists with their instrument keys, smallest first (the last one has every share).
LISTS = [f"https://assets.upstox.com/market-quote/instruments/exchange/{name}.json.gz"
         for name in ("NSE_MIS", "MTF", "NSE")]
SLOTS_SETTING = "sp_first_hour"     # the locked candles of the newest session
KEYS_SETTING = "sp_official_keys"   # stock -> instrument key, read once a day

WORKERS = 4
PAUSE_AFTER_EACH = 0.2      # 218 stocks take 15-20 s: the live prices share this small CPU
MAX_PER_30_MIN = 1900       # published limit: 2,000
GIVE_UP_AFTER = 12          # this many failures in a row: the source is down
PAUSE_SECONDS = 300
# In the first hour the five timeframe closes are asked for three minutes running (the
# last minute is published 20-45 s late), the closes in between once. What one look
# misses, the next one brings: every answer holds the whole hour so far.
FIRST_HOUR_MINUTES = {20, 21, 22, 25, 26, 27, 30, 31, 32, 35, 40, 45, 46, 47, 50, 55, 0, 5, 10}

_KEY = re.compile(r'"(trading_symbol|instrument_key|instrument_type)"\s*:\s*"((?:[^"\\]|\\.)*)"')


def read_keys(chunks: Iterable[bytes], wanted: set[str]) -> dict[str, str]:
    """{stock: instrument key} for the ``wanted`` NSE shares of a gzipped JSON list.

    Read piece by piece: the full list is tens of MB unpacked, the server has 512."""
    unzip, text = zlib.decompressobj(zlib.MAX_WBITS | 16), codecs.getincrementaldecoder("utf-8")("replace")
    found: dict[str, str] = {}
    rest = ""

    def take(entry: str) -> None:
        if '"NSE_EQ|' not in entry:
            return
        f = {k: json.loads(f'"{v}"') for k, v in _KEY.findall(entry)}
        symbol = f.get("trading_symbol")
        if symbol in wanted and f.get("instrument_type") == "EQ":   # not the company's bonds
            found[symbol] = f["instrument_key"]

    for chunk in chunks:
        *entries, rest = (rest + text.decode(unzip.decompress(chunk))).split("}")
        for entry in entries:
            take(entry)
        if len(found) == len(wanted):
            break
    take(rest)
    return found


def read_candles(body: dict, day: date) -> tuple[list, int]:
    """(rows, newest) for ``fold_rows`` from one answer of the candle API."""
    rows, newest, wanted = [], -1, day.isoformat()
    for ts, o, h, lo, c, *_ in (body.get("data") or {}).get("candles") or []:
        m = int(ts[11:13]) * 60 + int(ts[14:16]) - 555      # minutes after 09:15
        if ts[:10] != wanted or m < 0:
            continue
        newest = max(newest, m)
        if m < 60:
            rows.append((m, float(o), float(h), float(lo), float(c)))
    rows.sort()
    return rows, newest


class SourceDown(RuntimeError):
    """The candle API does not answer us now. ``locked``: candles got before that."""

    def __init__(self, why: str, locked: int = 0) -> None:
        super().__init__(why)
        self.locked = locked


class OfficialCandles:
    def __init__(self, orch, persistence: bool, on_update: Callable[[str], None] | None = None,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.orch, self.persistence, self.on_update = orch, persistence, on_update
        self._transport = transport             # tests
        self._keys: dict[str, str] = {}
        self._keys_day: date | None = None      # the day they were read on
        self._lists_again = 0.0                 # not before this are the stock lists read again
        self._day: date | None = None
        self._asked: deque = deque()            # when each request of the last 30 min went out
        self._quiet_until = 0.0
        self._fails: dict[str, int] = {}        # stock -> empty or failed answers in a row
        self._again_at: dict[str, float] = {}
        self._reported: date | None = None
        self._openings: dict[str, tuple] = {}   # stock -> (official, exchange) opening price where they differ
        self._ranks_moved = False               # a 5M/10M/15M/30M/1H candle came in or was corrected

    # --- the minute's look ----------------------------------------------------

    async def step(self, now: datetime | None = None) -> None:
        now = now or datetime.now(IST)
        orch, mono = self.orch, _time.monotonic()
        if orch.restoring or not orch.instruments:      # still starting
            return
        day, symbols = session_day(now), [i.symbol for i in orch.instruments]
        if day != self._day:
            self._day = day
            self._fails.clear()
            self._again_at.clear()
        missing = orch.sp_official.missing(symbols, day, now)
        if not missing:
            if now.minute in (20, 50) and is_market_open(now) and now.time() >= time(10, 45):
                await asyncio.to_thread(self._check_angel, symbols, day, now)
            return
        if day == now.date() and time(9, 15) <= now.time() < time(10, 15) and now.minute not in FIRST_HOUR_MINUTES:
            return
        due = [s for s in missing if self._again_at.get(s, 0.0) <= mono]
        started, asked, locked, why = mono, 0, 0, ""
        if due and mono >= self._quiet_until:
            try:
                asked, locked = await self._ask(due, day, now)
            except SourceDown as e:
                self._quiet_until = _time.monotonic() + PAUSE_SECONDS
                locked, why = e.locked, f"; {e}, next try in {PAUSE_SECONDS // 60} min"
        locked += await asyncio.to_thread(self._from_angel, day, now)
        if asked or locked or why:
            left = len(orch.sp_official.missing(symbols, day, now))
            logger.log(logging.WARNING if why else logging.INFO,
                       "sp official: %d new candles, %d/%d stocks complete, %d locked for the day (%d asked, %.0f s)%s",
                       locked, len(symbols) - left, len(symbols), orch.sp_official.locked_for_the_day(symbols, day),
                       asked, _time.monotonic() - started, why)
        await self._save()
        if not self._ranks_moved:
            return
        self._ranks_moved = False
        # Ranks and the other pages' SP follow the board; they use the five timeframes only.
        await asyncio.to_thread(orch.run_sp, day < now.date() or now.time() >= time(10, 15))
        if self.persistence:
            from app.db.persistence import repersist_sp

            await repersist_sp(orch)
        if self.on_update:
            self.on_update("sp_official")
        await asyncio.to_thread(self._report, symbols, day, now)

    # --- the candle API -------------------------------------------------------

    async def _ask(self, symbols: list[str], day: date, now: datetime) -> tuple[int, int]:
        """Ask for ``symbols``; returns (asked, new candles)."""
        await self._load_keys(day, now)
        todo = deque(s for s in symbols if s in self._keys)
        for s in symbols:
            if s not in self._keys:
                self._put_off(s)
        if not todo:
            raise SourceDown("no instrument keys")
        done = {"asked": 0, "locked": 0, "row": 0, "error": ""}
        live, started = day == now.date(), _time.monotonic()

        async def worker(client: httpx.AsyncClient) -> None:
            while todo and done["row"] < GIVE_UP_AFTER and self._may_ask():
                symbol = todo.popleft()
                key = quote(self._keys[symbol], safe="")
                done["asked"] += 1
                try:
                    r = await client.get(f"intraday/{key}/minutes/1" if live else f"{key}/minutes/1/{day}/{day}")
                    r.raise_for_status()
                    rows, newest = read_candles(r.json(), day)
                except httpx.HTTPStatusError as e:
                    status = e.response.status_code
                    done["error"] = f"HTTP {status}"
                    if status in (401, 403, 429) or status >= 500:
                        done["row"] = GIVE_UP_AFTER if status == 429 else done["row"] + 1
                    else:                       # this key only: the share may have a new one
                        self._keys_day = None   # so the lists are read again (at most once an hour)
                    self._put_off(symbol)
                    continue
                except (httpx.HTTPError, ValueError) as e:
                    done["row"], done["error"] = done["row"] + 1, type(e).__name__
                    self._put_off(symbol)
                    continue
                done["row"] = 0
                if not rows:
                    self._put_off(symbol)
                    continue
                self._fails.pop(symbol, None)
                self._again_at.pop(symbol, None)
                clock = now + timedelta(seconds=_time.monotonic() - started)
                done["locked"] += self._lock(symbol, day, rows, newest, clock)
                await asyncio.sleep(PAUSE_AFTER_EACH)

        async with httpx.AsyncClient(base_url=CANDLES + "/", timeout=15, transport=self._transport,
                                     headers={"Accept": "application/json"},
                                     limits=httpx.Limits(max_connections=WORKERS)) as client:
            await asyncio.gather(*(worker(client) for _ in range(WORKERS)))
        if done["row"] >= GIVE_UP_AFTER:
            raise SourceDown(f"the candle source does not answer ({done['error']})", done["locked"])
        return done["asked"], done["locked"]

    def _may_ask(self) -> bool:
        mono = _time.monotonic()
        while self._asked and self._asked[0] < mono - 1800:
            self._asked.popleft()
        if len(self._asked) >= MAX_PER_30_MIN:
            return False
        self._asked.append(mono)
        return True

    def _put_off(self, symbol: str) -> None:
        """No candles for the stock this time: 1, 2, 4 ... 32 minutes until the next try."""
        n = self._fails[symbol] = self._fails.get(symbol, 0) + 1
        self._again_at[symbol] = _time.monotonic() + 55 * 2 ** min(n - 1, 5)

    async def _load_keys(self, day: date, now: datetime) -> None:
        """Instrument keys, fresh once a day (a split gives a share a new one)."""
        today, wanted = now.date(), {i.symbol for i in self.orch.instruments}
        if (self._keys_day == today and wanted <= self._keys.keys()) or _time.monotonic() < self._lists_again:
            return
        if self.persistence and not self._keys:
            from app.db.repository import get_system_setting

            try:
                saved = json.loads(await get_system_setting(KEYS_SETTING) or "{}")
                self._keys = dict(saved.get("keys") or {})
                self._keys_day = date.fromisoformat(saved["day"]) if saved.get("day") else None
            except Exception:
                logger.exception("sp official: saved instrument keys not readable")
            if self._keys_day == today and wanted <= self._keys.keys():
                return
        found: dict[str, str] = {}
        for url in LISTS:
            try:
                found |= await asyncio.to_thread(self._download_keys, url, wanted - found.keys())
            except Exception as e:  # noqa: BLE001 - the next list, or the keys we have
                logger.warning("sp official: %s not readable: %r", url.rsplit("/", 1)[-1], e)
            if wanted <= found.keys():
                break
        self._keys |= found
        self._keys_day = today if found else self._keys_day
        self._lists_again = _time.monotonic() + (3600 if found else PAUSE_SECONDS)
        logger.info("sp official: instrument keys for %d/%d stocks%s", len(wanted & self._keys.keys()), len(wanted),
                    "" if wanted <= self._keys.keys() else f", none for {sorted(wanted - self._keys.keys())[:10]}")
        if found and self.persistence:
            from app.db.repository import set_system_setting

            try:
                await set_system_setting(KEYS_SETTING, json.dumps({"day": today.isoformat(), "keys": self._keys}))
            except Exception:
                logger.exception("sp official: saving the instrument keys failed")

    def _download_keys(self, url: str, wanted: set[str]) -> dict[str, str]:
        with httpx.stream("GET", url, timeout=30, follow_redirects=True,
                          headers={"Accept-Encoding": "identity"}) as r:    # the file is gzip as it is
            r.raise_for_status()
            return read_keys(r.iter_raw(65536), wanted)

    # --- locking --------------------------------------------------------------

    def _lock(self, symbol: str, day: date, rows: list, newest: int, now: datetime, final: bool = True) -> int:
        """Hand over what ``rows`` make complete; returns how many candles are new or corrected."""
        tracker = self.orch.sp_tracker
        same_day = tracker.trade_date == day
        candles = fold_rows(rows, newest, day, now, tracker.times(symbol)[0] if same_day else None)
        try:
            if same_day:
                own_open = next((c[0] for c in candles if c), None)
                candles = with_opening_price(candles, tracker.slots(symbol))
                opening = next((c[0] for c in candles if c), None)
                if opening != own_open:
                    self._openings[symbol] = (own_open, opening)
        except AnotherShare as e:
            logger.warning("sp official: %s left out: %s", symbol, e)
            self._put_off(symbol)
            return 0
        store = self.orch.sp_official
        before = store.slots(symbol, day)
        late = late_slots(newest, day, now) if final else [False] * SLOT_COUNT
        new, corrected, refused = store.offer(symbol, day, candles, late)
        if new or corrected:
            after = store.slots(symbol, day)
            self._ranks_moved |= any(before[i] != after[i] for i in TF_SLOT.values())
        if corrected or refused:
            logger.warning("sp official: %s: %d candles corrected by the second read, %d differ from locked ones (kept)",
                           symbol, corrected, refused)
        return new + corrected

    def _from_angel(self, day: date, now: datetime) -> int:
        """The candles Angel has already given us, for the stocks the source has nothing for
        (all that are missing while it is down). They can miss a trade -- 29 Dec, ACUTAAS: high
        4,516.6 for the exchange's 4,522.4 -- so they are shown but not locked: the source
        still corrects them when it answers again."""
        down, new = _time.monotonic() < self._quiet_until, 0
        for symbol in self.orch.sp_official.missing([i.symbol for i in self.orch.instruments], day, now):
            if not down and symbol in self._keys and self._fails.get(symbol, 0) < 3:
                continue
            book = self.orch.books.get(symbol)
            rows, newest = exact_rows(book, day) if book is not None else ([], -1)
            if rows:
                new += self._lock(symbol, day, rows, newest, now, final=False)
        return new

    # --- saving, reporting ----------------------------------------------------

    async def _save(self) -> None:
        raw = self.orch.sp_official.dump()
        if raw is None or not self.persistence:
            return
        from app.db.repository import set_system_setting

        try:
            await set_system_setting(SLOTS_SETTING, raw)
        except Exception:
            logger.exception("sp official: saving failed, again with the next candles")
            self.orch.sp_official.keep_dirty()

    def _report(self, symbols: list[str], day: date, now: datetime) -> None:
        """Once the hour is final: how far the live feed's values were off."""
        store, tracker = self.orch.sp_official, self.orch.sp_tracker
        if self._reported == day or tracker.trade_date != day or None in store.slots(symbols[0], day) \
                or store.missing(symbols, day, now):
            return
        self._reported = day
        cells, ranges, worst = 0, 0, []
        for s in symbols:
            mine, feed = store.slots(s, day), tracker.slots(s)
            bias = resolve_bias({tf: (mine[i][0], mine[i][3]) for tf, i in TF_SLOT.items() if mine[i]})
            side = 1 if bias == BEARISH else 0
            for tf, i in TF_SLOT.items():
                if mine[i] is None or feed[i] is None:
                    continue
                cells += 1
                ranges += feed[i][1:3] != mine[i][1:3]
                gap = abs(long_short_sp(*mine[i][1:])[side] - long_short_sp(*feed[i][1:])[side])
                if gap:
                    worst.append((gap, s, tf))
        worst.sort(reverse=True)
        logger.info("sp official: first hour of %s final for all %d stocks; the live feed had %d of %d SP values off%s "
                    "and %d highs / lows; opening price not in the official candles: %s", day, len(symbols), len(worst),
                    cells, " (" + ", ".join(f"{s} {tf} by {g:.0f}" for g, s, tf in worst[:5]) + ")" if worst else "",
                    ranges, dict(list(self._openings.items())[:8]) or "none")

    def _check_angel(self, symbols: list[str], day: date, now: datetime) -> None:
        """Twice an hour: do the candles Angel gave us since then say the same?"""
        same, differ, other = 0, 0, {}
        for s in symbols:
            book = self.orch.books.get(s)
            rows, newest = exact_rows(book, day) if book is not None else ([], -1)
            theirs, mine = fold_rows(rows, newest, day, now), self.orch.sp_official.slots(s, day)
            for i in range(SLOT_COUNT):
                if theirs[i] and mine[i]:
                    if theirs[i][1:] == mine[i][1:]:
                        same += 1
                    else:
                        other.setdefault(s, f"{s} {i + 1}: {theirs[i][1:]} / {mine[i][1:]}")
                        differ += 1
        logger.info("sp official: Angel's own candles agree with %d of %d locked ones%s", same, same + differ,
                    f"; not, first of each stock: {'; '.join(list(other.values())[:12])}" if other else "")
