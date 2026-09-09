"""WebSocket connection manager for broadcasting engine updates.

Events broadcast match the docs' WebSocket events, e.g.:
  sector_strength_update, stock_ranking_update, market_direction_update,
  stock_breakout_detected, breakout_filter_updated, cz_formed, cz_breakout.
Here we use a single channel and tag each message with the originating job.
"""
from __future__ import annotations

import asyncio
import logging

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class ConnectionManager:
    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket) -> None:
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

        # Send to every client concurrently with a per-client timeout, so one
        # slow / half-open socket can't stall the broadcast to everyone else
        # (head-of-line blocking). Clients that error or time out are dropped.
        async def _send(ws: WebSocket) -> WebSocket | None:
            try:
                await asyncio.wait_for(ws.send_json(message), timeout=5.0)
                return None
            except Exception:
                return ws

        results = await asyncio.gather(*(_send(ws) for ws in targets))
        dead = [ws for ws in results if ws is not None]
        if dead:
            async with self._lock:
                for ws in dead:
                    self._connections.discard(ws)


manager = ConnectionManager()
