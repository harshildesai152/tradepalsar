"""WebSocket connection manager for broadcasting engine updates.

Events broadcast match the docs' WebSocket events, e.g.:
  sector_strength_update, stock_ranking_update, market_direction_update,
  stock_breakout_detected, breakout_filter_updated, cz_formed, cz_breakout.
Here we use a single channel and tag each message with the originating job.
"""
from __future__ import annotations

import asyncio
import json
import logging

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class ConnectionManager:
    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket, *, accept: bool = True) -> None:
        # accept=False: the socket was already accepted (and authenticated)
        # by the endpoint before it is registered for pushes.
        if accept:
            await ws.accept()
        async with self._lock:
            self._connections.add(ws)

    async def disconnect(self, ws: WebSocket) -> None:
        async with self._lock:
            self._connections.discard(ws)

    async def broadcast(self, message: dict) -> None:
        async with self._lock:
            targets = list(self._connections)
        if not targets:
            return

        # Serialize ONCE, off the event loop (Dec 2026). send_json re-encoded the
        # (multi-hundred-KB) full-state payloads for every client inside the
        # per-client timeout; on Render's small CPU that ran past 5s, the client
        # was silently dropped from the set while its socket stayed open -- so
        # the page never reconnected and its index cards froze until a refresh.
        try:
            text = await asyncio.to_thread(json.dumps, message, separators=(",", ":"), ensure_ascii=False)
        except Exception:
            logger.exception("ws broadcast: payload not serializable (%s)", message.get("event"))
            return

        # Send to every client concurrently with a per-client timeout, so one
        # slow / half-open socket can't stall the broadcast to everyone else
        # (head-of-line blocking). Clients that error or time out are dropped.
        async def _send(ws: WebSocket) -> WebSocket | None:
            try:
                await asyncio.wait_for(ws.send_text(text), timeout=10.0)
                return None
            except Exception:
                return ws

        results = await asyncio.gather(*(_send(ws) for ws in targets))
        dead = [ws for ws in results if ws is not None]
        if dead:
            async with self._lock:
                for ws in dead:
                    self._connections.discard(ws)
            # Close them too: a dropped-but-open socket gets no frames and the
            # client never learns it should reconnect.
            for ws in dead:
                try:
                    await asyncio.wait_for(ws.close(code=1011), timeout=2.0)
                except Exception:
                    pass
            logger.info("ws broadcast: closed %d slow/broken client(s) (%s)", len(dead), message.get("event"))


manager = ConnectionManager()
