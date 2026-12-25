"""What only the Sector Scope breakout board (/sectorscope) needs, beside the engine.

* Every stock's previous close, the base of the board's day %. Taken from the live
  quotes, kept for the day under the same key the Sector Scope & Stocks page uses
  (system_settings ``sfprev:DATE``), and read back after a restart.
* A small price frame every few seconds for the stocks on the board. The full push
  (~100 KB, every 15 s) carried the only price updates before.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time as _time
from datetime import datetime

from app.api.payloads import build_board_prices
from app.core.timeframes import IST, is_market_open, session_day

logger = logging.getLogger(__name__)

PRICE_PUSH_SECONDS = 3
QUOTE_READ_SECONDS = 15
DB_RETRY_SECONDS = 60
PREV_CLOSE_KEY = "sfprev:"


class BoardFeed:
    def __init__(self, orch, source, manager, persistence: bool) -> None:
        self.orch, self.source, self.manager, self.persistence = orch, source, manager, persistence
        self._saved: dict[str, float] = {}
        self._next_quotes = 0.0
        self._next_db = 0.0
        self._last_sent: dict | None = None

    async def run(self) -> None:
        while True:
            try:
                await self.step(datetime.now(IST))
            except Exception:
                logger.exception("breakout board feed failed")
            await asyncio.sleep(PRICE_PUSH_SECONDS)

    async def step(self, now: datetime) -> None:
        if not self.orch.instruments:            # the server is still starting
            return
        await self.keep_previous_closes(now)
        if not is_market_open(now) or not self.manager.wanted("board_prices"):
            return
        frame = build_board_prices(self.orch, now)
        if frame["prices"] and frame["prices"] != self._last_sent:
            self._last_sent = frame["prices"]
            await self.manager.broadcast(frame)

    async def keep_previous_closes(self, now: datetime) -> None:
        book, mono, day = self.orch.prev_closes, _time.monotonic(), session_day(now)
        if book.day != day:
            if mono < self._next_db:
                return
            self._next_db = mono + DB_RETRY_SECONDS
            official, stored = await self._read(day) if self.persistence else ({}, {})
            book.start_day(day, official, stored)
            self._saved = dict(official)
            self._next_db = 0.0
            logger.info("breakout board: previous closes for %s: %d from the exchange, %d stored",
                        day, len(official), len(stored))
        reader = getattr(self.source, "live_stock_quotes", None)
        if reader is None or mono < self._next_quotes:
            return
        self._next_quotes = mono + QUOTE_READ_SECONDS
        book.note_quotes(now, reader())
        # nearly every stock has ticked: save, once a day in practice
        if (self.persistence and book.official != self._saved and mono >= self._next_db
                and len(book.official) >= 0.8 * len(self.orch.instruments)):
            from app.db.repository import prune_system_settings, set_system_setting

            self._next_db = mono + DB_RETRY_SECONDS
            snapshot = dict(book.official)
            await set_system_setting(f"{PREV_CLOSE_KEY}{day.isoformat()}", json.dumps(snapshot))
            self._saved = snapshot
            await prune_system_settings(PREV_CLOSE_KEY, days=8)

    @staticmethod
    async def _read(day) -> tuple[dict[str, float], dict[str, float]]:
        from app.db.repository import get_system_setting, load_prev_session_closes

        raw = json.loads(await get_system_setting(f"{PREV_CLOSE_KEY}{day.isoformat()}", "") or "{}")
        return {s: float(v) for s, v in raw.items() if v and float(v) > 0}, await load_prev_session_closes(day)
