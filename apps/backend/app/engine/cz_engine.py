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

  Breakout  Any 1-MINUTE candle closing above the base HIGH (at/after 11:15)
            once a CZ has formed -> CZ breakout (green signal).

  CASE 3    After a breakout, the breakout 1H candle becomes the NEW base and
            we look for the next inside candle -> CZ2, CZ3, ... (chaining).
            The CZ counter advances ONLY on a real breakout.

  CASE 4    If a check candle is NOT inside the base while no CZ is active, that
            candle becomes the NEW rolling base and we keep checking. The first
            inside candle after that is still CZ1 (delayed).

Deterministic and pure given the day's hour candles + minute candles, so it is
unit-tested against the documented TATACONSUMER cases.
"""
from __future__ import annotations

from datetime import datetime, time

from pydantic import BaseModel

from app.core.timeframes import CZ_START, HOUR_CANDLES, IST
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


def _ist_time(dt: datetime) -> time:
    if dt.tzinfo is not None:
        dt = dt.astimezone(IST)
    return dt.time()


class _CZStateMachine:
    """Per-symbol CZ evaluation. One instance per evaluate() call -> no shared
    state, safe under concurrency.
    """

    def __init__(
        self, symbol: str, sector: str, book: SymbolCandleBook, sector_is_bearish: bool = False
    ) -> None:
        self.symbol = symbol
        self.sector = sector
        self.book = book
        # Direction governs the breakout trigger (Part 4 vs Part 4B):
        #   bullish -> 1M close ABOVE base HIGH  (BREAKOUT)
        #   bearish -> 1M close BELOW base LOW   (BREAKDOWN)
        self.sector_is_bearish = sector_is_bearish
        self.events: list[CZEvent] = []
        self.cz_number = 0
        self.active: CZEvent | None = None

    def _form(self, base: Candle, candle: Candle) -> None:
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

    def _continue(self, candle: Candle) -> None:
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

    def _breakout(self, when: datetime) -> None:
        """Mark active CZ as broken: BREAKOUT (bullish) or BREAKDOWN (bearish)."""
        assert self.active is not None
        signal = CZSignal.BREAKDOWN if self.sector_is_bearish else CZSignal.BREAKOUT
        # status mirrors the signal direction so they're never mismatched.
        status = CZStatus.BREAKDOWN if self.sector_is_bearish else CZStatus.BREAKOUT
        self.active.status = status
        self.active.signal = signal
        self.active.breakout_time = when
        self.events.append(self.active.model_copy())
        self.active = None

    def _break_between(self, base: Candle, after: time, before: time) -> datetime | None:
        """First 1-min close that breaks `base` in the active direction, with
        the candle closing strictly after `after` and at/before `before`.

        Bounding the scan to a window is what lets a CZ CONTINUE across inside
        candles: we only declare a breakout once it actually occurs in time,
        not by greedily grabbing the day's final break.
        """
        # Use the date of the base candle as the day boundary so backfilled
        # candles from a prior trading day (same time-of-day) are not matched.
        today = base.start.date()
        for minute in self.book.minutes_after(after):
            if minute.end.date() != today:
                continue  # prior-day backfill — skip
            t = _ist_time(minute.end)
            if t > before:
                break  # minutes are time-ordered; past the window
            broke = (
                minute.close <= base.low if self.sector_is_bearish else minute.close >= base.high
            )
            if broke:
                return minute.end
        return None

    def run(self) -> list[CZEvent]:
        """Walk the day's 1H candles chronologically.

        For each completed 1H candle after 11:15:
          * no active CZ + inside base   -> FORM (CZ1, or CZ(n+1) after a break)
          * no active CZ + not inside    -> rolling base (Case 4)
          * active CZ + inside base      -> CONTINUE (same CZ)
          * active CZ + not inside       -> the candle widened past the base;
                                            a breakout must have occurred
        After processing each candle we look for a breakout that occurred DURING
        that candle's window (after the CZ formed). The first such break ends the
        CZ; its candle becomes the new base for the next CZ (Case 3).
        """
        base = self.book.hour_candle(0)  # 1st 1H = initial base
        if base is None:
            return self.events  # first hour not complete -> nothing yet

        # The book's data clock: an hour bucket only counts as a CLOSED check
        # candle once a minute at/after its end exists. hour_candle() folds
        # whatever minutes exist, so without this guard a PARTIAL in-progress
        # hour is evaluated as complete -- zones then form/rebase mid-hour with
        # highs/lows that drift as the hour fills in (the CZ mismatch bug).
        data_clock = self.book.latest_minute_end()

        for idx in range(1, len(HOUR_CANDLES)):
            start_t, end_t = HOUR_CANDLES[idx]
            if end_t < CZ_START:
                continue  # before 11:15 -> CZ inactive
            if data_clock is None or data_clock < end_t:
                # Trailing PARTIAL hour: never form/continue/rebase on an
                # incomplete candle (its high/low still drift), but an active
                # CZ can still break out intraday -- a breakout is a 1-minute
                # close event and needs no completed hour. The same breakout
                # re-derives identically once the hour closes (stateless runs).
                if self.active is not None:
                    after = max(start_t, _ist_time(self.active.formation_time))
                    brk = self._break_between(base, after, end_t)
                    if brk is not None:
                        self._breakout(brk)
                break
            candle = self.book.hour_candle(idx)
            if candle is None:
                break  # no data for this hour -> stop

            if self.active is None:
                if is_inside(base, candle):
                    self._form(base, candle)
                else:
                    base = candle  # Case 4: rolling base
                    continue
            else:
                if is_inside(base, candle):
                    self._continue(candle)
                # If not inside, the breakout scan below resolves it.

            # Look for a breakout DURING this candle's window (after the CZ
            # formed). Bounding to [start_t, end_t] keeps the CZ alive across
            # later inside candles instead of jumping to the day's last break.
            if self.active is not None:
                after = max(start_t, _ist_time(self.active.formation_time))
                brk = self._break_between(base, after, end_t)
                if brk is not None:
                    self._breakout(brk)
                    base = candle  # Case 3: breakout candle = new base

        return self.events


def evaluate_symbol_cz(
    symbol: str, sector: str, book: SymbolCandleBook, sector_is_bearish: bool = False
) -> list[CZEvent]:
    """Public entry point: evaluate the full CZ timeline for one symbol.

    `sector_is_bearish` selects the breakout direction (Part 4 vs Part 4B):
    bearish stocks break DOWN through the base LOW and emit BREAKDOWN signals.
    """
    return _CZStateMachine(symbol, sector, book, sector_is_bearish).run()


def latest_cz_per_number(events: list[CZEvent]) -> list[CZEvent]:
    """Collapse the event stream to the latest state of each CZ number."""
    latest: dict[int, CZEvent] = {}
    for e in events:
        latest[e.cz_number] = e
    return [latest[k] for k in sorted(latest)]
