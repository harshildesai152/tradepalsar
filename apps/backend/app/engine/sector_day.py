"""Change % of one sector, minute by minute (the sector line of the Stock OI Overview).

Same rule as Sector Flux and Sector Scope: the plain average of the change of the sector's
F&O stocks from their previous close. Only the grid differs, one minute instead of five, so
that the line lies on the minutes of the stock's own line. Once the session is over its last
reading is the exchange's official close (services/day_close.py), again as on those pages.

A stock without a usable previous close is left out: its change cannot be known.
Pure functions only; services/sector_change.py loads the data.
"""
from __future__ import annotations

from app.engine.sector_flux import AUCTION_START, MAX_CLOSE_GAP, MAX_GAP, MAX_POINT_DEV, OPEN_MIN, DayGrid

# With no price of any of its stocks for this long the sector is unknown, not unchanged.
# At the end of the session that is normal (the closing auction prints once): the last price holds.
MAX_SILENCE = 10
LATE = AUCTION_START - OPEN_MIN - MAX_SILENCE


def _stock_changes(grid: DayGrid, symbol: str, base: float | None, end: float | None) -> tuple[dict[int, float], float] | None:
    """One stock: {minute since 09:15: change %} at the minutes it has a price, and the change at
    the close: `end`, its official price, or the last price when that is missing or implausible."""
    closes = grid.close[symbol]
    seen = sorted(c for c in closes if c > 0)
    if not seen or not base or base <= 0:
        return None
    mid = seen[len(seen) // 2]
    out = {}
    for m, c in enumerate(closes):
        if c <= 0 or abs(c / mid - 1) > MAX_POINT_DEV:        # none, or a broken point
            continue
        if not out:
            o = grid.open[symbol][m]
            if abs((o if o > 0 else c) / base - 1) > MAX_GAP:  # split or bad close: no base
                return None
        out[m], px = round((c / base - 1) * 100, 2), c
    if not out:
        return None
    if not (end and end > 0 and abs(end / px - 1) <= MAX_CLOSE_GAP):
        end = px
    return out, round((end / base - 1) * 100, 2)


def sector_day(grid: DayGrid, bases: dict[str, float], day_close: dict[str, float] | None = None) -> dict | None:
    """The sector's day: {"change": [...], "close": %, "stocks": n}.

    "change" has one value per minute from 09:15 to the newest candle; None before the first
    price and in a stretch without any. "close" is None until `day_close`, {symbol: official
    closing price}, is there. `bases` {symbol: previous close} also names the members."""
    ends = day_close or {}
    stocks = [c for s in grid.close if s in bases and (c := _stock_changes(grid, s, bases[s], ends.get(s)))]
    if not stocks:
        return None
    change, now, heard = [], [None] * len(stocks), None
    for m in range(grid.newest + 1):
        for i, (c, _) in enumerate(stocks):
            if m in c:
                now[i], heard = c[m], m
        have = [v for v in now if v is not None]
        silent = heard is None or (m - heard > MAX_SILENCE and heard < LATE)
        change.append(None if silent else _mean(have))
    return {"change": change, "close": _mean([e for _, e in stocks]) if ends else None, "stocks": len(stocks)}


def _mean(values: list[float]) -> float:
    return round(sum(values) / len(values), 2)


def change_at(day: dict, minute_of_day: int, final: bool = False) -> float | None:
    """The sector's change % at a clock minute (555 = 09:15): the newest value for a reading
    slightly ahead of the candles, None once the candles have stopped. `final`: the session's
    last reading, which takes the official close when it is known."""
    m, newest = minute_of_day - OPEN_MIN, len(day["change"]) - 1
    if final and day["close"] is not None and minute_of_day >= AUCTION_START:
        return day["close"]
    if m < 0 or (m > newest + MAX_SILENCE and newest < LATE):
        return None
    return day["change"][min(m, newest)]
