"""The day's official closing prices, for Sector Scope & Stocks.

Since 7 Dec 2026 F&O stocks trade until 15:30. A closing auction follows (orders
15:30-15:40, matched by 15:45) and its price is the official close. Our 1-minute
candles stop at 15:40, so they end on the last trade BEFORE the auction, and the
page's last reading was not the exchange's close.

Once the auction is over, every stock is asked from the broker one time (50 stocks per
request) and its last traded price taken -- if that trade is the auction's. Kept in
system_settings (``sfclose:DATE``), so a restart does not lose it.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import date, datetime, time, timedelta

from app.core.timeframes import IST, is_trading_day
from app.db import repository

logger = logging.getLogger(__name__)

KEY = "sfclose:"
PASSES = (time(15, 46), time(16, 5))   # after the matching; again after the post-close session
UNTIL = time(23, 30)
AUCTION_FROM = time(15, 35)            # the auction ends 15:38-15:40: an earlier last trade is not its price
ENOUGH = 0.95                          # of the stocks; with fewer the pass is tried again
RETRY_MINUTES, MAX_TRIES = 5, 6


async def load(day: date) -> dict[str, float]:
    """{symbol: official close} saved for `day`; {} when there is none."""
    saved = json.loads(await repository.get_system_setting(f"{KEY}{day.isoformat()}", "") or "{}")
    return {s: float(v) for s, v in saved.items() if v and float(v) > 0}


async def save(day: date, closes: dict[str, float]) -> None:
    await repository.set_system_setting(f"{KEY}{day.isoformat()}", json.dumps(closes))
    await repository.prune_system_settings(KEY, days=8)


async def fetch(source, instruments, day: date) -> dict[str, float]:
    """{symbol: closing price} of the stocks whose last trade is `day`'s closing auction."""
    refs = {("NSE", str(i.token)): i.symbol for i in instruments if i.token}
    quotes = await source.fetch_contract_quotes(list(refs))
    return {
        refs[ref]: round(q["ltp"], 2)
        for ref, q in quotes.items()
        if q["ltp"] > 0 and q["at"] is not None and q["at"].date() == day and q["at"].time() >= AUCTION_FROM
    }


class DayClose:
    """Takes the closing prices when they are due. `step` is called about once a minute."""

    def __init__(self) -> None:
        self.day: date | None = None
        self.passes_done = 0
        self.tries = 0
        self.next_try: datetime | None = None

    async def step(self, source, instruments, now: datetime) -> dict[str, float] | None:
        """The day's closing prices when this call has read them, else None."""
        today = now.date()
        if self.day != today:
            self.day, self.passes_done, self.tries, self.next_try = today, 0, 0, None
        due = sum(now.time() >= t for t in PASSES)
        if (not instruments or not is_trading_day(today) or now.time() > UNTIL
                or due <= self.passes_done or (self.next_try and now < self.next_try)):
            return None
        self.tries += 1
        self.next_try = now + timedelta(minutes=RETRY_MINUTES)
        got = await fetch(source, instruments, today)
        if len(got) >= ENOUGH * len(instruments) or self.tries >= MAX_TRIES:
            self.passes_done, self.tries, self.next_try = due, 0, None
        logger.info("official close %s: %d of %d stocks", today, len(got), len(instruments))
        if not got:
            return None
        closes = {**await load(today), **got}
        await save(today, closes)
        return closes


async def worker(app, on_close) -> None:
    """Runs for the server's lifetime; `on_close(day, closes)` puts them on the page."""
    if not hasattr(app.state.data_source, "fetch_contract_quotes"):
        return
    taker = DayClose()
    while True:
        try:
            now = datetime.now(IST)
            closes = await taker.step(app.state.data_source, app.state.orchestrator.instruments, now)
            if closes:
                await on_close(now.date(), closes)
        except Exception:
            logger.exception("official close: this round failed")
        await asyncio.sleep(60)
