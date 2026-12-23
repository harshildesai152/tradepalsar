"""One trading day of option-chain OI for one (index, expiry), kept compact (pure, no I/O).

Why this exists (Dec 2026)
--------------------------
The OI Analytics page kept a day as ~25k dicts and rebuilt all of them from the
database on every 3-min bucket. On Render's 0.15 CPU each rebuild held the event
loop for 3-5 s, past the 5 s health check, so the server was restarted during
market hours -- and every restart lost OI readings.

A day is now a list of `Reading`s (the whole chain at one moment, as arrays:
~3 KB each). A new bucket is appended; nothing already loaded is read again.

Incomplete readings
-------------------
After a (re)start the live feed fills the chain strike by strike. A reading taken
in that moment has strikes missing, or one side of a strike still at 0, so its
totals are too low and look like a big unwinding. `ExpiryDay` marks a reading
`partial` when strikes that held more than `PARTIAL_SHARE` of the last known OI
are absent from it, and the page's maths skips it.
"""
from __future__ import annotations

from array import array
from bisect import bisect_left
from datetime import date, datetime

# Share of the last known OI that may be missing before a reading is unusable.
# Real OI does not vanish leg by leg: a leg only goes to exactly 0 when every
# position in it is closed, which is a tiny part of the chain.
PARTIAL_SHARE = 0.02
# Never skip more readings in a row than this (3 x 3 min): if the "missing" OI
# stays away that long, it really is gone and the new state is accepted.
MAX_PARTIAL_RUN = 3


# A day with fewer readings than this is too young to judge (`pick_session`) ..
MIN_READINGS_TO_JUDGE = 4
# .. and an earlier day with fewer is not a full session (server was off).
MIN_SESSION_READINGS = 30


def pick_session(rows: list[dict], today: date) -> tuple[date | None, set[str], bool]:
    """The trading day to show: (day, its expiries, today_is_idle).

    `rows`: {trade_date, expiry, buckets, distinct} per stored day and expiry,
    `distinct` = how many different OI totals that day holds.

    A market holiday is recognised by its data: in a session the index OI moves
    in practically every 3-min reading; on a holiday every reading is the same.
    Such a day is skipped for the last real session.
    """
    by_day: dict[date, dict[str, dict]] = {}
    for r in rows:
        by_day.setdefault(r["trade_date"], {})[r["expiry"]] = r

    def lead(day: date) -> dict:
        return max(by_day[day].values(), key=lambda r: r["buckets"])

    def moves(r: dict) -> bool:
        return r["distinct"] >= 3 and r["distinct"] * 5 >= r["buckets"]

    idle = False
    if today in by_day:
        r = lead(today)
        if r["buckets"] < MIN_READINGS_TO_JUDGE or moves(r):
            return today, set(by_day[today]), False
        idle = True
    earlier = sorted((d for d in by_day if d < today), reverse=True)
    full = [d for d in earlier if moves(lead(d)) and lead(d)["buckets"] >= MIN_SESSION_READINGS]
    # No full session stored: the day with the most readings, the newest on a tie.
    day = full[0] if full else max(
        earlier, key=lambda d: (moves(lead(d)), lead(d)["buckets"], d), default=today if idle else None)
    return day, set(by_day.get(day, ())), idle and day != today


class Reading:
    """The option chain at one moment: parallel arrays, one slot per strike."""

    __slots__ = ("label", "ts", "spot", "atm", "strikes", "call", "put",
                 "call_chg", "put_chg", "partial")

    def __init__(self, label: str, ts: datetime | str, spot, atm, strikes, call, put,
                 call_chg=None, put_chg=None) -> None:
        self.label = label            # "HH:MM" IST of the 3-min bucket
        self.ts = ts                  # bucket time (or the observation time, for a live reading)
        self.spot = float(spot or 0.0)
        self.atm = float(atm or 0.0)
        self.strikes = array("d", strikes)
        self.call = array("d", call)
        self.put = array("d", put)
        # Change vs the previous close as stored with the row. Only kept when no
        # previous close is known for the expiry (then it is all there is).
        self.call_chg = array("d", call_chg) if call_chg is not None else None
        self.put_chg = array("d", put_chg) if put_chg is not None else None
        self.partial = False

    def oi(self) -> dict[float, tuple[float, float]]:
        """{strike: (call OI, put OI)}"""
        return dict(zip(self.strikes, zip(self.call, self.put)))

    def total(self) -> float:
        return sum(self.call) + sum(self.put)

    def has_change(self) -> bool:
        return bool(self.call_chg) and (any(self.call_chg) or any(self.put_chg))

    def same_values(self, other: "Reading") -> bool:
        return (self.ts == other.ts and self.spot == other.spot and self.atm == other.atm
                and self.strikes == other.strikes and self.call == other.call and self.put == other.put)


def missing_share(reading: Reading, ref: dict[float, tuple[float, float]]) -> float:
    """Share of the OI in `ref` whose leg is absent or 0 in `reading` (0.0 - 1.0)."""
    have = reading.oi()
    total = miss = 0.0
    none = (0.0, 0.0)
    for k, (c, p) in ref.items():
        got_c, got_p = have.get(k, none)
        total += c + p
        if got_c <= 0:
            miss += c
        if got_p <= 0:
            miss += p
    return miss / total if total > 0 else 0.0


class ExpiryDay:
    """Every stored reading of one expiry for one trading day, oldest first."""

    __slots__ = ("expiry", "labels", "readings", "base", "version")

    def __init__(self, expiry: str, base: dict[float, dict] | None = None) -> None:
        self.expiry = expiry
        self.labels: list[str] = []                 # sorted "HH:MM"
        self.readings: dict[str, Reading] = {}
        # Previous close per strike: {strike: {"call_oi", "put_oi"}}, or None.
        self.base = base or None
        self.version = 0                            # bumped whenever the content changes

    def set_base(self, base: dict[float, dict] | None) -> None:
        if (base or None) is self.base:
            return
        self.base = base or None
        self._recheck(0)
        self.version += 1

    def add(self, readings: list[Reading]) -> bool:
        """Insert or replace readings. Returns True when anything changed."""
        first = None
        for r in readings:
            old = self.readings.get(r.label)
            if old is not None and old.same_values(r):
                continue
            i = bisect_left(self.labels, r.label)
            if old is None:
                self.labels.insert(i, r.label)
            self.readings[r.label] = r
            first = i if first is None else min(first, i)
        if first is None:
            return False
        self._recheck(first)
        self.version += 1
        return True

    def usable(self) -> list[Reading]:
        """Complete readings, oldest first."""
        return [r for l in self.labels if not (r := self.readings[l]).partial]

    def base_oi(self) -> dict[float, tuple[float, float]] | None:
        if not self.base:
            return None
        return {float(k): (float(v.get("call_oi") or 0.0), float(v.get("put_oi") or 0.0))
                for k, v in self.base.items()}

    def last_known_oi(self) -> dict[float, tuple[float, float]] | None:
        """The newest complete chain, else the previous close."""
        for l in reversed(self.labels):
            if not self.readings[l].partial:
                return self.readings[l].oi()
        return self.base_oi()

    def _recheck(self, start: int) -> None:
        """Mark partial readings from index `start` on.

        Each reading is compared with the last complete one before it (the
        previous close for the day's first); with neither, it is taken as is.
        """
        ref, run = None, 0
        for l in reversed(self.labels[:start]):
            if self.readings[l].partial:
                run += 1
            else:
                ref = self.readings[l].oi()
                break
        if ref is None:
            ref = self.base_oi()
        for i in range(start, len(self.labels)):
            r = self.readings[self.labels[i]]
            empty = r.total() <= 0
            lacking = ref is not None and missing_share(r, ref) > PARTIAL_SHARE
            r.partial = empty or (lacking and run < MAX_PARTIAL_RUN)
            if r.partial:
                run += 1
            else:
                ref, run = r.oi(), 0
