"""SENSEX option OI: two numbers Angel One gets wrong, and what puts them right (pure, no I/O).

Found on 29 Dec 2026 by comparing all 550 contracts of the 31 Dec chain
-----------------------------------------------------------------------
1. A contract that has NEVER traded comes with a left-over number as its OI, on the live
   feed and on REST alike: 71,000 PE 43.12 L, 78,200 CE 5.41 L, 76,800 CE 2.17 L, all of
   them 0 on the exchange. The put total was 45 L too high and the call total 8 L (PCR 1.11
   instead of 0.88).
2. getOIData's daily close repeats that number on the day of a contract's first trade
   (71,500 PE 14.40 L instead of 20) and has no row for one that has not traded for days.
   73 of the 346 contracts without a trade that day had a wrong previous close.

Contracts that trade were right all along. OI only moves by trading, so:
  * never traded        -> no OI                                                       (`QuoteOI`)
  * no trade yet today  -> its OI is the previous close, and the same all day so far   (`untraded`)
  * the official close cannot be further from the chain we stored that afternoon than
    the contract traded that day; where it is, ours is the close                       (`checked_close`)
Nothing is estimated, and every other index is read as before.
"""
from __future__ import annotations

from collections.abc import Iterable

INDICES = frozenset({"SENSEX"})
SIDES = ("call", "put")


class QuoteOI:
    """Reads a contract's OI off a quote, without the left-over number."""

    def __init__(self) -> None:
        self._none_yet: dict[str, float] = {}     # contract without an OI of its own -> the number sent for it

    def read(self, token: str, oi: float, volume: float, ever_traded: bool) -> float:
        """`volume` = traded today. Around its first trade a contract still shows the left-over
        for a while; on that day its OI cannot be more than what was traded."""
        if not ever_traded:
            self._none_yet[token] = oi
        elif token in self._none_yet and (oi <= volume or not volume):
            self._none_yet.pop(token, None)
        return 0.0 if token in self._none_yet else oi

    def left_over(self) -> tuple[int, float]:
        """(contracts, OI) that is not counted, for the log."""
        found = [oi for oi in list(self._none_yet.values()) if oi > 0]
        return len(found), sum(found)


def checked_close(official: dict[float, dict], ours: dict[float, dict], traded: dict[float, tuple]) -> dict[float, dict]:
    """The official close, with our own stored one where the official OI is impossible.
    `traded` = {strike: (call, put volume of that day)}."""
    out = official
    for strike, mine in ours.items():
        for side, volume in zip(SIDES, traded.get(strike) or (0.0, 0.0)):
            oi, theirs = (float((c or {}).get(f"{side}_oi") or 0) for c in (mine, official.get(strike)))
            if abs(theirs - oi) > volume:
                out = set_close(out, official, strike, side, oi)
    return out


def untraded(row: dict, side: str) -> bool:
    """Quoted, but not traded yet today. Without a price it is not quoted: nothing is known."""
    return float(row.get(f"{side}_ltp") or 0) > 0 and not float(row.get(f"{side}_volume") or 0)


def with_untraded(base: dict[float, dict], rows: Iterable[dict]) -> dict[float, dict]:
    """The previous close, with the OI in `rows` (now) for every contract not traded yet today."""
    out = base
    for r in rows:
        for side in SIDES:
            if untraded(r, side):
                out = set_close(out, base, float(r["strike"]), side, float(r.get(f"{side}_oi") or 0))
    return out


def set_close(out: dict, base: dict, strike: float, side: str, oi: float) -> dict:
    """`out` with one contract's close set. `base` itself is never changed: others hold it."""
    key = f"{side}_oi"
    have = out.get(strike)
    if float((have or {}).get(key) or 0) == oi:
        return out
    if out is base:
        out = dict(base)
    out[strike] = {"call_oi": 0.0, "put_oi": 0.0, **(have or {}), key: oi}
    return out


def settled(oi: float, strike: float, at, fixes: dict[float, tuple]) -> float:
    """A stored OI from bucket `at`. `fixes` = {strike: (bucket, OI)}: up to that bucket the contract
    had not traded, so every reading until then has the same OI."""
    fix = fixes.get(strike)
    return fix[1] if fix is not None and at <= fix[0] else oi
