"""Part 3 -- 1H Breakout Filter (independent subsystem).

This engine is completely separate from the CZ engine (Part 4). It watches the
first-hour zone (09:15-10:15) and records when a stock's 1-minute candle closes
above that zone's HIGH (breakout) or below its LOW (breakdown).

Rules (Part 3):
  - 1H Zone = high/low of 09:15-10:15.
  - Breakout = any 1-MINUTE candle CLOSE > 1H zone HIGH, any time AFTER 10:15.
    No upper cutoff -- a break at 11:30 or 14:00 still counts.
  - Breakdown = any 1-MINUTE candle CLOSE < 1H zone LOW, same window.
  - Only the stock's FIRST event of the day counts (one event per stock):
    a stock that breaks out and later breaks down stays a breakout, and
    vice versa. Sector strength does not change the direction.
  - Ranking is by event TIME (earliest = rank 1), separately per direction,
    so breakdowns never shift breakout ranks. 1H SP is shown only as
    reference and does NOT affect the order.
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from app.core.timeframes import BREAKOUT_WINDOW_START
from app.engine.aggregator import SymbolCandleBook
from app.engine.sp_math import directional_sp


class BreakoutEntry(BaseModel):
    symbol: str
    sector: str
    one_hour_sp: float
    one_hour_high: float
    one_hour_low: float
    breakout_price: float
    breakout_time: datetime
    current_price: float
    rank: int | None = None
    direction: str = "BREAKOUT"  # "BREAKOUT" | "BREAKDOWN"


def detect_breakout(
    symbol: str,
    sector: str,
    book: SymbolCandleBook,
    sector_is_bearish: bool,
    zone: tuple[float, float, float] | None = None,
) -> BreakoutEntry | None:
    """Return a BreakoutEntry for this stock's FIRST break of its 1H zone.

    Scans the 1-minute candles after 10:15 (no upper cutoff) for the first
    close above the zone HIGH (direction BREAKOUT) or below the zone LOW
    (direction BREAKDOWN). `sector_is_bearish` only picks the reference 1H SP
    value. Returns None if no qualifying break occurs.

    ``zone`` is the 09:15-10:15 (high, low, close) from an EXACT source -- the
    broker's own minutes or the exchange's day OHLC, as resolved by
    ``app.engine.sp_live.resolve_slots``. Pass it whenever one is available.

    Why it must be passed rather than folded out of the book: our own 1-minute
    candles are built by sampling the WebSocket's LTP ticks, so the high and low
    they record sit INSIDE the minute's true range -- a trade between two ticks
    is simply never seen. Folded across the first hour those small misses
    compound into a zone whose HIGH is meaningfully below the real one (and LOW
    above it). The stock then only has to reach that understated high for the
    scan to call a breakout the market never printed, which is why a long list
    of stocks that had not broken out kept appearing on the board. The
    exact-source zone removes that whole class of false events.

    Without a ``zone`` the old book-folded zone is used; only direct callers and
    tests (whose books are broker-exact by construction) do that.
    """
    if zone is None:
        folded = book.hour_candle(0)  # 09:15-10:15
        if folded is None:
            return None
        zone_high, zone_low, zone_close = folded.high, folded.low, folded.close
    else:
        zone_high, zone_low, zone_close = zone

    one_hour_sp = directional_sp(zone_high, zone_low, zone_close, sector_is_bearish)

    for minute in book.minutes_after(BREAKOUT_WINDOW_START):
        if minute.close > zone_high:
            direction = "BREAKOUT"
        elif minute.close < zone_low:
            direction = "BREAKDOWN"
        else:
            continue
        return BreakoutEntry(
            symbol=symbol,
            sector=sector,
            one_hour_sp=one_hour_sp,
            one_hour_high=zone_high,
            one_hour_low=zone_low,
            breakout_price=minute.close,
            breakout_time=minute.end,
            current_price=book.last_price,
            direction=direction,
        )
    return None


def rank_breakouts(entries: list[BreakoutEntry]) -> list[BreakoutEntry]:
    """Rank by event time ascending (earliest = rank 1), per direction.

    Breakouts and breakdowns are numbered independently, so adding breakdowns
    leaves every breakout's rank exactly as before. SP is NOT used.
    """
    ordered = sorted(entries, key=lambda e: e.breakout_time)
    counters: dict[str, int] = {}
    ranked: list[BreakoutEntry] = []
    for e in ordered:
        copy = e.model_copy()
        counters[e.direction] = counters.get(e.direction, 0) + 1
        copy.rank = counters[e.direction]
        ranked.append(copy)
    return ranked


def build_breakout_filter(
    instruments_with_sector_dir: list[tuple[str, str, bool]],  # (symbol, sector, is_bearish)
    books: dict[str, SymbolCandleBook],
    cache: dict | None = None,
    trading_date=None,
    zones: dict[str, tuple[float, float, float]] | None = None,
    require_exact_zone: bool = False,
) -> list[BreakoutEntry]:
    """Scan all tracked stocks and return the ranked Breakout Filter section.

    ``cache`` (optional, caller-owned dict) memoises each symbol's scan against
    the pair that fully determines it: the book's mutation ``revision`` and the
    sector's bullish/bearish flag (the flag only picks which reference 1H SP is
    reported). While both are unchanged the stored result is reused, because
    rescanning identical candles can only produce the identical answer. Any new
    or repaired minute bumps the revision and forces a real rescan, so the
    cache never hides a correction -- it only removes repeated work.

    ``trading_date`` (optional) pins the scan to one day: a book whose newest
    candle is from another date is skipped entirely. Without it a book that
    still holds only yesterday's minutes -- normal for the first minutes after
    a restart, while ~200 symbols rehydrate through a rate-limited broker API
    -- produces yesterday's break and it gets reported as today's. Callers in
    the live engine pass today's IST date; tests run on a fixed day and leave
    it unset.

    ``zones`` maps symbol -> the 09:15-10:15 (high, low, close) from an exact
    source; see ``detect_breakout`` for why a tick-built zone invents breakouts.
    With ``require_exact_zone`` a symbol that has no entry there is SKIPPED
    rather than judged against the tick-built fold, so an understated zone can
    no longer put a stock on the board. The live engine sets both; a symbol is
    skipped only until the first-hour repair makes its zone exact, which is
    exactly the stock whose zone cannot be trusted yet.

    This matters because the scan runs several times a minute over ~200 books
    and each pass walks every 1-minute candle since 09:15 (a few hundred by the
    close, with timezone conversions per candle). Without the memo the cost
    grows through the session and the scan cannot be run often enough to show a
    break promptly; with it, only the symbols that actually printed a new
    candle are rescanned.
    """
    entries: list[BreakoutEntry] = []
    for symbol, sector, is_bearish in instruments_with_sector_dir:
        book = books.get(symbol)
        if book is None:
            continue
        if trading_date is not None and book.trading_date != trading_date:
            continue

        zone = (zones or {}).get(symbol)
        if zone is None and require_exact_zone:
            continue

        # The zone is part of the key: a repaired zone must force a rescan, or
        # a break found against the understated one would survive the fix.
        key = (book.revision, sector, is_bearish, zone)
        hit = cache.get(symbol) if cache is not None else None
        if hit is not None and hit[0] == key:
            entry = hit[1]
            if entry is not None:
                # current_price is the only field that moves without a candle
                # mutation; keep it as live as an uncached scan would.
                entry = entry.model_copy(update={"current_price": book.last_price})
        else:
            entry = detect_breakout(symbol, sector, book, is_bearish, zone=zone)
            if cache is not None:
                cache[symbol] = (key, entry)

        if entry is not None:
            entries.append(entry)
    return rank_breakouts(entries)
