"""Candle aggregation -- builds the timeframe candles the SP/CZ engines need.

Two distinct kinds of aggregation are required by the strategy:

1. SP "first" candles (Part 2): each is CUMULATIVE from market open.
     5M  = 09:15-09:20
     10M = 09:15-09:25   (NOT 09:20-09:25 -- it's open -> +10min)
     15M = 09:15-09:30
     30M = 09:15-09:45
     1H  = 09:15-10:15
   These are the "1st 5M / 1st 10M ..." candles the docs rank on.

2. Hour candles (Parts 3 & 4): six fixed 1H buckets across the day
     (09:15-10:15, 10:15-11:15, ... 14:15-15:15).
   Part 3 uses only the 1st (the breakout zone). Part 4 walks all six.

The input is a stream of 1-minute candles per symbol. We keep them in time
order and fold them into whatever interval is asked for.
"""

from __future__ import annotations

import threading
from datetime import date, datetime, time, timedelta

from app.core.timeframes import HOUR_CANDLES, IST, MARKET_OPEN, TIMEFRAME_MINUTES, Timeframe
from app.models.domain import Candle


def _ist_time(dt: datetime) -> time:
    """Return the IST wall-clock time of a (tz-aware or naive-IST) datetime."""
    if dt.tzinfo is not None:
        dt = dt.astimezone(IST)
    return dt.time()


def fold(candles: list[Candle]) -> Candle | None:
    """Fold an ordered list of 1-min candles into a single OHLC candle."""
    if not candles:
        return None
    first = candles[0]
    return Candle(
        symbol=first.symbol,
        start=first.start,
        end=candles[-1].end,
        open=first.open,
        high=max(c.high for c in candles),
        low=min(c.low for c in candles),
        close=candles[-1].close,
        volume=sum(c.volume for c in candles),
    )


def aggregate_timeframe(candles: list[Candle], minutes: int) -> list[Candle]:
    """Aggregate 1-minute candles into fixed N-minute buckets anchored at
    MARKET_OPEN (09:15 IST), matching the strategy's intraday convention.

    Each output candle's `start` is the IST wall-clock start of its bucket, so a
    chart can render the bucket on the time axis directly. Candles for a missing
    bucket simply don't appear; the next present minute starts a new bucket.
    """
    if minutes <= 1 or not candles:
        return list(candles)

    open_minute = MARKET_OPEN.hour * 60 + MARKET_OPEN.minute
    buckets: list[list[Candle]] = []
    current_key: int | None = None

    for c in candles:
        ist = c.start.astimezone(IST)
        key = ((ist.hour * 60 + ist.minute) - open_minute) // minutes
        if current_key is None or key != current_key:
            current_key = key
            buckets.append([c])
        else:
            buckets[-1].append(c)

    out: list[Candle] = []
    for bucket in buckets:
        folded = fold(bucket)
        if folded is not None:
            out.append(folded)
    return out


class SymbolCandleBook:
    """Holds the 1-minute candles for one symbol and derives the views the
    engines need. Append-only during the session; cheap to recompute on demand.
    """

    def __init__(self, symbol: str) -> None:
        self.symbol = symbol
        self._minutes: list[Candle] = []
        # Writers run on the event loop (consume + reconcile sinks); readers run
        # on APScheduler worker threads (run_sp/cz/mpi/dmpe). Guard the list so a
        # concurrent insert can't raise "list changed size during iteration" or
        # hand a reader a torn view.
        self._lock = threading.Lock()
        # Minutes written by an authoritative source (getCandleData reconcile /
        # backfill). A late live-feed piece of such a minute is ignored.
        self._exact: set = set()
        # Bumped on every real mutation of _minutes (new minute, out-of-order
        # insert, authoritative replace, live merge). Readers that rescan the
        # whole day on a timer -- the breakout filter runs several times a
        # minute across ~200 books -- use it to skip a symbol whose candles
        # have not moved since their last scan. A repair bumps it too, so a
        # corrected minute always forces a fresh scan: the counter is a cache
        # key, never a substitute for rescanning changed data.
        self._revision: int = 0

    def add_minute(self, candle: Candle, live: bool = False) -> Candle:
        """Add a 1-minute candle (kept in chronological order); returns what is
        now stored for that minute.

        Never a duplicate per minute. What happens to a minute that is already
        stored depends on where the new candle comes from:

        - authoritative (``live=False``: getCandleData reconcile / backfill):
          REPLACES it -- the broker's OHLC is the truth.
        - live feed (``live=True``: WebSocket ticks, REST-LTP fallback, DB
          rehydrate of live candles): MERGED into it with ``Candle.merge``
          (first open, highest high, lowest low, later close, summed volume).
          The live builder can close the same minute twice -- the idle flusher
          closes it while late ticks for it are still queued on a slow CPU, and
          those ticks then form a second, partial candle. Replacing used to drop
          the minute's real high/low and leave close == high, which made SP read
          100 (seen 2026-12-09: 25-40% of 5M candles after 09:20). A live piece of
          a minute already made exact by the broker is ignored.
        """
        import bisect

        with self._lock:
            m = self._minutes
            if not m or candle.start > m[-1].start:
                m.append(candle)
                self._revision += 1
                if not live:
                    self._exact.add(candle.start)
                return candle
            if candle.start == m[-1].start:
                i = len(m) - 1
            else:
                # Out-of-order arrival for an earlier minute.
                starts = [c.start for c in m]
                i = bisect.bisect_left(starts, candle.start)
                if not (i < len(m) and m[i].start == candle.start):
                    m.insert(i, candle)
                    self._revision += 1
                    if not live:
                        self._exact.add(candle.start)
                    return candle
            # Same minute already stored.
            if not live:
                m[i] = candle
                self._revision += 1
                self._exact.add(candle.start)
            elif candle.start not in self._exact:
                m[i] = m[i].merge(candle)
                self._revision += 1
            return m[i]

    @property
    def trading_date(self):
        """IST date of the newest candle in the book, or None when empty.

        This is the day the book is actually holding. After a restart it can
        still be YESTERDAY for a symbol whose today minutes have not been
        rehydrated yet, so readers that must not mix days check it rather than
        assuming the book is current.
        """
        with self._lock:
            last = self._minutes[-1] if self._minutes else None
        return last.start.astimezone(IST).date() if last else None

    @property
    def revision(self) -> int:
        """Monotonic counter of candle mutations in this book.

        Equal values between two reads mean the stored minutes are byte-for-byte
        the same, so a derived result computed from them is still valid.
        """
        with self._lock:
            return self._revision

    def _slice(self, start: time, end: time) -> list[Candle]:
        """1-min candles whose start falls in [start, end) by IST wall clock,
        restricted to the most recent trading date in the book.

        Without the date guard, a book that holds yesterday's candles (from
        startup rehydration) alongside today's live candles would fold both
        days into a single hour_candle.  The merged candle's start.date() would
        then be yesterday, causing cz_engine._break_between to anchor `today`
        to yesterday and skip all of today's 1-min candles -- returning
        yesterday's CZ instead of today's.
        """
        with self._lock:
            minutes = self._minutes
            if not minutes:
                return []
            last = minutes[-1].start
            if last.tzinfo is not None:
                return self._between(minutes, last.astimezone(IST).date(), start, end)
            minutes = list(minutes)
        trading_date = minutes[-1].start.astimezone(IST).date()
        return [
            c
            for c in minutes
            if start <= _ist_time(c.start) < end and c.start.astimezone(IST).date() == trading_date
        ]

    @staticmethod
    def _between(minutes: list[Candle], day: date, start: time, end: time) -> list[Candle]:
        """The minutes of `day` starting in [start, end), by binary search: the list is
        in time order, and converting all of it to IST held the event loop for seconds."""
        import bisect

        lo = bisect.bisect_left(minutes, IST.localize(datetime.combine(day, start)), key=lambda c: c.start)
        hi = bisect.bisect_left(minutes, IST.localize(datetime.combine(day, end)), lo=lo, key=lambda c: c.start)
        return minutes[lo:hi]

    # --- Part 2: cumulative "first" SP candles ---------------------------------

    def first_candle(self, tf: Timeframe) -> Candle | None:
        """The 1st cumulative candle for a timeframe, measured from market open."""
        minutes = TIMEFRAME_MINUTES[tf]
        end_minute = (MARKET_OPEN.hour * 60 + MARKET_OPEN.minute) + minutes
        end = time(end_minute // 60, end_minute % 60)
        return fold(self._slice(MARKET_OPEN, end))

    def all_first_candles(self) -> dict[Timeframe, Candle | None]:
        return {tf: self.first_candle(tf) for tf in Timeframe}

    def first_hour_candles(self, minutes: int = 5) -> list[Candle]:
        """The 09:15-10:15 window of the latest trading date, folded into
        N-minute candles anchored at 09:15 (12 x 5M). Used by the SP Structure
        board's per-candle view. A bucket that is still forming is included;
        callers that need only finished candles must filter by time.
        """
        end_minute = MARKET_OPEN.hour * 60 + MARKET_OPEN.minute + 60
        return aggregate_timeframe(self._slice(MARKET_OPEN, time(end_minute // 60, end_minute % 60)), minutes)

    def first_hour_minutes(self) -> tuple[list[Candle], list[bool]]:
        """09:15-10:15 one-minute candles of the latest trading date, and for
        each whether it came from the broker (getCandleData) rather than ticks.

        The list is in time order, so the window is found by binary search. The
        SP Structure board asks for every stock on every poll; converting each
        stored minute to IST made that one request the size of a small job.
        """
        import bisect

        with self._lock:
            m = self._minutes
            if not m:
                return [], []
            start = IST.localize(datetime.combine(m[-1].start.astimezone(IST).date(), MARKET_OPEN))
            lo = bisect.bisect_left(m, start, key=lambda c: c.start)
            hi = bisect.bisect_left(m, start + timedelta(hours=1), lo=lo, key=lambda c: c.start)
            minutes = m[lo:hi]
            exact = [c.start in self._exact for c in minutes]
        return minutes, exact

    # --- Parts 3 & 4: fixed hour candles ---------------------------------------

    def hour_candle(self, index: int) -> Candle | None:
        """The Nth (0-based) 1H candle of the day, or None if not yet formed."""
        if not 0 <= index < len(HOUR_CANDLES):
            return None
        start, end = HOUR_CANDLES[index]
        return fold(self._slice(start, end))

    def hour_candles_through(self, upto: time) -> list[Candle]:
        """All hour candles that have fully closed at or before `upto`."""
        out: list[Candle] = []
        for i, (_, end) in enumerate(HOUR_CANDLES):
            if end <= upto:
                c = self.hour_candle(i)
                if c is not None:
                    out.append(c)
        return out

    def day_minutes(self) -> list[Candle]:
        """The latest trading date's minutes, 09:15 onwards, in time order."""
        return self._slice(MARKET_OPEN, time.max)

    def _current_day_minutes(self) -> list[Candle]:
        """Minutes restricted to the most recent trading date in the book.

        This process survives across sessions (Render), and startup rehydration
        loads a prior session's candles, so `self._minutes` can span two days.
        Readers that scan raw minutes (breakout, day-high/low) must ignore the
        stale day or they report yesterday's break / range as today's -- the
        latter also drives spurious hl-detector repair fetches. `_slice` already
        applies this same guard for the SP/hour views.
        """
        with self._lock:
            minutes = self._minutes
            if not minutes:
                return []
            last = minutes[-1].start
            if last.tzinfo is not None:
                return self._between(minutes, last.astimezone(IST).date(), time.min, time.max)
            minutes = list(minutes)
        trading_date = minutes[-1].start.astimezone(IST).date()
        return [c for c in minutes if c.start.astimezone(IST).date() == trading_date]

    def minutes_after(self, t: time) -> list[Candle]:
        """1-min candles closing strictly after IST time `t` (for breakout scans),
        latest trading date only.

        Walks back from the newest candle and stops at `t`: the list is in time
        order, so nothing earlier can qualify. Converting every stored minute of
        every day to IST, for ~200 stocks, was most of the cost of a scan.
        """
        with self._lock:
            minutes = self._minutes
            if not minutes:
                return []
            last = minutes[-1].start
            if last.tzinfo is None:
                minutes = None      # naive replay data: compare field by field
            else:
                cutoff = IST.localize(datetime.combine(last.astimezone(IST).date(), t))
                i = len(minutes)
                while i and minutes[i - 1].end > cutoff:
                    i -= 1
                return minutes[i:]
        return [c for c in self._current_day_minutes() if _ist_time(c.end) > t]

    def is_exact(self, start: datetime) -> bool:
        """Did the broker (getCandleData) write this minute, rather than our ticks?"""
        with self._lock:
            return start in self._exact

    def minute_at(self, start: datetime) -> Candle | None:
        """The stored minute that begins at `start`."""
        import bisect

        with self._lock:
            i = bisect.bisect_left(self._minutes, start, key=lambda c: c.start)
            found = self._minutes[i] if i < len(self._minutes) else None
        return found if found is not None and found.start == start else None

    def exact_count(self) -> int:
        """How many of the latest day's minutes are the broker's own."""
        day = self.day_minutes()
        with self._lock:
            return sum(c.start in self._exact for c in day)

    def all_exact(self, candles: list[Candle]) -> bool:
        """Were all of these stored minutes written by the broker (getCandleData)?"""
        with self._lock:
            return all(c.start in self._exact for c in candles)

    def unsettled(self, upto: datetime) -> int:
        """How many of the newest minutes may still change: they end after `upto`
        (the time our tick processing has reached) and are not the broker's own."""
        n = 0
        with self._lock:
            for c in reversed(self._minutes):
                if c.end <= upto:
                    break
                if c.start not in self._exact:
                    n += 1
        return n

    def latest_minute_end(self) -> time | None:
        """IST end time of the newest 1-min candle (the book's data clock).

        Lets engines decide whether an hour bucket has actually CLOSED without
        consulting the wall clock -- deterministic in replay and tests.
        """
        with self._lock:
            last = self._minutes[-1] if self._minutes else None
        return _ist_time(last.end) if last else None

    def day_open(self, day: date) -> float | None:
        """Open of `day`'s first stored minute; None when it does not start at 09:15."""
        import bisect

        start = IST.localize(datetime.combine(day, MARKET_OPEN))
        with self._lock:
            i = bisect.bisect_left(self._minutes, start, key=lambda c: c.start)
            first = self._minutes[i] if i < len(self._minutes) else None
        return first.open if first is not None and first.start < start + timedelta(minutes=5) else None

    def day_high_low(self) -> tuple[float, float] | None:
        """(high, low) across all stored minutes -- the book's view of the day.

        Compared against the exchange's official day-high/low to detect minutes
        where the tick-sampled feed missed an extreme.
        """
        today = self._current_day_minutes()
        if not today:
            return None
        return (max(c.high for c in today), min(c.low for c in today))

    @property
    def last_price(self) -> float:
        with self._lock:
            return self._minutes[-1].close if self._minutes else 0.0
