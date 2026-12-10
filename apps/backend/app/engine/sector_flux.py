"""Sector Flux: the whole intraday session on a 5-minute grid, per sector and per stock.

Feeds the /sectorscopestructure page (Sector Performance cards, the Sector Flux
board and Sector Scope), which replays the day and needs every reading, not just
the latest one.

Grid: 76 slots labelled 09:15, 09:20 ... 15:30. Slot ``i`` holds the close of the
last 1-minute candle that STARTED before ``label + 5 min`` -- i.e. the close of
that 5-minute bar (the 09:15 slot = close of the 09:19 candle; the 15:30 slot
picks up the 15:29 close). A stock with no candle in a slot keeps its previous
reading (forward fill); before its first candle it has none.

Stock change  = close / previous-session close - 1, in % (the same "day change"
                the rest of the app shows).
Sector change = plain average of its stocks' changes at that slot (Part 1:
                "sector strength = avg % change of its F&O stocks"), over the
                stocks that have a reading.

Pure functions only: the route loads the rows, this module does the maths.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

OPEN_MIN = 9 * 60 + 15          # 09:15
SLOT_MIN = 5
SLOTS = 76                      # 09:15 .. 15:30
TIMES = [f"{(OPEN_MIN + i * SLOT_MIN) // 60:02d}:{(OPEN_MIN + i * SLOT_MIN) % 60:02d}" for i in range(SLOTS)]


_IST_OFFSET_MIN = 330          # IST is a fixed UTC+05:30 (no daylight saving)


def slot_of(start: datetime) -> int | None:
    """Slot index of a 1-minute candle by its start time (IST); None outside the session.

    Aware times (Postgres) use plain arithmetic on the epoch minute -- astimezone() per
    row was the slowest part of a full-day fold. Naive times are already IST (SQLite)."""
    if start.tzinfo is not None:
        mins = (int(start.timestamp()) // 60 + _IST_OFFSET_MIN) % 1440 - OPEN_MIN
    else:
        mins = start.hour * 60 + start.minute - OPEN_MIN
    if mins < 0:
        return None
    return min(SLOTS - 1, mins // SLOT_MIN)


def build_sector_flux(
    rows,
    prev_close: dict[str, float],
    sector_of: dict[str, str],
    names: dict[str, str] | None = None,
    avg_volume: dict[str, float] | None = None,
) -> dict:
    """Fold 1-minute rows into the 5-minute grid.

    rows       iterable of (symbol, start, open, close, volume), any order
    prev_close {symbol: previous session close}; a stock without one falls back
               to its first open of the day (its change then runs from the open)
    sector_of  {symbol: sector}; rows of other symbols are ignored
    names      {symbol: company name} (optional)
    avg_volume {symbol: average full-day volume of recent sessions} (optional)

    Returns {"times", "latest_slot", "sectors": [...], "stocks": {sector: [...]}}.
    Every array runs from slot 0 to ``latest_slot`` inclusive.
    """
    names = names or {}
    avg_volume = avg_volume or {}

    close_at: dict[str, dict[int, float]] = defaultdict(dict)
    vol_at: dict[str, dict[int, float]] = defaultdict(lambda: defaultdict(float))
    first: dict[str, tuple[datetime, float]] = {}
    last_start: dict[str, datetime] = {}

    for symbol, start, open_, close, volume in rows:
        if symbol not in sector_of:
            continue
        s = slot_of(start)
        if s is None:
            continue
        # the last candle of a slot wins, whatever order the rows came in
        prev = last_start.get((symbol, s))
        if prev is None or start >= prev:
            close_at[symbol][s] = float(close)
            last_start[(symbol, s)] = start
        vol_at[symbol][s] += float(volume or 0.0)
        if symbol not in first or start < first[symbol][0]:
            first[symbol] = (start, float(open_))

    if not close_at:
        return {"times": TIMES, "latest_slot": -1, "sectors": [], "stocks": {}}

    latest = max(max(m) for m in close_at.values())
    n = latest + 1

    stocks_by_sector: dict[str, list[dict]] = defaultdict(list)
    for symbol, slots in close_at.items():
        base = prev_close.get(symbol) or first[symbol][1]
        if not base:
            continue
        ltp, chg, cum = [], [], []
        last_c, total = None, 0.0
        for i in range(n):
            if i in slots:
                last_c = slots[i]
            total += vol_at[symbol].get(i, 0.0)
            if last_c is None:
                ltp.append(None)
                chg.append(None)
            else:
                ltp.append(round(last_c, 2))
                chg.append(round((last_c / base - 1) * 100, 2))
            cum.append(int(total))
        row = {
            "symbol": symbol,
            "name": names.get(symbol, ""),
            "prev_close": round(base, 2),
            "ltp": ltp,
            "change": chg,
            "volume": cum,
        }
        if avg_volume.get(symbol):
            row["avg_volume"] = int(avg_volume[symbol])
        stocks_by_sector[sector_of[symbol]].append(row)

    sectors = []
    for sector, members in stocks_by_sector.items():
        series, adv, dec = [], [], []
        for i in range(n):
            vals = [m["change"][i] for m in members if m["change"][i] is not None]
            series.append(round(sum(vals) / len(vals), 2) if vals else 0.0)
            adv.append(sum(1 for v in vals if v > 0))
            dec.append(sum(1 for v in vals if v < 0))
        members.sort(key=lambda m: m["symbol"])
        sectors.append({"name": sector, "series": series, "advancing": adv, "declining": dec})

    sectors.sort(key=lambda s: s["series"][-1], reverse=True)
    return {"times": TIMES, "latest_slot": latest, "sectors": sectors, "stocks": dict(stocks_by_sector)}
