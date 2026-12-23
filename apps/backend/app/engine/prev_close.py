"""Each stock's previous close: what the Sector Scope board's day % is measured from.

Same rule as Sector Scope & Stocks (``sector_flux.pick_base``), so a stock shows the
same % on both pages: the exchange's own previous close, streamed on every live quote,
checked against our stored close of the session before and today's open. On a split or
bonus day the two differ and the one in today's scale is used.
"""
from __future__ import annotations

from datetime import date, datetime, time

from app.engine.sector_flux import pick_base

QUOTES_FROM = time(9, 15)
QUOTES_UNTIL = time(15, 30)     # once today's close is set, the same field may hold that instead


class PrevCloses:
    """One session's previous closes, by symbol."""

    def __init__(self) -> None:
        self.day: date | None = None
        self.official: dict[str, float] = {}   # the exchange's
        self.stored: dict[str, float] = {}     # last price of our candles, the session before

    def start_day(self, day: date, official: dict[str, float], stored: dict[str, float]) -> None:
        self.official, self.stored = dict(official), dict(stored)
        self.day = day

    def note_quotes(self, now: datetime, quotes: dict[str, dict]) -> bool:
        """Take the exchange's previous close from live quotes; True when one changed."""
        if self.day != now.date() or not QUOTES_FROM <= now.time() < QUOTES_UNTIL:
            return False
        changed = False
        for symbol, q in quotes.items():
            close = round(float(q.get("close") or 0.0), 2)
            if close > 0 and self.official.get(symbol) != close:
                self.official[symbol] = close
                changed = True
        return changed

    def change_pct(self, symbol: str, price: float | None, day_open: float | None, day: date) -> float | None:
        """Day change in %, or None when it cannot be known (never a made-up 0.00)."""
        if self.day != day or not price or price <= 0:
            return None
        official, stored = self.official.get(symbol), self.stored.get(symbol)
        if not official and not stored:
            return None
        base = pick_base(day_open, official, stored) if day_open else official or stored
        if base not in (official, stored):
            return None      # neither is in today's scale (split day without the exchange's close)
        return round((price / base - 1) * 100, 2)
