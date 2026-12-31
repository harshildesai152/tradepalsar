"""Sector Flux: the whole intraday session on a 5-minute grid, per sector and per stock.

Feeds the /sectorscopestructure page (Sector Performance cards, the Sector Flux
board and Sector Scope), which replays the day and needs every reading, not just
the latest one.

Grid: 76 slots labelled 09:15, 09:20 ... 15:30. Slot ``i`` holds the close of the
last 1-minute candle that STARTED before ``label + 5 min`` -- i.e. the close of
that 5-minute bar (the 09:15 slot = close of the 09:19 candle; the 15:30 slot
picks up the 15:29 close). A stock with no candle in a slot keeps its previous
reading (forward fill); before its first candle it has none.

Stock change  = close / previous-session close - 1, in %.

Previous close: the exchange's official one (streamed on the live quote) when it is
known, else the stored closing price of the session before (``closing_prices``).
See ``pick_base`` for how the two are checked against the day's open.

Data guards (live data can carry broken points, e.g. a price in paise next to
rupees, which showed sectors at +13,598%):
  * a 1-minute close more than 40% away from that stock's median close of the
    day is ignored;
  * a previous close is used only if the day's first open is within 35% of it
    (NSE F&O stocks do not gap that far; a split or a broken close would) --
    otherwise the stock's change runs from its first open of the day.
Sector change = plain average of its stocks' changes at that slot (Part 1:
                "sector strength = avg % change of its F&O stocks"), over the
                stocks that have a reading.
Volume ratio  = volume so far / the volume normally done by this time of day
                (average full-day volume x the market's usual volume curve).

Session (F&O stocks, since 7 Dec 2026): continuous trading 09:15-15:30, then the
closing auction (orders 15:30-15:40, matched by 15:45), which sets the official
closing price. The candles end at 15:40, before it: ``day_close`` brings it into the
last slot (see ``app/services/day_close.py``).

Pure functions only: the route loads the rows, this module does the maths.
"""

from __future__ import annotations

from array import array
from collections import defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

OPEN_MIN = 9 * 60 + 15          # 09:15
SLOT_MIN = 5
SLOTS = 76                      # 09:15 .. 15:30
MAX_POINT_DEV = 0.40            # a close this far from the day's median is a broken point
MAX_GAP = 0.35                  # a previous close this far from the day's open is not trusted
TIMES = [f"{(OPEN_MIN + i * SLOT_MIN) // 60:02d}:{(OPEN_MIN + i * SLOT_MIN) % 60:02d}" for i in range(SLOTS)]


_IST_OFFSET_MIN = 330          # IST is a fixed UTC+05:30 (no daylight saving)

AUCTION_START = 15 * 60 + 30   # continuous trading in F&O stocks ends, closing auction begins
AUCTION_END = 15 * 60 + 45     # the closing price is out
LIVE_END = 15 * 60 + 40        # last minute of the candles
MAX_CLOSE_GAP = 0.05           # an official close further than this from the day's last price is not trusted
AUCTION_BAND = 0.03            # the auction price is limited to +-3% of its reference price
AUCTION_STEP = 0.001           # an auction that moved a price less than this is not worth a word
MINUTES = LIVE_END - OPEN_MIN + 1


def session_phase(now: datetime) -> str:
    """"pre" | "open" | "auction" | "closed" by IST wall clock (weekday not considered)."""
    m = now.hour * 60 + now.minute
    if m < OPEN_MIN:
        return "pre"
    if m < AUCTION_START:
        return "open"
    return "auction" if m < AUCTION_END else "closed"


def _minute_of(start: datetime) -> int:
    """Minutes since 09:15 IST (negative before the open).

    Aware times (Postgres) use plain arithmetic on the epoch minute -- astimezone() per
    row was the slowest part of a full-day fold. Naive times are already IST (SQLite)."""
    if start.tzinfo is not None:
        return (int(start.timestamp()) // 60 + _IST_OFFSET_MIN) % 1440 - OPEN_MIN
    return start.hour * 60 + start.minute - OPEN_MIN


def slot_of(start: datetime) -> int | None:
    """Slot index of a 1-minute candle by its start time (IST); None before the open."""
    mins = _minute_of(start)
    return None if mins < 0 else min(SLOTS - 1, mins // SLOT_MIN)


class DayGrid:
    """One session's 1-minute open / close / volume per stock, in flat arrays.

    A full day of ~210 stocks is about 2 MB here, against tens of MB as rows, so it
    can stay in memory and take only the newest minutes on each refresh. Writing a
    minute again replaces it (a repaired candle wins). 0.0 = no candle."""

    __slots__ = ("open", "close", "volume", "newest")

    def __init__(self) -> None:
        self.open: dict[str, array] = {}
        self.close: dict[str, array] = {}
        self.volume: dict[str, array] = {}
        self.newest = -1                       # newest minute held by any stock

    def add_rows(self, rows) -> None:
        """rows: iterable of (symbol, start, open, close, volume), any order."""
        for symbol, start, open_, close, volume in rows:
            if not close or close <= 0:
                continue
            m = _minute_of(start)
            if m < 0:
                continue
            m = min(MINUTES - 1, m)
            if symbol not in self.close:
                self.open[symbol] = array("d", bytes(8 * MINUTES))
                self.volume[symbol] = array("d", bytes(8 * MINUTES))
                self.close[symbol] = array("d", bytes(8 * MINUTES))
            self.open[symbol][m] = open_ or 0.0
            self.close[symbol][m] = close
            self.volume[symbol][m] = volume or 0.0
            if m > self.newest:
                self.newest = m


def closing_prices(rows) -> dict[str, float]:
    """{symbol: closing price} of a session, from its late (symbol, start, close) rows.

    The last price is the closing auction's when it was recorded. One broken last tick
    must not become the whole next day's baseline, so it is used only within the
    auction's own 3% band of the median of the last five closes; else that median."""
    tail: dict[str, list[tuple[datetime, float]]] = defaultdict(list)
    for symbol, start, close in rows:
        if close and close > 0:
            tail[symbol].append((start, float(close)))
    out = {}
    for symbol, points in tail.items():
        points.sort(key=lambda p: p[0])
        last5 = sorted(c for _, c in points[-5:])
        mid, last = last5[len(last5) // 2], points[-1][1]
        out[symbol] = last if abs(last / mid - 1) <= AUCTION_BAND else mid
    return out


def last_trades(rows) -> dict[str, float]:
    """{symbol: its last price in continuous trading} of a session, from its late (symbol, start,
    close) rows. The day's last candle on an ordinary chart ends here; the official close is the
    auction's, minutes later, and can be a percent or more away."""
    newest: dict[str, tuple[int, float]] = {}
    for symbol, start, close in rows:
        m = _minute_of(start) + OPEN_MIN
        if close and close > 0 and m < AUCTION_START and m >= newest.get(symbol, (-1, 0.0))[0]:
            newest[symbol] = (m, float(close))
    return {symbol: price for symbol, (_, price) in newest.items()}


def pick_base(day_open: float, official: float | None, stored: float | None) -> float:
    """The price a stock's change is measured from: its previous close.

    official: the exchange's own; stored: our candles' close of the session before.
    When they differ by more than 5% it is a corporate action (the exchange adjusts,
    stored candles do not) or a bad quote; the one nearer today's open is in the
    scale the stock trades in today. Neither usable: the day's open."""
    def usable(b):
        return bool(b) and b > 0 and abs(day_open / b - 1) <= MAX_GAP

    if usable(official):
        if not stored or stored <= 0 or abs(official / stored - 1) <= 0.05:
            return official
        if abs(day_open / official - 1) <= abs(day_open / stored - 1):
            return official
    return stored if usable(stored) else day_open


def volume_curve(by_minute) -> list[float] | None:
    """Share of a normal day's trading done by the end of each slot (0..1).

    by_minute: iterable of (start, traded value) over earlier sessions. Trading is heavy
    at the open and near the close, so "half the day gone" is not "half the volume"."""
    per_slot = [0.0] * SLOTS
    for start, value in by_minute:
        s = slot_of(start)
        if s is not None and value and value > 0:
            per_slot[s] += float(value)
    total = sum(per_slot)
    if total <= 0:
        return None
    out, run = [], 0.0
    for v in per_slot:
        run += v
        out.append(run / total)
    return out


def closing_change(closes: dict[str, float], bases: dict[str, float], sector_of: dict[str, str]) -> dict[str, float]:
    """{sector: its change at a session's close, in %}: the same sum as the 15:30 reading.

    closes  {symbol: the official closing price of that session}
    bases   {symbol: the exchange's previous close on that day}

    A sector with prices for less than half of its stocks is left out.
    """
    changes: dict[str, list] = {}
    for symbol, sector in sector_of.items():
        close, base = closes.get(symbol), bases.get(symbol)
        changes.setdefault(sector, []).append(round((close / base - 1) * 100, 2) if close and base else None)
    out = {}
    for sector, members in changes.items():
        known = [c for c in members if c is not None]
        if known and 2 * len(known) >= len(members):
            out[sector] = round(sum(known) / len(known), 2)
    return out


# A sector's strength, -100 (bearish) to +100 (bullish): three signs, each from -1 to +1.
# The weights are a choice, not a market standard.
STRENGTH_PRICE, STRENGTH_BREADTH, STRENGTH_VOLUME = 40, 30, 30
STRENGTH_FULL_MOVE = 1.0        # %: on a quiet day the biggest sector move counts as at least this
STRENGTH_MAX_VOLUME = 3.0       # one stock at 30x its volume must not speak for its whole sector


def sector_strength(sectors: dict[str, tuple[float, list]]) -> dict[str, dict]:
    """How strong every sector is right now, and which way.

    sectors  {name: (its change since 09:15, [(a stock's change since 09:15, its volume
             against normal or None), ...])}

    price    the sector's change against the biggest sector change of the moment
    breadth  stocks up minus stocks down, of all its stocks
    volume   the same, each stock counted with its volume against normal

    Returns {name: {"strength": -100..100, "rising": stocks up, "volume_up": % of the volume in
    them, or None}}. Without volumes the other two signs share the weight.
    """
    full = max([STRENGTH_FULL_MOVE, *(abs(change) for change, _ in sectors.values())])
    out = {}
    for name, (change, stocks) in sectors.items():
        up = sum(1 for move, _ in stocks if move > 0)
        down = sum(1 for move, _ in stocks if move < 0)
        signs = [(STRENGTH_PRICE, change / full), (STRENGTH_BREADTH, (up - down) / len(stocks) if stocks else 0.0)]
        weighed = [(move, min(ratio, STRENGTH_MAX_VOLUME)) for move, ratio in stocks if ratio]
        total = sum(v for _, v in weighed)
        share = None
        if total > 0:
            rising = sum(v for move, v in weighed if move > 0)
            falling = sum(v for move, v in weighed if move < 0)
            signs.append((STRENGTH_VOLUME, (rising - falling) / total))
            share = round(rising / total * 100)
        score = sum(w * s for w, s in signs) / sum(w for w, _ in signs)
        out[name] = {"strength": round(score * 100), "rising": up, "volume_up": share}
    return out


def build_sector_flux(
    rows,
    prev_close: dict[str, float],
    sector_of: dict[str, str],
    names: dict[str, str] | None = None,
    avg_volume: dict[str, float] | None = None,
    official: dict[str, float] | None = None,
    curve: list[float] | None = None,
    day_close: dict[str, float] | None = None,
    last_trade: dict[str, float] | None = None,
) -> dict:
    """Fold 1-minute candles into the 5-minute grid.

    rows       a DayGrid, or an iterable of (symbol, start, open, close, volume)
    prev_close {symbol: stored closing price of the session before}
    official   {symbol: the exchange's previous close} (optional, preferred)
    sector_of  {symbol: sector}; other symbols are ignored
    names      {symbol: company name} (optional)
    avg_volume {symbol: average full-day volume of recent sessions} (optional)
    curve      ``volume_curve`` of recent sessions (optional; without it no ratio)
    day_close  {symbol: this session's official closing price} once it is over (optional):
               the 15:30 reading of the day
    last_trade ``last_trades`` of the session before (optional): a stock whose official close the
               auction set somewhere else gets it as "last_trade"

    Returns {"times", "latest_slot", "sectors": [...], "stocks": {sector: [...]}}.
    Every array runs from slot 0 to ``latest_slot`` inclusive.
    """
    names, avg_volume, official = names or {}, avg_volume or {}, official or {}
    day_close, last_trade = day_close or {}, last_trade or {}
    if isinstance(rows, DayGrid):
        grid = rows
    else:
        grid = DayGrid()
        grid.add_rows(rows)

    folded = {}          # symbol -> (close per slot, volume per slot, first open)
    for symbol, closes in list(grid.close.items()):
        if symbol not in sector_of:
            continue
        seen = sorted(c for c in closes if c > 0)
        if not seen:
            continue
        mid = seen[len(seen) // 2]
        opens, volumes = grid.open[symbol], grid.volume[symbol]
        slots, vols, day_open = {}, defaultdict(float), None
        for m in range(grid.newest + 1):
            c = closes[m]
            if c <= 0 or abs(c / mid - 1) > MAX_POINT_DEV:       # none, or a broken point
                continue
            s = min(SLOTS - 1, m // SLOT_MIN)
            slots[s] = c                                          # the slot's last candle wins
            vols[s] += volumes[m]
            if day_open is None:
                o = opens[m]
                day_open = o if o > 0 and abs(o / mid - 1) <= MAX_POINT_DEV else c
        if slots:
            end = day_close.get(symbol)
            if end and end > 0 and abs(end / slots[max(slots)] - 1) <= MAX_CLOSE_GAP:
                slots[SLOTS - 1] = end
            folded[symbol] = (slots, vols, day_open)

    if not folded:
        return {"times": TIMES, "latest_slot": -1, "sectors": [], "stocks": {}}

    latest = max(max(slots) for slots, _, _ in folded.values())
    n = latest + 1

    # volume normally done by the end of each slot; the newest slot is still filling,
    # so only the minutes it has are counted
    expected = None
    if curve:
        expected = list(curve[:n])
        if latest < SLOTS - 1:
            done = min(SLOT_MIN, grid.newest - latest * SLOT_MIN + 1) / SLOT_MIN
            before = expected[latest - 1] if latest else 0.0
            expected[latest] = before + (expected[latest] - before) * done

    stocks_by_sector: dict[str, list[dict]] = defaultdict(list)
    for symbol, (slots, vols, day_open) in folded.items():
        base = pick_base(day_open, official.get(symbol), prev_close.get(symbol))
        avg = avg_volume.get(symbol)
        ltp, chg, cum, ratio = [], [], [], []
        last_c, total = None, 0.0
        for i in range(n):
            last_c = slots.get(i, last_c)
            total += vols.get(i, 0.0)
            ltp.append(None if last_c is None else round(last_c, 2))
            chg.append(None if last_c is None else round((last_c / base - 1) * 100, 2))
            cum.append(int(total))
            normal = avg * expected[i] if avg and expected else 0.0
            ratio.append(round(total / normal, 2) if normal > 0 else None)
        row = {
            "symbol": symbol,
            "name": names.get(symbol, ""),
            "prev_close": round(base, 2),
            "ltp": ltp,
            "change": chg,
            "volume": cum,
        }
        trade = last_trade.get(symbol)
        if trade and base == official.get(symbol) and AUCTION_STEP <= abs(base / trade - 1) <= MAX_CLOSE_GAP:
            row["last_trade"] = round(trade, 2)
        if avg:
            row["avg_volume"] = int(avg)
            if expected:
                row["volume_ratio"] = ratio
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
        sectors.append({"name": sector, "series": series, "advancing": adv, "declining": dec,
                        "count": len(members), "strength": [], "rising": [], "volume_up": []})

    for i in range(n):
        now = sector_strength({
            s["name"]: (s["series"][i] - s["series"][0], [
                (round(m["change"][i] - m["change"][0], 2), m["volume_ratio"][i] if "volume_ratio" in m else None)
                for m in stocks_by_sector[s["name"]] if m["change"][0] is not None])
            for s in sectors})
        for s in sectors:
            for key, value in now[s["name"]].items():
                s[key].append(value)

    sectors.sort(key=lambda s: s["series"][-1], reverse=True)
    return {"times": TIMES, "latest_slot": latest, "sectors": sectors, "stocks": dict(stocks_by_sector)}


def live_snapshot(
    quotes: dict[str, float],
    bases: dict[str, float],
    sector_of: dict[str, str],
    last: dict[str, tuple[float, float]] | None = None,
    opening: dict | None = None,
) -> dict:
    """The page's live point: every stock and sector right now.

    quotes  {symbol: live price}; bases {symbol: the previous close the day's
    history uses} -- the same base, so the live point continues the series
    without a jump. last {symbol: (ltp, change)} = each stock's newest reading in
    the history: a stock with no fresh quote keeps it, so a sector's average is
    always over the same stocks as its series. A price more than MAX_POINT_DEV
    from its base is a broken quote and is skipped.
    opening {"stocks": {symbol: its change at 09:15}, "sectors": {name: its change at 09:15},
    "volume": {symbol: newest volume against normal}}: with it every sector also gets its strength.
    Returns {"stocks": {symbol: {ltp, change}}, "sectors": {name: {change, advancing, declining, count,
    strength, rising, volume_up}}}.
    """
    stocks: dict[str, dict] = {}
    per_sector: dict[str, list[float]] = defaultdict(list)
    seen = set()
    for sym, px in quotes.items():
        base = bases.get(sym)
        sec = sector_of.get(sym)
        if not base or not sec or not px or px <= 0:
            continue
        if abs(px / base - 1) > MAX_POINT_DEV:
            continue
        chg = round((px / base - 1) * 100, 2)
        stocks[sym] = {"ltp": round(px, 2), "change": chg}
        per_sector[sec].append(chg)
        seen.add(sym)
    for sym, (ltp, chg) in (last or {}).items():
        sec = sector_of.get(sym)
        if sym in seen or sec is None or chg is None:
            continue
        stocks[sym] = {"ltp": ltp, "change": chg}
        per_sector[sec].append(chg)
    sectors = {
        name: {
            "change": round(sum(v) / len(v), 2),
            "advancing": sum(1 for x in v if x > 0),
            "declining": sum(1 for x in v if x < 0),
            "count": len(v),
        }
        for name, v in per_sector.items() if v
    }
    if opening:
        first, volume = opening["stocks"], opening["volume"]
        moves: dict[str, list] = defaultdict(list)
        for sym, st in stocks.items():
            if first.get(sym) is not None:
                moves[sector_of[sym]].append((round(st["change"] - first[sym], 2), volume.get(sym)))
        now = sector_strength({name: (s["change"] - opening["sectors"][name], moves[name])
                               for name, s in sectors.items() if name in opening["sectors"]})
        for name, extra in now.items():
            sectors[name].update(extra)
    return {"stocks": stocks, "sectors": sectors}
