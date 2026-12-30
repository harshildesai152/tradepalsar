"""Earlier volumes of stocks that have just joined F&O, for Sector Scope & Stocks.

A stock's volume is compared with the earlier sessions we have on file (1-minute
candles). A stock that joined today has none, so it had no ratio and was missing from the
Volume check without a word (CUPID and six more on 30 Dec 2026). The next day it would
have been measured against its unusual first day alone.

For every session on file, a stock without candles in it is asked from the broker once:
its 1-minute candles of those days, added up per day -- the same measure as ours. Only the
sums are kept (system_settings ``sfvol:DATE``). No candles are stored, so the other pages
see nothing new.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import date, datetime, time, timedelta

from sqlalchemy import select

from app.core.timeframes import IST, is_trading_day, session_day
from app.db import repository

logger = logging.getLogger(__name__)

KEY = "sfvol:"
BEFORE_OPEN = time(8, 45)      # a trading day's volumes are fetched before it opens
MOST = 30                      # stocks a day: more than this is a gap in our candles, not new stocks
RETRY_MINUTES, MAX_TRIES = 5, 5


async def load(day: date) -> dict[str, dict[str, float]]:
    """{symbol: {ISO date: shares traded}} saved for the page of `day`; {} when there is none."""
    return json.loads(await repository.get_system_setting(f"{KEY}{day.isoformat()}", "") or "{}")


async def save(day: date, volumes: dict[str, dict[str, float]]) -> None:
    await repository.set_system_setting(f"{KEY}{day.isoformat()}", json.dumps(volumes))
    await repository.prune_system_settings(KEY, days=8)


async def sessions_on_file(day: date) -> dict[date, set[str]]:
    """{session before `day`: the stocks we have candles of}."""
    from app.db.models import Candle1m

    async with repository.get_sessionmaker()() as db:
        rows = (await db.execute(
            select(Candle1m.trade_date, Candle1m.symbol).where(Candle1m.trade_date < day).distinct()
        )).all()
    out: dict[date, set[str]] = {}
    for d, symbol in rows:
        out.setdefault(d, set()).add(symbol)
    return out


def missing(on_file: dict[date, set[str]], symbols: set[str]) -> dict[str, list[date]]:
    """{stock: the sessions it has no candles in}. A session counts when half the stocks have it."""
    days = sorted(d for d, have in on_file.items() if 2 * len(have & symbols) >= len(symbols))
    gaps = {s: [d for d in days if s not in on_file[d]] for s in sorted(symbols)}
    return {s: gap for s, gap in gaps.items() if gap}


class DayVolumes:
    """Fetches what is missing, once per stock and day. `step` is called about once a minute."""

    def __init__(self) -> None:
        self.day: date | None = None
        self.on_file: dict[date, set[str]] = {}
        self.known: dict[str, dict[str, float]] = {}
        self.tries: dict[str, int] = {}
        self.next_try: datetime | None = None

    async def step(self, source, instruments, now: datetime) -> date | None:
        """The day whose volumes this call has completed further, else None."""
        today = now.date()
        day = today if is_trading_day(today) and now.time() >= BEFORE_OPEN else session_day(now)
        if not instruments or (self.day == day and self.next_try and now < self.next_try):
            return None
        if self.day != day:
            self.on_file, self.known = await sessions_on_file(day), await load(day)
            self.day, self.tries, self.next_try = day, {}, None
        todo = {}
        for symbol, days in missing(self.on_file, {i.symbol for i in instruments}).items():
            days = [d for d in days if d.isoformat() not in self.known.get(symbol, {})]
            if days and self.tries.get(symbol, 0) < MAX_TRIES:
                todo[symbol] = days
        if not todo:
            return None
        self.next_try = now + timedelta(minutes=RETRY_MINUTES)
        if len(todo) > MOST:
            logger.warning("earlier volumes for %s: %d stocks have gaps, not asked", day, len(todo))
            self.tries.update(dict.fromkeys(todo, MAX_TRIES))
            return None

        got = []
        for symbol, days in todo.items():
            self.tries[symbol] = self.tries.get(symbol, 0) + 1
            try:
                await source.wait_for_rest_budget()          # the live pages go first
                volumes = await source.fetch_day_volumes(symbol, days[0], days[-1])
            except Exception as e:
                logger.warning("earlier volumes for %s: %s failed (%s)", day, symbol, str(e)[:120])
                continue
            # 0 for a day it did not trade (not listed yet): known, and not asked again
            self.known[symbol] = {**self.known.get(symbol, {}),
                                  **{d.isoformat(): volumes.get(d, 0.0) for d in days}}
            got.append(symbol)
        if not got:
            return None
        await save(day, self.known)
        logger.info("earlier volumes for %s, from the broker: %s", day, "; ".join(
            f"{s} " + ", ".join(f"{d[5:]} {v:.0f}" for d, v in sorted(self.known[s].items())) for s in got))
        return day


async def worker(app, on_volumes) -> None:
    """Runs for the server's lifetime; `on_volumes(day)` puts them on the page."""
    if not hasattr(app.state.data_source, "fetch_day_volumes"):
        return
    taker = DayVolumes()
    while True:
        await asyncio.sleep(60)
        try:
            day = await taker.step(app.state.data_source, app.state.orchestrator.instruments, datetime.now(IST))
            if day:
                await on_volumes(day)
        except Exception:
            logger.exception("earlier volumes: this round failed")
