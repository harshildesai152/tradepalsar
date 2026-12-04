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
from datetime import datetime, time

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
    result = candles[0]
    for c in candles[1:]:
        result = result.merge(c)
    return result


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

    def add_minute(self, candle: Candle) -> None:
        """Add a completed 1-minute candle (kept in chronological order).

        Same-minute re-ingest REPLACES the stored candle instead of appending a
        duplicate. Rehydrate + auto-backfill + live WS can all deliver the same
        minute after a restart; without dedup the book accumulates duplicates,
        double-counts volume in fold(), and makes every CZ/SP re-run
        non-reproducible. Last write wins (backfill is authoritative).
        """
        import bisect

        with self._lock:
            m = self._minutes
            if not m or candle.start > m[-1].start:
                m.append(candle)
                return
            if candle.start == m[-1].start:
                m[-1] = candle
                return
            # Rare: out-of-order arrival for an earlier minute -- replace/insert.
            starts = [c.start for c in m]
            i = bisect.bisect_left(starts, candle.start)
            if i < len(m) and m[i].start == candle.start:
                m[i] = candle
            else:
                m.insert(i, candle)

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
            minutes = list(self._minutes)
        if not minutes:
            return []
        trading_date = minutes[-1].start.astimezone(IST).date()
        return [
            c
            for c in minutes
            if start <= _ist_time(c.start) < end and c.start.astimezone(IST).date() == trading_date
        ]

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
            minutes = list(self._minutes)
        if not minutes:
            return []
        trading_date = minutes[-1].start.astimezone(IST).date()
        return [c for c in minutes if c.start.astimezone(IST).date() == trading_date]

    def minutes_after(self, t: time) -> list[Candle]:
        """1-min candles closing strictly after IST time `t` (for breakout scans)."""
        return [c for c in self._current_day_minutes() if _ist_time(c.end) > t]

    def latest_minute_end(self) -> time | None:
        """IST end time of the newest 1-min candle (the book's data clock).

        Lets engines decide whether an hour bucket has actually CLOSED without
        consulting the wall clock -- deterministic in replay and tests.
        """
        with self._lock:
            last = self._minutes[-1] if self._minutes else None
        return _ist_time(last.end) if last else None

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
