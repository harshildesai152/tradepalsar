"""Exact first-hour SP candles, anchored on the exchange's own day OHLC.

Every SP value on the SP Structure board is the SP of ONE candle that runs
from 09:15 to a given moment: open of 09:15, highest high, lowest low, and the
price at that moment. That candle is exactly the stock's DAY candle so far,
and the exchange sends the day's open / high / low in every Angel SNAP_QUOTE
tick (``open_price_of_the_day`` / ``high_price_of_the_day`` /
``low_price_of_the_day``). Reading those fields gives the same high and low a
broker chart (Kite, Angel) shows -- even when some of our ticks are dropped or
arrive late, which is what made the tick-built 1-minute candles drift.

``SpTracker`` keeps, for every stock:
  * ``slots[i]``  -- the cumulative candle as of the last tick the exchange
    stamped before the i-th 5M close (09:20, 09:25 ... 10:15);
  * ``live``      -- the cumulative candle as of the latest tick (any time).

``resolve_slots`` then picks, per 5M slot, the best source in this order:
  1. broker 1-minute candles (getCandleData) when every minute up to that close
     came from the broker -- identical to the Kite chart;
  2. the exchange-anchored snapshot above;
  3. the tick-built 1-minute candles (last resort, e.g. right after a restart),
     joined onto the previous slot so a high / low already seen is never lost.

A restart or feed drop inside the hour leaves a snapshot that stopped before its
close. Later 1-minute candles of that slot are folded on top of it, and a slot
whose close nothing reached is reported in ``stale`` instead of passing for a
finished value.

All maths is plain floats; this module never touches the network or the DB.
"""
from __future__ import annotations

import json
import threading
from datetime import date, datetime, time, timedelta

from app.core.timeframes import IST, is_trading_day

SLOT_COUNT = 12          # 09:20 ... 10:15
SLOT_SECONDS = 300
FEED_END_GRACE = timedelta(seconds=15)  # feed seen this close to a slot's end = covered
GAP_AFTER = timedelta(minutes=5)        # nothing this long after a close = a gap, not lag
OPEN_T = time(9, 15)
HOUR_COUNT = 6           # 10:15 ... 15:15: the closes of the six 1H candles (CZ)

# Timeframe label -> index of the slot whose close ends that timeframe.
TF_SLOT = {"5M": 0, "10M": 1, "15M": 2, "30M": 5, "1H": 11}

SRC_BROKER = "broker"      # getCandleData minutes (exact)
SRC_EXCHANGE = "exchange"  # exchange day OHLC + LTP from live ticks
SRC_TICKS = "ticks"        # our own tick-built 1-minute candles


def hour_close(trade_date: date, idx: int) -> datetime:
    """IST datetime at which the idx-th 1H candle closes (10:15 for 0 ... 15:15 for 5)."""
    return IST.localize(datetime.combine(trade_date, OPEN_T)) + timedelta(hours=idx + 1)


def slot_close(trade_date: date, idx: int) -> datetime:
    """IST datetime at which slot `idx` closes (09:20 for 0 ... 10:15 for 11)."""
    base = IST.localize(datetime.combine(trade_date, OPEN_T))
    return base + timedelta(seconds=SLOT_SECONDS * (idx + 1))


class SpTracker:
    """Thread-safe store of exchange-anchored cumulative candles (see module doc).

    Written from the WebSocket thread (``on_quote``), read from API handlers and
    scheduler threads. One lock, held only for dict updates.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.trade_date: date | None = None
        # symbol -> [ (o, h, l, c) | None ] * SLOT_COUNT
        self._slots: dict[str, list] = {}
        # symbol -> [trade time behind each slot] (newest trade wins)
        self._slot_ts: dict[str, list] = {}
        # symbol -> (o, h, l, c, trade_ts)
        self._live: dict[str, tuple] = {}
        # newest trade of ANY stock inside each slot, and overall: tells "this
        # stock did not trade" from "we were not receiving anything"
        self._feed_ts: list = [None] * SLOT_COUNT
        self.feed_last: datetime | None = None
        self._dirty = False
        # symbol -> the exchange's day (high, low) as of the last trade inside each
        # 1H candle, and the newest trade of any stock inside it (see hour_mark)
        self._hours: dict[str, list] = {}
        self._hour_feed: list = [None] * HOUR_COUNT

    # --- writes ---------------------------------------------------------------

    def on_quote(
        self,
        symbol: str,
        ts: datetime,
        ltp: float,
        day_open: float,
        day_high: float,
        day_low: float,
    ) -> None:
        """Record one tick. `ts` is the time of the tick's LAST TRADE (IST).

        A packet that arrives late (after a 5M close) but whose last trade was
        before it still updates that close's slot; an older trade never
        overwrites a newer one.
        """
        if ltp <= 0 or day_open <= 0 or day_high <= 0 or day_low <= 0:
            return
        ts = ts.astimezone(IST)
        if not is_trading_day(ts.date()):
            return
        open_dt = IST.localize(datetime.combine(ts.date(), OPEN_T))
        secs = (ts - open_dt).total_seconds()
        if secs < 0:
            return  # pre-open packet: the day candle starts at 09:15
        # The day high/low always contain the last trade; guard a packet whose
        # day fields lag its LTP by a few milliseconds.
        high = max(day_high, ltp, day_open)
        low = min(day_low, ltp, day_open)
        candle = (day_open, high, low, ltp)
        with self._lock:
            if self.trade_date != ts.date():
                if self.trade_date is not None and ts.date() < self.trade_date:
                    return  # stale packet from an older session
                self.trade_date = ts.date()
                self._slots = {}
                self._slot_ts = {}
                self._live = {}
                self._feed_ts = [None] * SLOT_COUNT
                self.feed_last = None
                self._hours = {}
                self._hour_feed = [None] * HOUR_COUNT
            if self.feed_last is None or ts > self.feed_last:
                self.feed_last = ts
            prev = self._live.get(symbol)
            if prev is None or ts >= prev[4]:
                self._live[symbol] = (*candle, ts)
            hour = int(secs // 3600)
            if hour < HOUR_COUNT:
                if self._hour_feed[hour] is None or ts > self._hour_feed[hour]:
                    self._hour_feed[hour] = ts
                marks = self._hours.get(symbol)
                if marks is None:
                    marks = self._hours[symbol] = [None] * HOUR_COUNT
                if marks[hour] is None or ts >= marks[hour][2]:
                    marks[hour] = (high, low, ts)
            idx = int(secs // SLOT_SECONDS)
            if idx < SLOT_COUNT:
                if self._feed_ts[idx] is None or ts > self._feed_ts[idx]:
                    self._feed_ts[idx] = ts
                slots = self._slots.get(symbol)
                if slots is None:
                    slots = [None] * SLOT_COUNT
                    self._slots[symbol] = slots
                seen = self._slot_ts.setdefault(symbol, [None] * SLOT_COUNT)
                if seen[idx] is None or ts >= seen[idx]:
                    seen[idx] = ts
                    slots[idx] = candle
                    self._dirty = True

    # --- reads ----------------------------------------------------------------

    def slots(self, symbol: str) -> list:
        with self._lock:
            s = self._slots.get(symbol)
            return list(s) if s else [None] * SLOT_COUNT

    def live(self, symbol: str) -> tuple | None:
        with self._lock:
            return self._live.get(symbol)

    def hour_mark(self, symbol: str, idx: int) -> tuple[float, float] | None:
        """The exchange's day (high, low) at the close of the idx-th 1H candle.

        None when we cannot vouch for it: the stock sent nothing in that hour, or
        the feed was down when the hour closed. The caller makes sure our tick
        processing is past the close."""
        with self._lock:
            marks, seen, day = self._hours.get(symbol), self._hour_feed[idx], self.trade_date
        if marks is None or marks[idx] is None or seen is None or day is None:
            return None
        if seen < hour_close(day, idx) - FEED_END_GRACE:
            return None
        return marks[idx][:2]

    def times(self, symbol: str) -> tuple[list, list, datetime | None]:
        """(trade time behind each of the stock's slots, newest trade of any
        stock per slot, newest trade overall). None where unknown."""
        with self._lock:
            s = self._slot_ts.get(symbol)
            return (list(s) if s else [None] * SLOT_COUNT), list(self._feed_ts), self.feed_last

    # --- persistence (survives a restart inside the first hour) ----------------

    def dump(self) -> tuple[date | None, str | None]:
        """JSON of today's slots, or (date, None) when nothing changed."""
        with self._lock:
            if not self._dirty or self.trade_date is None:
                return self.trade_date, None
            self._dirty = False
            body: dict = {s: v for s, v in self._slots.items()}
            body["_ts"] = {
                s: [int(t.timestamp()) if t else None for t in v] for s, v in self._slot_ts.items()
            }
            return self.trade_date, json.dumps(body, separators=(",", ":"))

    def load(self, trade_date: date, raw: str) -> int:
        """Restore saved slots for `trade_date`; live ticks win over saved ones."""
        try:
            body = json.loads(raw or "{}")
        except ValueError:
            return 0
        times = body.pop("_ts", None) or {}  # absent in rows saved before Dec 2026
        n = 0
        with self._lock:
            if self.trade_date not in (None, trade_date):
                return 0
            self.trade_date = trade_date
            for sym, saved in body.items():
                if not isinstance(saved, list) or len(saved) != SLOT_COUNT:
                    continue
                cur = self._slots.setdefault(sym, [None] * SLOT_COUNT)
                seen = self._slot_ts.setdefault(sym, [None] * SLOT_COUNT)
                saved_ts = times.get(sym) or [None] * SLOT_COUNT
                for i, v in enumerate(saved):
                    if cur[i] is None and v:
                        cur[i] = tuple(float(x) for x in v)
                        n += 1
                        if saved_ts[i]:
                            ts = datetime.fromtimestamp(saved_ts[i], tz=IST)
                            seen[i] = ts
                            if self._feed_ts[i] is None or ts > self._feed_ts[i]:
                                self._feed_ts[i] = ts
        return n


def slots_complete(resolved: dict, trade_date: date) -> bool:
    """True when every ALREADY-CLOSED slot of `resolved` carries a candle.

    This is exactly the SP Structure board's own notion of a complete row --
    every finished column shows a number -- so the first-hour repair job can
    ask "is this stock's row still broken?" with the same answer the trader
    sees. A slot whose close the feed skipped (``gap``) needs the broker's
    candles just as much as an empty one; a slot that is only waiting for a
    lagging feed does not. A row for another session, or one with no closed slot
    yet, is not complete.
    """
    if resolved.get("date") != trade_date:
        return False
    done = resolved.get("done") or 0
    if done <= 0:
        return False
    return all(s is not None for s in resolved["slots"][:done]) and not any(
        resolved.get("gap", [])[:done]
    )


def _fold(minutes: list) -> tuple | None:
    if not minutes:
        return None
    o = minutes[0].open
    h = max(c.high for c in minutes)
    lo = min(c.low for c in minutes)
    return (o, h, lo, minutes[-1].close)


def _extend(candle: tuple, later: tuple) -> tuple:
    """`candle` continued by `later`: first open, widest range, last close."""
    return (candle[0], max(candle[1], later[1]), min(candle[2], later[2]), later[3])


def resolve_slots(book, tracker: SpTracker | None, symbol: str, now: datetime) -> dict:
    """Best cumulative candle per 5M slot for one stock (see module doc).

    Returns ``{"date", "slots": [(o,h,l,c)|None]*12, "src": [str|None]*12,
    "done": n_finished, "live": (o,h,l,c)|None, "live_slot": idx|None,
    "stale": [bool]*12, "gap": [bool]*12}``.
    ``stale``: the slot has closed but no data reaches its close, so its value is
    an earlier one. ``gap``: stale, and the feed is already past it (or long
    silent), so only the broker's candles can still fill it.
    A slot is only filled once it has CLOSED (its close time <= now) for
    today's session; an older session in the book is shown complete.
    """
    minutes, exact = book.first_hour_minutes() if book is not None else ([], [])
    trade_date = minutes[0].start.astimezone(IST).date() if minutes else None
    t_slots = tracker.slots(symbol) if tracker is not None else [None] * SLOT_COUNT
    t_date = tracker.trade_date if tracker is not None else None
    if t_date is not None and (trade_date is None or t_date > trade_date):
        # Tracker is on a newer session than the book (book still has the last
        # session's rehydrated candles): book minutes are not usable.
        trade_date, minutes, exact = t_date, [], []
    elif t_date != trade_date:
        t_slots = [None] * SLOT_COUNT

    t_ts, feed_ts, feed_last = (
        tracker.times(symbol) if tracker is not None and t_date == trade_date
        else ([None] * SLOT_COUNT, [None] * SLOT_COUNT, None)
    )

    out = [None] * SLOT_COUNT
    src = [None] * SLOT_COUNT
    stale = [False] * SLOT_COUNT
    gap = [False] * SLOT_COUNT
    if trade_date is None:
        return {"date": None, "slots": out, "src": src, "done": 0, "live": None,
                "live_slot": None, "stale": stale, "gap": gap}

    today = now.astimezone(IST).date()
    open_dt = IST.localize(datetime.combine(trade_date, OPEN_T))
    done = 0
    mi = 0
    all_exact = True
    carried = None       # last known cumulative candle (for slots with no trade)
    for i in range(SLOT_COUNT):
        close_dt = open_dt + timedelta(seconds=SLOT_SECONDS * (i + 1))
        if trade_date == today and close_dt > now:
            break
        # minutes that START before this slot's close
        first = mi
        while mi < len(minutes) and minutes[mi].start < close_dt:
            all_exact = all_exact and exact[mi]
            mi += 1
        inside = minutes[first:mi]  # this slot's own minutes
        book_c = _fold(minutes[:mi])
        # Broker minutes describe this close only if they get there: the slot's
        # last minute is in, or the broker already has a later one.
        reaches = bool(inside) and inside[-1].start >= close_dt - timedelta(minutes=1)
        broker_reaches = book_c is not None and all_exact and (
            reaches or (mi < len(minutes) and exact[mi]))
        snap = t_slots[i]
        if broker_reaches or (book_c is not None and all_exact and snap is None and carried is None):
            out[i], src[i] = book_c, SRC_BROKER
        elif snap is not None:
            out[i], src[i] = snap, SRC_EXCHANGE
            if t_ts[i] is not None:
                # Minutes after the snapshot's last trade: it stopped early
                # (restart / feed drop) and they hold the rest of the slot. The
                # minute of that trade counts too when it is the broker's.
                k = next((j for j in range(first, mi) if minutes[j].start > t_ts[i]
                          or (exact[j] and minutes[j].end > t_ts[i])), mi)
                if k < mi:
                    longer = _extend(snap, _fold(minutes[k:mi]))
                    if longer != snap:
                        out[i] = longer
                        src[i] = SRC_EXCHANGE if all(exact[k:mi]) else SRC_TICKS
        elif inside and carried is not None:
            out[i] = _extend(carried[0], _fold(inside))
            if out[i] == carried[0]:
                src[i] = carried[1]
            else:
                src[i] = SRC_BROKER if all_exact else SRC_TICKS
        elif book_c is not None and carried is None:
            out[i], src[i] = book_c, SRC_TICKS
        elif carried is not None:
            out[i], src[i] = carried
        if not (broker_reaches or reaches):
            if feed_ts[i] is not None:
                stale[i] = feed_ts[i] < close_dt - FEED_END_GRACE
            else:
                stale[i] = snap is None and not inside
            gap[i] = stale[i] and (
                (feed_last is not None and feed_last >= close_dt) or now - close_dt > GAP_AFTER)
        if out[i] is not None:
            carried = (out[i], src[i])
        done = i + 1

    live = None
    live_slot = None
    if trade_date == today and tracker is not None and done < SLOT_COUNT:
        lv = tracker.live(symbol)
        if lv is not None and lv[4].astimezone(IST).date() == today:
            live = lv[:4]
            live_slot = done
    return {"date": trade_date, "slots": out, "src": src, "done": done, "live": live, "live_slot": live_slot,
            "stale": stale, "gap": gap}
