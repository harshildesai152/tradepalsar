"""The final 09:15-to-close candles of the SP Structure board: official, written once.

Why ``sp_live`` alone is not enough: the live feed sends a snapshot about once a
second, not every trade, so the last trade before a 5M close is sometimes never
delivered. On 29 Dec 2026 GLENMARK closed 09:25 at 3,280.3; the feed's last price was
3,281.8, so its SP read 67 instead of 62. The official 1-minute candles have every
trade, but Angel gives them out at 10-20 s a stock. So some stocks showed official
values and the others feed values, and a stock's SP moved, hours after 10:15, each time
a repair job or a restart swapped its source.

``services/sp_official.py`` reads every stock's official 1-minute candles shortly after
each 5M close. ``OfficialSlots`` keeps the twelve 09:15-to-close candles made of them.
Each one is read twice: as soon as its last minute is published, and again minutes later
(the next close's look, or 10:19 for the last one), in case that minute was not complete
yet. After the second read it is locked, and nothing changes it any more: no repair, no
restart, no other source.

Plain Python, no network and no DB.
"""
from __future__ import annotations

import json
import threading
from datetime import date, datetime, timedelta

from app.core.timeframes import IST
from app.engine.sp_live import SLOT_COUNT, SRC_BROKER, slot_close

SLOT_MINUTES = 5
SETTLE = timedelta(seconds=30)   # a minute is published some 20-45 s after it ends
QUIET = timedelta(minutes=4)     # a slot whose last minute had no trade is final this long after
LATE_MINUTES = 3                 # a read with this many later minutes is the second, locking one
LATE = timedelta(minutes=10)     # ... or one this long after the close (a stock that stopped trading)


def fold_rows(rows: list, newest: int, day: date, now: datetime, feed_times: list | None = None) -> list:
    """The cumulative candle per 5M slot, None where it is not final yet.

    ``rows``: official 1-minute candles of 09:15-10:15 as (minute after 09:15, o, h, l, c)
    in time order. ``newest``: the newest minute the source has published for the stock
    (can be past 10:15). ``feed_times``: when the live feed saw the stock's last trade
    inside each slot, which tells a slot that ended without trades from a source that is
    running behind.
    """
    out: list = [None] * SLOT_COUNT
    run, j = None, 0
    opened = slot_close(day, 0) - timedelta(minutes=SLOT_MINUTES)
    for i in range(SLOT_COUNT):
        close, last = slot_close(day, i), SLOT_MINUTES * (i + 1) - 1
        if now < close + SETTLE:
            break
        while j < len(rows) and rows[j][0] <= last:
            _, o, h, lo, c = rows[j]
            run = (o, h, lo, c) if run is None else (run[0], max(run[1], h), min(run[2], lo), c)
            j += 1
        if newest < last:
            seen = feed_times[i] if feed_times else None
            if now < close + QUIET or (seen is not None and seen >= opened + timedelta(minutes=newest + 1)):
                break
        out[i] = run
    return out


def late_slots(newest: int, day: date, now: datetime) -> list[bool]:
    """Which slots a read is late enough for to lock them (see the module doc)."""
    return [newest >= SLOT_MINUTES * (i + 1) - 1 + LATE_MINUTES or now >= slot_close(day, i) + LATE
            for i in range(SLOT_COUNT)]


class AnotherShare(ValueError):
    """The official candles are not those of this stock (or it was split overnight)."""


def with_opening_price(official: list, feed: list) -> list:
    """The official candles, opening at the exchange's opening price (every feed packet has it).

    Charts count the 09:07 opening auction into the 09:15 candle, and the source normally
    does too; this makes sure of it. Nothing else is taken from the feed: its day high and
    low can already hold a trade from after the close (29 Dec, 360ONE at 09:25: low 1,264.5,
    officially 1,264.8). It only tells whether these are the candles of the same share.
    """
    opening = next((f[0] for f in feed if f is not None), None)
    out = []
    for c, f in zip(official, feed):
        if c is not None:
            if f is not None and abs(c[3] - f[3]) > 0.02 * f[3]:
                raise AnotherShare(f"official close {c[3]} against {f[3]} in the feed")
            if opening is not None:
                c = (opening, max(c[1], opening), min(c[2], opening), c[3])
        out.append(c)
    return out


class OfficialSlots:
    """Thread-safe store of the locked candles of one session (see module doc)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.trade_date: date | None = None
        self._slots: dict[str, list] = {}   # symbol -> [ (o, h, l, c) | None ] * SLOT_COUNT
        self._locked: dict[str, list] = {}  # symbol -> [ read late, so locked ] * SLOT_COUNT
        self._dirty = False

    # --- writes ---------------------------------------------------------------

    def offer(self, symbol: str, day: date, candles: list, late: list[bool]) -> tuple[int, int, int]:
        """Take the candles of one read; ``late`` as from ``late_slots``. A late read locks.

        Returns (new, corrected by the second read, refused because locked)."""
        new = corrected = refused = 0
        with self._lock:
            if self.trade_date != day:
                if self.trade_date is not None and day < self.trade_date:
                    return 0, 0, 0
                self.trade_date, self._slots, self._locked = day, {}, {}
            mine = self._slots.setdefault(symbol, [None] * SLOT_COUNT)
            locked = self._locked.setdefault(symbol, [False] * SLOT_COUNT)
            for i, c in enumerate(candles):
                if c is None:
                    continue
                c = tuple(c)
                if locked[i]:
                    refused += c != mine[i]
                    continue
                if mine[i] is None:
                    new += 1
                elif c != mine[i]:
                    if not late[i]:
                        continue
                    corrected += 1
                elif not late[i]:
                    continue
                mine[i], locked[i], self._dirty = c, late[i], True
        return new, corrected, refused

    # --- reads ----------------------------------------------------------------

    def slots(self, symbol: str, day: date | None = None) -> list:
        with self._lock:
            mine = self._slots.get(symbol) if day in (None, self.trade_date) else None
            return list(mine) if mine else [None] * SLOT_COUNT

    def missing(self, symbols: list[str], day: date, now: datetime) -> list[str]:
        """The stocks to read: a closed slot has no candle yet, or the hour is over and one
        still waits for its second read."""
        closed = sum(now >= slot_close(day, i) + SETTLE for i in range(SLOT_COUNT))
        if not closed:
            return []
        with self._lock:
            have = self._slots if self.trade_date == day else {}
            out = [s for s in symbols if None in (have.get(s) or [None])[:closed]]
            if now >= slot_close(day, SLOT_COUNT - 1) + QUIET:
                rest = set(out)
                out += [s for s in symbols if s not in rest and not all(self._locked[s])]
        return out

    def locked_for_the_day(self, symbols: list[str], day: date) -> int:
        """How many stocks have all twelve candles locked."""
        with self._lock:
            return sum(all(self._locked.get(s) or [False]) for s in symbols) if self.trade_date == day else 0

    def apply(self, symbol: str, day_seen: date | None, now: datetime, resolve) -> dict:
        """``resolve()`` (see ``sp_live.resolve_slots``) with the locked candles in place.

        ``day_seen``: the newest session our own candles and feed know for the stock. The
        result has one more list, ``official``: which slots are locked. ``resolve`` is not
        called when all twelve are.
        """
        with self._lock:
            day = self.trade_date
            mine = list(self._slots.get(symbol) or ())
        if not mine or day is None or (day_seen is not None and day_seen > day):
            return {**resolve(), "official": [False] * SLOT_COUNT}
        done = sum(now >= slot_close(day, i) for i in range(SLOT_COUNT))
        r = None if done == SLOT_COUNT and None not in mine else resolve()
        if r is None or r["date"] != day:       # our own candles are still on an older session
            r = {"date": day, "slots": [None] * SLOT_COUNT, "src": [None] * SLOT_COUNT, "done": done,
                 "live": None, "live_slot": None, "stale": [False] * SLOT_COUNT, "gap": [False] * SLOT_COUNT}
        official = [i < done and c is not None for i, c in enumerate(mine)]
        for i, locked in enumerate(official):
            if locked:
                r["slots"][i], r["src"][i] = mine[i], SRC_BROKER
                r["stale"][i] = r["gap"][i] = False
        return {**r, "official": official}

    # --- persistence ----------------------------------------------------------

    def dump(self) -> str | None:
        """JSON of the locked candles when there are new ones to save."""
        with self._lock:
            if not self._dirty or self.trade_date is None:
                return None
            self._dirty = False
            return json.dumps({"day": self.trade_date.isoformat(), "slots": self._slots,
                               "locked": {s: [int(x) for x in v] for s, v in self._locked.items()}},
                              separators=(",", ":"))

    def keep_dirty(self) -> None:
        """The last dump was not saved: hand it out again."""
        with self._lock:
            self._dirty = True

    def load(self, raw: str) -> int:
        """Restore saved candles, before anything is read. Returns how many stocks."""
        body = json.loads(raw or "{}")
        if not body.get("slots"):
            return 0
        day = date.fromisoformat(body["day"])
        locked = body.get("locked") or {}
        for symbol, saved in body["slots"].items():
            if len(saved) == SLOT_COUNT:
                self.offer(symbol, day, [tuple(float(x) for x in c) if c else None for c in saved],
                           [bool(x) for x in locked.get(symbol) or [0] * SLOT_COUNT])
        with self._lock:
            self._dirty = False
            return len(self._slots) if self.trade_date == day else 0


def exact_rows(book, day: date) -> tuple[list, int]:
    """(rows, newest) for ``fold_rows`` from the candles Angel already gave us.

    Only the unbroken run of Angel's own minutes from 09:15 counts, and its newest minute
    is left out of ``newest``: Angel also returns the minute that is still running.
    """
    minutes, exact = book.first_hour_minutes()
    opened = slot_close(day, 0) - timedelta(minutes=SLOT_MINUTES)
    if not minutes or minutes[0].start.astimezone(IST).date() != day:
        return [], -1
    rows: list = []
    for c, ok in zip(minutes, exact):
        if not ok:
            return rows, (rows[-1][0] - 1 if rows else -1)
        rows.append((int((c.start - opened).total_seconds() // 60), c.open, c.high, c.low, c.close))
    after = next((m for m in range(70, 59, -1) if book.is_exact(opened + timedelta(minutes=m))), None)
    return rows, (after if after is not None else rows[-1][0]) - 1
