"""OI Build-Up · Intraday: every number the /oianalytics/buildup page shows.

One session of one (index, expiry) option chain on a 3-minute grid of 129 slots:
09:15, 09:18 ... 15:36, 15:40. A slot is labelled by the START of its bucket; the
collector reads the chain within seconds of it. The closing slot (15:40) ends up
holding the final chain the exchange publishes after the close.

Rules
  * Opening OI (slot 0) = the previous session's closing OI of each strike: OI cannot
    move before the first trade. A strike listed today opens at 0. With no close on
    file the 09:15 reading is used; without that either, the opening is unknown
    (`open_known` false) and nothing "since 09:15" is given.
  * OI is a level, so a strike keeps its last reported value. A side a bucket did not
    report is NOT 0: that read as a fake -100% unwinding, and as a fake fall of the
    totals after every server restart.
  * Totals, PCR and max pain come from those same per-strike values, so the cards,
    the grid and the charts always agree with each other.
  * Call wall = strike at or above spot with the most call OI; put wall = strike at
    or below spot with the most put OI. A wall is building / unwinding when its OI
    is more than 0.5% above / below that strike's opening OI: the same change the page
    prints next to it, where less than that reads 0%. Opening OI unknown = no status.
  * Regime = change of total OI and of spot over the last 3 slots (9 minutes).
  * A slot's futures price is the price at the slot's START, the moment its spot and
    OI were read. The candle's close is 3 minutes later, which put up to 3 minutes of
    market move into the premium. The closing slot takes the day's last trade: F&O
    trade until 15:40 (since 3 Aug 2026), as long as the slots run.

Pure functions and one in-memory container; app/services/oi_buildup.py does the I/O.
"""
from __future__ import annotations

import json
from array import array
from bisect import bisect_left, bisect_right
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from app.core.timeframes import OI_BUCKET_MINUTES, OI_BUCKETS_PER_DAY

OPEN_MIN = 9 * 60 + 15
SLOTS = OI_BUCKETS_PER_DAY
LAST_SLOT = SLOTS - 1                 # the closing bucket, stored as 15:39 or 15:40
_END_MIN = 15 * 60 + 45               # nothing after this belongs to the session

WALL_MOVE = 0.005                     # of the opening OI
REGIME_SLOTS = 3                      # 9 minutes
REGIME_FLAT = 0.00003                 # a spot move below 0.003% of the opening spot is flat


def label(slot: int) -> str:
    if slot == LAST_SLOT:
        return "15:40"
    m = OPEN_MIN + OI_BUCKET_MINUTES * slot
    return f"{m // 60:02d}:{m % 60:02d}"


TIMES = [label(s) for s in range(SLOTS)]


def slot_of(at: datetime) -> int | None:
    """Slot of an IST wall-clock time; None outside the session."""
    m = at.hour * 60 + at.minute
    if not OPEN_MIN <= m <= _END_MIN:
        return None
    return min(LAST_SLOT, (m - OPEN_MIN) // OI_BUCKET_MINUTES)


def max_pain(strikes: list[float], call: array, put: array) -> float:
    """Strike with the least total payout to option holders (the lowest one on a tie)."""
    n = len(strikes)
    if not n:
        return 0.0
    below = [0.0] * n                 # payout of the calls struck below each strike
    oi = weight = 0.0
    for i in range(n):
        below[i] = strikes[i] * oi - weight
        oi += call[i]
        weight += call[i] * strikes[i]
    best, least = 0, None
    oi = weight = 0.0                 # ... and of the puts struck above it
    for i in range(n - 1, -1, -1):
        pain = below[i] + weight - strikes[i] * oi
        if least is None or pain <= least:
            best, least = i, pain
        oi += put[i]
        weight += put[i] * strikes[i]
    return strikes[best]


def fingerprint(rows: Iterable[tuple[float, float, float]]) -> frozenset:
    """A reading of (strike, call OI, put OI) in a form that compares equal when nothing moved."""
    return frozenset((float(k), int(c or 0), int(p or 0)) for k, c, p in rows if c or p)


@dataclass(slots=True)
class Slot:
    call: array                       # OI per strike, last reported value
    put: array
    spot: float
    spot_known: bool                  # False: before the day's first stored spot
    real: bool                        # False: nothing was stored for this slot
    total_call: int
    total_put: int
    max_pain: float
    call_wall: int                    # index into ChainDay.strikes
    put_wall: int
    call_json: str                    # encoded once: a finished slot never changes
    put_json: str


class ChainDay:
    """One session's chain in flat arrays: ~1 MB, against tens of MB as row dicts, so it
    stays in memory and only takes the newest bucket. Finished slots are computed once."""

    __slots__ = ("strikes", "_spot", "_pos", "_call", "_put", "_base", "_done")

    def __init__(self) -> None:
        self.strikes: list[float] = []            # ascending
        self._spot: dict[int, float] = {}         # stored slot -> spot (0 = not stored)
        self._pos: dict[float, int] = {}
        self._call: dict[int, array] = {}         # stored slot -> OI per strike, 0 = not reported
        self._put: dict[int, array] = {}
        self._base: dict[float, dict] | None = None
        self._done: list[Slot] = []

    def has(self, slot: int) -> bool:
        return slot in self._call

    @property
    def last(self) -> int:
        """Newest stored slot, -1 when empty."""
        return max(self._call, default=-1)

    @property
    def open_known(self) -> bool:
        return self._base is not None or 0 in self._call

    def set_base(self, base: dict[float, dict] | None) -> None:
        """Previous session's closing OI: {strike: {"call_oi", "put_oi"}}."""
        base = base or None
        if base is not self._base:
            self._base = base
            self._grow(base or ())
            self._done.clear()

    def put(self, slot: int, spot: float, rows: Iterable[tuple[float, float, float]]) -> None:
        """Add a stored reading of (strike, call OI, put OI). A second reading of the same
        slot updates it: what it reports wins, what it does not report is kept."""
        rows = list(rows)
        if not rows:
            return
        self._grow(r[0] for r in rows)
        if slot not in self._call:
            self._call[slot], self._put[slot] = self._zeros(), self._zeros()
        self._fill(self._call[slot], self._put[slot], rows)
        self._spot[slot] = float(spot) if spot and spot > 0 else self._spot.get(slot, 0.0)
        del self._done[slot:]                     # later slots carry values from this one

    def traded(self, enough: int = 5) -> bool:
        """False when every stored reading is the same: on a market holiday the collector
        keeps storing the last session's frozen chain. True while there are too few to tell."""
        slots = sorted(self._call)
        if len(slots) < enough or len({v for v in self._spot.values() if v > 0}) > 1:
            return True
        a = slots[0]
        return any(self._call[s] != self._call[a] or self._put[s] != self._put[a] for s in slots[1:])

    def fingerprint(self) -> frozenset:
        """Of the newest stored reading (see the function of the same name)."""
        s = self.last
        return fingerprint(zip(self.strikes, self._call[s], self._put[s]))

    def slots(self, live: tuple[int, float, list] | None = None) -> tuple[list[Slot], int]:
        """Every slot from 09:15 to the newest reading, and the live slot's number (-1 = none).

        `live` = (slot, spot, rows) read from the stream just now. It stands in for the
        bucket still forming and is never stored, so once the bucket is over the slot shows
        its stored reading again."""
        end = self.last
        if not (live and live[2] and live[0] >= max(end, 0) and (live[0] or self.open_known)):
            live = None
        if live:
            self._grow(r[0] for r in live[2])
        elif end < 0:
            return [], -1
        upto = live[0] - 1 if live else end
        while len(self._done) <= upto:
            self._done.append(self._make(len(self._done)))
        out = self._done[:upto + 1]
        if live:
            call, put = self._zeros(), self._zeros()
            self._fill(call, put, live[2])
            out.append(self._make(live[0], (live[1], call, put)))
        return out, live[0] if live else -1

    # --- internals ------------------------------------------------------------

    def _zeros(self) -> array:
        return array("q", bytes(8 * len(self.strikes)))

    def _fill(self, call: array, put: array, rows: list) -> None:
        for k, c, p in rows:
            i = self._pos[float(k)]
            if c and c > 0:
                call[i] = int(c)
            if p and p > 0:
                put[i] = int(p)

    def _grow(self, strikes: Iterable[float]) -> None:
        """Make room for strikes not seen before (listed today, or outside the last chain)."""
        new = {float(k) for k in strikes} - self._pos.keys()
        if not new:
            return
        old = self.strikes
        self.strikes = sorted(set(old) | new)
        self._pos = {k: i for i, k in enumerate(self.strikes)}
        where = [self._pos[k] for k in old]
        for book in (self._call, self._put):
            for s, values in book.items():
                wider = self._zeros()
                for i, v in zip(where, values):
                    wider[i] = v
                book[s] = wider
        self._done.clear()

    def _opening(self) -> tuple[array, array]:
        """OI per strike at 09:15 (see the module docstring)."""
        call, put = self._zeros(), self._zeros()
        base = self._base or {}
        lo, hi = (min(base), max(base)) if base else (float("-inf"), float("inf"))
        order = sorted(self._call)
        for i, k in enumerate(self.strikes):
            b = base.get(k)
            if b is not None:
                call[i], put[i] = int(b.get("call_oi") or 0), int(b.get("put_oi") or 0)
            elif lo <= k <= hi:
                # Not in the close on file, though it existed: measured from its first reading.
                call[i] = next((v for s in order if (v := self._call[s][i]) > 0), 0)
                put[i] = next((v for s in order if (v := self._put[s][i]) > 0), 0)
        return call, put

    def _make(self, s: int, live: tuple[float, array, array] | None = None) -> Slot:
        spot, call, put = live or (self._spot.get(s, 0.0), self._call.get(s), self._put.get(s))
        if s == 0:
            call, put = self._opening()
            first = next((v for k in sorted(self._spot) if (v := self._spot[k]) > 0), 0.0)
            return self._slot(call, put, spot if spot > 0 else first, spot > 0, self.open_known)
        prev = self._done[s - 1]
        if call is None:                          # nothing stored: carried, and marked so
            return Slot(prev.call, prev.put, prev.spot, prev.spot_known, False, prev.total_call, prev.total_put,
                        prev.max_pain, prev.call_wall, prev.put_wall, prev.call_json, prev.put_json)
        return self._slot(
            array("q", [v or p for v, p in zip(call, prev.call)]),
            array("q", [v or p for v, p in zip(put, prev.put)]),
            spot if spot > 0 else prev.spot, spot > 0 or prev.spot_known, True,
        )

    def _slot(self, call: array, put: array, spot: float, spot_known: bool, real: bool) -> Slot:
        ks, n = self.strikes, len(self.strikes)
        above = below = range(n)
        if spot > 0:
            above = range(min(bisect_left(ks, spot), n - 1), n)
            below = range(max(1, bisect_right(ks, spot)))
        return Slot(
            call, put, spot, spot_known, real, sum(call), sum(put), max_pain(ks, call, put),
            max(above, key=call.__getitem__), max(below, key=put.__getitem__),
            f"[{','.join(map(str, call))}]", f"[{','.join(map(str, put))}]",
        )


def regimes(slots: list[Slot]) -> list[dict | None]:
    """{"k", "d", "ds"} per slot: what the OI change and the spot change mean together.

    k: "lb" long build-up (both up), "sb" short build-up (OI up, price down), "sc" short
    covering (OI down, price up), "lu" long unwinding (both down), "flat". None for the
    first slots of the day and for slots without data."""
    out: list[dict | None] = []
    flat = (slots[0].spot if slots else 0.0) * REGIME_FLAT
    for s, now in enumerate(slots):
        if s < REGIME_SLOTS or not now.real:
            out.append(None)
            continue
        then = slots[s - REGIME_SLOTS]
        d = now.total_call + now.total_put - then.total_call - then.total_put
        ds = now.spot - then.spot
        if d == 0 or abs(ds) < flat:
            k = "flat"
        elif d > 0:
            k = "lb" if ds > 0 else "sb"
        else:
            k = "sc" if ds > 0 else "lu"
        out.append({"k": k, "d": d, "ds": round(ds, 2)})
    return out


def futures_line(slots: list[Slot], live_slot: int, quote: dict | None) -> tuple[list, list]:
    """(futures price, premium over spot) per slot, None before the first known price.

    `quote` = {ltp, series: [{t: "HH:MM", ltp, open?}]}: `ltp` in the series is the last
    price of that 3-min bucket, `open` its first. The premium is taken only where both
    prices are of the same moment: in a hole of the series both are carried."""
    quote = quote or {}
    first: dict[int, float] = {}
    last: dict[int, float] = {}
    for r in quote.get("series") or ():
        h, m = str(r["t"]).split(":")
        s = (int(h) * 60 + int(m) - OPEN_MIN) // OI_BUCKET_MINUTES
        if r.get("open"):
            first[s] = float(r["open"])
        if r.get("ltp"):
            last[s] = float(r["ltp"])
    ltp = float(quote.get("ltp") or 0)
    price: list[float | None] = []
    premium: list[float | None] = []
    for s, slot in enumerate(slots):
        if ltp > 0 and (s == live_slot or (s == len(slots) - 1 and not last)):
            p = ltp
        elif s == LAST_SLOT:
            p = last.get(s) or last.get(s - 1)
        else:
            p = first.get(s) or last.get(s - 1) or (last.get(0) if s == 0 else None)
        price.append(round(p, 2) if p else (price[-1] if price else None))
        premium.append(round(p - slot.spot, 2) if p and slot.spot_known else (premium[-1] if premium else None))
    return price, premium


def _num(k: float) -> float | int:
    return int(k) if k == int(k) else k


def to_json(day: ChainDay, live: tuple[int, float, list] | None, quote: dict | None, meta: dict) -> str:
    """The page's whole payload, see `to_parts`."""
    text, calls, puts = to_parts(day, live, quote, meta)
    return f'{text[:-1]},"call_oi":[{",".join(calls)}],"put_oi":[{",".join(puts)}]}}'


def to_parts(
    day: ChainDay, live: tuple[int, float, list] | None, quote: dict | None, meta: dict
) -> tuple[str, list[str], list[str]]:
    """The page's payload, every array running from 09:15 to the newest slot, as JSON in three
    parts: all but the two big tables, then the call OI and the put OI, one text per slot.

    `meta` is merged in as it is (index, dates, status ...); its "prev_close" = {"spot",
    "futures"} is the previous session's close of each (None = unknown)."""
    slots, live_slot = day.slots(live)
    price, premium = futures_line(slots, live_slot, quote)
    prev = meta.get("prev_close") or {}
    known, strikes = day.open_known, [_num(k) for k in day.strikes]

    def moved(now: float | None, then: float | None, digits: int) -> float | None:
        return None if now is None or not then else round(now - then, digits)

    def since_open(now: int, then: int) -> tuple[int | None, float | None]:
        if not known:
            return None, None
        return now - then, round((now - then) / then * 100, 2) if then else None

    def wall(side: str) -> dict:
        out: dict[str, list] = {"strike": [], "oi": [], "change": [], "change_pct": [], "state": []}
        for slot in slots:
            i = getattr(slot, f"{side}_wall")
            oi = getattr(slot, side)[i]
            opening = getattr(slots[0], side)[i]
            change, pct = since_open(oi, opening)
            out["strike"].append(strikes[i])
            out["oi"].append(oi)
            out["change"].append(change)
            out["change_pct"].append(pct)
            out["state"].append(
                None if change is None
                else "build" if change > opening * WALL_MOVE
                else "unwind" if change < -opening * WALL_MOVE
                else "hold"
            )
        return out

    def nearest(spot: float) -> float | int:
        i = bisect_left(day.strikes, spot)
        if i and (i == len(strikes) or spot - strikes[i - 1] <= strikes[i] - spot):
            i -= 1
        return strikes[i]

    spot = [round(s.spot, 2) if s.spot_known else None for s in slots]
    pcr = [round(s.total_put / s.total_call, 4) if s.total_call else None for s in slots]
    calls = [since_open(s.total_call, slots[0].total_call) for s in slots]
    puts = [since_open(s.total_put, slots[0].total_put) for s in slots]
    body = {
        **meta,
        "times": TIMES[:len(slots)],
        "live_slot": live_slot,
        "open_known": known,
        "strikes": strikes,
        "atm": [nearest(s.spot) for s in slots],
        "real": [int(s.real) for s in slots],
        "spot": spot,
        "spot_change": [moved(v, prev.get("spot"), 2) for v in spot],
        "futures": price,
        "futures_change": [moved(v, prev.get("futures"), 2) for v in price],
        "premium": premium,
        "pcr": pcr,
        "pcr_change": [moved(v, pcr[0] if known else None, 4) for v in pcr],
        "max_pain": [_num(s.max_pain) for s in slots],
        "total_call_oi": [s.total_call for s in slots],
        "total_put_oi": [s.total_put for s in slots],
        "call_change": [c[0] for c in calls],
        "call_change_pct": [c[1] for c in calls],
        "put_change": [p[0] for p in puts],
        "put_change_pct": [p[1] for p in puts],
        "call_wall": wall("call"),
        "put_wall": wall("put"),
        "regime": regimes(slots),
    }
    return json.dumps(body, separators=(",", ":")), [s.call_json for s in slots], [s.put_json for s in slots]
