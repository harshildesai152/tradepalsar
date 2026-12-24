"""Part 4 -- Consolidation Zone (CZ) engine (independent subsystem).

Fully separate from the Breakout Filter (Part 3). Starts at 11:15 AM.

Core "inside" condition for a consolidation:
    new.high < base.high  AND  new.low > base.low

State machine, walking the day's six 1H candles in order. The base starts as
the 1st 1H candle (09:15-10:15); checking begins with the 2nd 1H candle, whose
close is 11:15 (hence CZ never acts before 11:15).

  CASE 1/2  CZ forms when a check candle is INSIDE the base. It remains the
            same CZ (CZ1) while further candles stay inside the SAME base
            ("continues") until a price breakout occurs.

  Breakout  Once a CZ has formed, the FIRST 1-minute candle (after 11:15) whose
            CLOSE leaves the base range decides the signal, for every stock
            regardless of its sector's direction:
              close >  base HIGH  -> BREAKOUT   (Part 4)
              close <  base LOW   -> BREAKDOWN  (Part 4B)
            Strict comparisons, as the specs say "close ABOVE / BELOW"; a close
            exactly at the edge is not a break. The scan runs to the session
            end (15:30), so a break in the last 15 minutes -- or of a zone that
            formed on the 6th candle at 15:15 -- is still captured.

  CASE 3    After a breakout/breakdown, that 1H candle becomes the NEW base and
            we look for the next inside candle -> CZ2, CZ3, ... (chaining).
            The CZ counter advances ONLY on a real break.

  CASE 4    If a check candle is NOT inside the base while no CZ is active, that
            candle becomes the NEW rolling base and we keep checking. The first
            inside candle after that is still CZ1 (delayed).

Where the numbers come from. Our 1-minute candles are sampled from ticks, so an
hour folded from them can miss its true high / low and turn "outside" into
"inside" (or back). Two better sources are used when they are there:

  * minutes the broker wrote (getCandleData) are taken as they are;
  * ``day_marks``: the exchange's own day high / low at each hour close. The
    1st hour IS the day so far, so its base is exact; a later hour that moved
    the day high (low) has exactly that high (low).

A minute counts only once it is complete (``reach``, as in the Breakout Filter):
with the feed running behind, a stored candle can end in the middle of its
minute, and its "close" is then no close at all.

Deterministic and pure given the day's hour candles + minute candles, so it is
unit-tested against the documented TATACONSUMER cases.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from datetime import datetime, time
from typing import NamedTuple

from pydantic import BaseModel

from app.core.timeframes import CZ_SCAN_END, CZ_START, HOUR_CANDLES, IST
from app.engine.aggregator import SymbolCandleBook
from app.models.domain import Candle, CZSignal, CZStatus


class CZEvent(BaseModel):
    symbol: str
    sector: str
    cz_number: int                 # 1 for CZ1, 2 for CZ2, ...
    base_high: float
    base_low: float
    cz_range: float                # (high-low)/high * 100
    formation_time: datetime       # when the zone FIRST formed (immutable)
    # Latest hour the zone was still consolidating (a "continue"). Defaults to
    # formation_time; lets the UI show freshness without corrupting the true
    # formation time, which must stay pinned to the first inside candle.
    last_seen_time: datetime | None = None
    breakout_time: datetime | None = None
    status: CZStatus
    signal: CZSignal


def cz_range_pct(high: float, low: float) -> float:
    """CZ Range % = (HIGH - LOW) / HIGH * 100  (Part 4.3)."""
    if high <= 0:
        return 0.0
    return round((high - low) / high * 100.0, 2)


def is_inside(base: Candle, candle: Candle) -> bool:
    """The CZ inside condition: strictly narrower high AND higher low."""
    return candle.high < base.high and candle.low > base.low


class _Hour(NamedTuple):
    """One closed 1H candle. ``*_exact``: the value is the exchange's / broker's own."""
    end: datetime
    high: float
    low: float
    high_exact: bool
    low_exact: bool


class _CZStateMachine:
    """Per-symbol CZ evaluation. One instance per evaluate() call -> no shared
    state, safe under concurrency.
    """

    def __init__(
        self,
        symbol: str,
        sector: str,
        book: SymbolCandleBook,
        margin_pct: float | None = None,
        day_marks: Sequence[tuple[float, float] | None] | None = None,
        reach: tuple[datetime, datetime] | None = None,
    ) -> None:
        self.symbol = symbol
        self.sector = sector
        self.book = book
        self.minutes = book.day_minutes()     # today only, in time order
        self.day_marks = day_marks
        self.reach = reach
        # Close-call detection (optional): a decision is "close" when a value
        # that decided it lies within margin_pct % of the base edge it was
        # compared with, and either of the two is only tick-sampled. Such
        # decisions flip on a tiny data error (a missed tick), so the scheduler
        # re-fetches broker-exact candles for them.
        self.margin_pct = margin_pct
        self.close_call: float | None = None     # % between the closest pair, None = all clear
        # No sector direction here: every stock is watched for BOTH a breakout
        # (close above base HIGH) and a breakdown (close below base LOW); the
        # first one to print decides the signal. A live sector flip therefore
        # can never change a stock's CZ result.
        self.events: list[CZEvent] = []
        self.cz_number = 0
        self.active: CZEvent | None = None

    def _at(self, t: time) -> datetime:
        """`t` on the day of these candles, comparable with their timestamps."""
        first = self.minutes[0].start
        if first.tzinfo is None:
            return datetime.combine(first.date(), t)
        return IST.localize(datetime.combine(first.astimezone(IST).date(), t))

    def _unfinished(self, minute: Candle) -> bool:
        """Is the rest of this minute still on its way? (see detect_breakout)"""
        return (
            self.reach is not None
            and minute.end > self.reach[0]
            and minute.start <= self.reach[1]
            and not self.book.is_exact(minute.start)
        )

    def _hour(self, idx: int) -> _Hour | None:
        """The idx-th 1H candle of the day, from the best source there is."""
        start, end = self.edges[idx], self.edges[idx + 1]
        mins = self.minutes[bisect_left(self.minutes, start, key=lambda c: c.start):
                            bisect_left(self.minutes, end, key=lambda c: c.start)]
        if not mins:
            return None
        high, low = max(c.high for c in mins), min(c.low for c in mins)
        high_exact = low_exact = self.book.all_exact(mins)
        mark = self.day_marks[idx] if self.day_marks else None
        if mark is not None and not high_exact:
            before = self.day_marks[idx - 1] if idx else None
            if idx == 0:
                high, low, high_exact, low_exact = mark[0], mark[1], True, True
            else:
                # The day high moved in this hour -> that is the hour's high.
                # It did not -> the hour stayed at or below it.
                if before is not None and mark[0] > before[0]:
                    high, high_exact = mark[0], True
                else:
                    high = min(high, mark[0])
                if before is not None and mark[1] < before[1]:
                    low, low_exact = mark[1], True
                else:
                    low = max(low, mark[1])
        return _Hour(end, high, low, high_exact, low_exact)

    def _form(self, base: _Hour, candle: _Hour) -> None:
        """Form a new CZ (next number) against `base`, formed by `candle`."""
        self.cz_number += 1
        self.active = CZEvent(
            symbol=self.symbol,
            sector=self.sector,
            cz_number=self.cz_number,
            base_high=base.high,
            base_low=base.low,
            cz_range=cz_range_pct(base.high, base.low),
            formation_time=candle.end,
            last_seen_time=candle.end,
            status=CZStatus.ACTIVE,
            signal=CZSignal.FORMATION,
        )
        self.events.append(self.active.model_copy())

    def _continue(self, candle: _Hour) -> None:
        """Re-emit a formation (blue) event: CZ continues against the same base.

        The zone's `formation_time` is PINNED to when it first formed -- only
        `last_seen_time` advances. Previously this overwrote formation_time with
        the current candle, so after collapsing to the latest event per CZ the
        reported formation drifted to the last continued hour (e.g. a zone that
        formed at 11:15 and held until 15:15 was reported as forming at 15:15).
        """
        assert self.active is not None
        self.active.last_seen_time = candle.end   # advance freshness on the live object
        cont = self.active.model_copy()
        cont.signal = CZSignal.FORMATION
        cont.status = CZStatus.ACTIVE
        self.events.append(cont)

    def _breakout(self, when: datetime, down: bool) -> None:
        """Mark active CZ as broken: BREAKOUT (up) or BREAKDOWN (down)."""
        assert self.active is not None
        signal = CZSignal.BREAKDOWN if down else CZSignal.BREAKOUT
        # status mirrors the signal direction so they're never mismatched.
        status = CZStatus.BREAKDOWN if down else CZStatus.BREAKOUT
        self.active.status = status
        self.active.signal = signal
        self.active.breakout_time = when
        self.events.append(self.active.model_copy())
        self.active = None

    def _break_between(
        self, base: _Hour, after: datetime, before: datetime
    ) -> tuple[datetime, bool] | None:
        """First 1-min close that leaves `base` on EITHER side, with the candle
        closing strictly after `after` and at/before `before`.

        Returns ``(close_time, is_breakdown)`` or None. Strict comparisons:
        close > base.high is a breakout, close < base.low a breakdown; a close
        exactly at the edge is neither.

        Bounding the scan to a window is what lets a CZ CONTINUE across inside
        candles: we only declare a breakout once it actually occurs in time,
        not by greedily grabbing the day's final break.
        """
        for i in range(bisect_right(self.minutes, after, key=lambda c: c.end), len(self.minutes)):
            minute = self.minutes[i]
            if minute.end > before:
                break  # minutes are time-ordered; past the window
            up, down = minute.close > base.high, minute.close < base.low
            if not (up or down) or self._unfinished(minute):
                continue
            edge, exact = (base.high, base.high_exact) if up else (base.low, base.low_exact)
            if self.margin_pct is not None:
                self._note_close(minute.close, edge, base.high,
                                 exact and self.book.is_exact(minute.start))
            return minute.end, down
        return None

    def _note_close(self, value: float, edge: float, ref: float, exact: bool) -> None:
        if self.margin_pct is not None and ref > 0 and not exact:
            gap = abs(value - edge) / ref * 100.0
            if gap <= self.margin_pct and (self.close_call is None or gap < self.close_call):
                self.close_call = gap

    def _check_inside(self, base: _Hour, candle: _Hour) -> bool:
        """is_inside(), noting a close call on either edge."""
        self._note_close(candle.high, base.high, base.high, candle.high_exact and base.high_exact)
        self._note_close(candle.low, base.low, base.high, candle.low_exact and base.low_exact)
        return is_inside(base, candle)

    def run(self) -> list[CZEvent]:
        """Walk the day's 1H candles chronologically.

        For each completed 1H candle after 11:15:
          * no active CZ + inside base   -> FORM (CZ1, or CZ(n+1) after a break)
          * no active CZ + not inside    -> rolling base (Case 4)
          * active CZ + inside base      -> CONTINUE (same CZ)
          * active CZ + not inside       -> the candle widened past the base;
                                            the scan below finds the break (a
                                            wick past the edge with no 1M close
                                            beyond it keeps the CZ active)
        After processing each candle we look for a breakout that occurred DURING
        that candle's window (after the CZ formed). The first such break ends the
        CZ; its candle becomes the new base for the next CZ (Case 3).
        """
        if not self.minutes:
            return self.events
        self.edges = [self._at(HOUR_CANDLES[0][0])] + [self._at(end) for _, end in HOUR_CANDLES]
        base = self._hour(0)  # 1st 1H = initial base
        if base is None:
            return self.events  # first hour not complete -> nothing yet

        # The book's data clock: an hour bucket only counts as a CLOSED check
        # candle once a minute at/after its end exists, and is complete. A
        # PARTIAL in-progress hour is never evaluated as complete -- zones then
        # form/rebase mid-hour with highs/lows that drift as the hour fills in
        # (the CZ mismatch bug).
        data_clock = self.minutes[-1].end

        for idx in range(1, len(HOUR_CANDLES)):
            start, end = self.edges[idx], self.edges[idx + 1]
            if HOUR_CANDLES[idx][1] < CZ_START:
                continue  # before 11:15 -> CZ inactive
            last = bisect_left(self.minutes, end, key=lambda c: c.start) - 1
            if data_clock < end or self._unfinished(self.minutes[last]):
                # Trailing PARTIAL hour: never form/continue/rebase on an
                # incomplete candle (its high/low still drift), but an active
                # CZ can still break out intraday -- a breakout is a 1-minute
                # close event and needs no completed hour. The same breakout
                # re-derives identically once the hour closes (stateless runs).
                if self.active is not None:
                    brk = self._break_between(base, max(start, self.active.formation_time), end)
                    if brk is not None:
                        self._breakout(*brk)
                break
            candle = self._hour(idx)
            if candle is None:
                break  # no data for this hour -> stop

            if self.active is None:
                if self._check_inside(base, candle):
                    self._form(base, candle)
                else:
                    base = candle  # Case 4: rolling base
                    continue
            else:
                if self._check_inside(base, candle):
                    self._continue(candle)
                # If not inside, the breakout scan below resolves it.

            # Look for a breakout DURING this candle's window (after the CZ
            # formed). Bounding to [start, end] keeps the CZ alive across
            # later inside candles instead of jumping to the day's last break.
            if self.active is not None:
                brk = self._break_between(base, max(start, self.active.formation_time), end)
                if brk is not None:
                    self._breakout(*brk)
                    base = candle  # Case 3: breakout candle = new base
        else:
            # All six 1H candles have closed (15:15). A zone still active --
            # including one that only formed on the 6th candle -- can break in
            # the session's last minutes (15:15 -> 15:30). Without this tail
            # scan those breaks were never captured.
            if self.active is not None:
                after = max(self.edges[-1], self.active.formation_time)
                brk = self._break_between(base, after, self._at(CZ_SCAN_END))
                if brk is not None:
                    self._breakout(*brk)

        return self.events


def evaluate_symbol_cz(
    symbol: str,
    sector: str,
    book: SymbolCandleBook,
    day_marks: Sequence[tuple[float, float] | None] | None = None,
    reach: tuple[datetime, datetime] | None = None,
) -> list[CZEvent]:
    """Public entry point: evaluate the full CZ timeline for one symbol.

    Direction-neutral: a formed CZ ends in BREAKOUT (1M close above base HIGH)
    or BREAKDOWN (1M close below base LOW), whichever happens first.

    ``day_marks``: the exchange's day (high, low) at each of the six hour closes,
    None where unknown. ``reach``: how far our trades go, as (complete up to,
    newest trade); without it every stored minute counts as complete.
    """
    return _CZStateMachine(symbol, sector, book, day_marks=day_marks, reach=reach).run()


def has_cz_close_call(*args, **kwargs) -> bool:
    """True when ``cz_close_call`` finds one."""
    return cz_close_call(*args, **kwargs) is not None


def cz_close_call(
    symbol: str,
    sector: str,
    book: SymbolCandleBook,
    margin_pct: float = 0.1,
    day_marks: Sequence[tuple[float, float] | None] | None = None,
) -> float | None:
    """How close today's closest call was, in %: the smaller, the more a missed
    tick could have flipped it. None when no CZ decision hangs on a value within
    `margin_pct` % of a base edge: an hour candle's high/low next to the base high/low (inside
    or not), or a breaking 1M close next to the edge it broke. Those are the
    decisions that a missed tick in the live-built candles can flip. A decision
    between two exact values (broker or exchange) is never one of them."""
    m = _CZStateMachine(symbol, sector, book, margin_pct=margin_pct, day_marks=day_marks)
    m.run()
    return m.close_call


def latest_cz_per_number(events: list[CZEvent]) -> list[CZEvent]:
    """Collapse the event stream to the latest state of each CZ number."""
    latest: dict[int, CZEvent] = {}
    for e in events:
        latest[e.cz_number] = e
    return [latest[k] for k in sorted(latest)]


def same_cz_zone(a: CZEvent, b: CZEvent) -> bool:
    """True when two events describe the same zone (same number and base).

    Used before carrying a previously-recorded break onto a fresh engine event:
    the CZ number alone is not enough, because a different chain of candles
    (e.g. a repaired minute) can give CZ2 a different base.
    """
    return (
        a.symbol == b.symbol
        and a.cz_number == b.cz_number
        and abs(a.base_high - b.base_high) < 1e-6
        and abs(a.base_low - b.base_low) < 1e-6
    )
