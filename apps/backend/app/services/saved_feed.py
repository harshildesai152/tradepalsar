"""One outside source and its last good copy.

Outside sites miss calls now and then (NSE refuses whole ranges of server addresses for
hours). The rows of the last answer are therefore kept, in memory and in the database
(``system_settings``, key ``feed:KEY``), and shown with the time they are from until the
source answers again. "No rows" always means the source said so, never "no answer".
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import time
import zlib
from collections.abc import Awaitable, Callable
from datetime import datetime

from app.core.timeframes import IST

logger = logging.getLogger(__name__)

ASK_AGAIN_SECONDS = 60          # a reader's Refresh reaches the source at most this often
REWRITE_SECONDS = 6 * 3600      # how often an unchanged copy gets its newer time stored


class SourceDown(Exception):
    """The source gave no answer we can use. ``wait``: seconds to leave it alone."""

    def __init__(self, reason: str, wait: float = 0.0) -> None:
        super().__init__(reason)
        self.wait = wait


class SavedFeed:
    def __init__(self, key: str, name: str, fetch: Callable[[], Awaitable[list[dict]]],
                 every: float, retry: float = 600.0, on_rows: Callable[[], None] | None = None) -> None:
        self.key, self.name, self.every, self.retry = f"feed:{key}", name, every, retry
        self._fetch, self._on_rows = fetch, on_rows or (lambda: None)     # on_rows: called when the rows changed
        self.reset()

    def reset(self) -> None:
        self.rows: list[dict] = []
        self.as_of: datetime | None = None      # when the source gave these rows
        self.error: str | None = None           # why the last call failed; None when it worked
        self.asked_at = float("-inf")           # time.monotonic() of the last call
        self.next_ask = 0.0
        self._loaded = False
        self._written = ("", float("-inf"))
        self._task: asyncio.Task | None = None

    # --- asking the source ----------------------------------------------------

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def due(self) -> bool:
        return time.monotonic() >= self.next_ask

    def start(self) -> asyncio.Task:
        """Ask the source in the background. Calls at the same moment share one request."""
        if not self.running:
            self._task = asyncio.create_task(self._ask())
        return self._task

    async def refresh(self) -> None:
        await asyncio.shield(self.start())

    async def refresh_for_reader(self, wait: float = 20.0) -> None:
        """The page's Refresh button: ask now, unless the source was asked a moment ago."""
        await self.load_saved()
        if self.running or time.monotonic() - self.asked_at >= ASK_AGAIN_SECONDS:
            await self._wait(wait)

    async def ready(self, wait: float = 12.0) -> None:
        """Have rows to show: the kept copy at once, or a short wait for the first answer."""
        await self.load_saved()
        if self.as_of is None:
            if self.running or self.due():
                await self._wait(wait)
        elif self.due():
            self.start()

    async def _wait(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self.refresh(), seconds)
        except TimeoutError:
            pass        # still running; the page asks again

    async def _ask(self) -> None:
        self.asked_at = time.monotonic()
        try:
            rows = await self._fetch()
        except SourceDown as exc:
            reason, wait = str(exc), exc.wait
        except Exception as exc:
            logger.warning("feed %s failed", self.name, exc_info=True)
            reason, wait = type(exc).__name__, 0.0
        else:
            self.rows, self.as_of, self.error = rows, datetime.now(IST), None
            self._on_rows()
            self.next_ask = time.monotonic() + self.every
            logger.info("feed %s: %d rows", self.name, len(rows))
            await self._save()
            return
        self.error = reason
        wait = max(wait, self.retry)
        self.next_ask = time.monotonic() + wait
        logger.warning("feed %s: %s; showing %s, next try in %d min", self.name, reason,
                       f"the copy of {self.as_of:%d %b %H:%M}" if self.as_of else "nothing", wait // 60)

    async def correct(self, rows: list[dict]) -> None:
        """Better rows than the source gave; they stand until it is asked again."""
        self.rows = rows
        self._on_rows()
        await self._save()

    # --- the stored copy ------------------------------------------------------

    @staticmethod
    def _stored() -> bool:
        from app.core.config import get_settings

        return get_settings().persistence_enabled

    async def load_saved(self) -> None:
        """Read the stored copy once after a start; an answer of the source wins over it."""
        if self._loaded:
            return
        if self._stored():
            from app.db.repository import get_system_setting

            try:
                raw = await get_system_setting(self.key, "")
            except Exception as exc:
                logger.warning("feed %s: stored copy unreadable (%r), trying again", self.name, exc)
                return
            self._loaded = True
            if raw and self.as_of is None:
                try:
                    data = json.loads(self._unpack(raw))
                    self.rows, self.as_of = data["rows"], datetime.fromisoformat(data["as_of"])
                    self._on_rows()
                except Exception as exc:
                    logger.warning("feed %s: stored copy is damaged (%r), left out", self.name, exc)
                    return
                self._written = (self._mark(self._text(self.rows)), time.monotonic())
                age = (datetime.now(IST) - self.as_of).total_seconds()
                self.next_ask = time.monotonic() + max(0.0, self.every - age)
        self._loaded = True

    @staticmethod
    def _text(rows: list[dict]) -> str:
        return json.dumps(rows, separators=(",", ":"), ensure_ascii=False)

    @staticmethod
    def _pack(text: str) -> str:
        """A results season is 1 MB of rows, rewritten every hour: stored as a tenth of that."""
        return "z:" + base64.b64encode(zlib.compress(text.encode())).decode() if len(text) > 20_000 else text

    @staticmethod
    def _unpack(stored: str) -> str:
        return zlib.decompress(base64.b64decode(stored[2:])).decode() if stored.startswith("z:") else stored

    @staticmethod
    def _mark(text: str) -> str:
        return hashlib.blake2b(text.encode(), digest_size=8).hexdigest()

    async def _save(self) -> None:
        if not self._stored():
            return
        text, now = self._text(self.rows), time.monotonic()
        mark = self._mark(text)
        if mark == self._written[0] and now - self._written[1] < REWRITE_SECONDS:
            return
        from app.db.repository import set_system_setting

        try:
            await set_system_setting(self.key, self._pack(f'{{"as_of":"{self.as_of.isoformat()}","rows":{text}}}'))
            self._written = (mark, now)
        except Exception as exc:
            logger.warning("feed %s: copy not stored (%r)", self.name, exc)

    # --- what the page is told ------------------------------------------------

    def status(self) -> dict:
        """state: ok | saved (an older copy is shown) | loading | down (nothing to show)."""
        if self.as_of is None:
            state = "loading" if self.running or self.asked_at == float("-inf") else "down"
        else:
            age = (datetime.now(IST) - self.as_of).total_seconds()
            state = "ok" if age <= 2 * self.every else "saved"
        return {
            "name": self.name,
            "state": state,
            "as_of": self.as_of.isoformat(timespec="seconds") if self.as_of else None,
            "reason": self.error if state in ("saved", "down") else None,
            "retry_in": round(max(0.0, self.next_ask - time.monotonic())) if state in ("saved", "down") else None,
        }


async def keep_fresh(feeds: list[SavedFeed], step: float = 60.0) -> None:
    """Background task: ask each source again when its copy is due, one after the other."""
    while True:
        for feed in feeds:
            try:
                await feed.load_saved()
                if feed.due():
                    await feed.refresh()
            except Exception:
                logger.exception("feed %s: refresh failed", feed.name)
        await asyncio.sleep(step)
