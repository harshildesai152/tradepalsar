"""Per-symbol WebSocket manager for the live chart feed.

Unlike the legacy ``/ws`` broadcast (every client gets every event), this
manager keeps a subscriber set PER SYMBOL, so a closed 1-minute candle is only
sent to the clients actually viewing that symbol. Fan-out is per-candle, not
per-client-per-event, which keeps the feed cheap and gives it headroom to move
behind a broker (Durable Objects / pub-sub) when concurrency grows.

Protocol (client -> server):
    {"action": "subscribe",   "symbols": ["RELIANCE", "TCS"]}
    {"action": "unsubscribe", "symbols": ["RELIANCE"]}

Server -> client (on each closed 1-minute candle):
    {"type": "candle", "symbol": "RELIANCE",
     "candle": {"time": <epoch sec>, "open": o, "high": h, "low": l, "close": c, "volume": v}}

The timeframe is NOT part of the protocol: the client folds the raw 1-minute
candle into whatever timeframe it is currently rendering (and can switch
timeframes without re-subscribing).
"""

from __future__ import annotations

import asyncio
import logging

from fastapi import WebSocket

from app.models.domain import Candle

logger = logging.getLogger(__name__)


class ChartManager:
    def __init__(self) -> None:
        # symbol -> set of WebSockets subscribed to that symbol
        self._symbols: dict[str, set[WebSocket]] = {}
        # ws -> set of symbols it is subscribed to (for clean teardown)
        self._ws_symbols: dict[WebSocket, set[str]] = {}
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket, *, accept: bool = True) -> None:
        # accept=False: the socket was already accepted (and authenticated)
        # by the endpoint before it is registered for pushes.
        if accept:
            await ws.accept()
        async with self._lock:
            self._ws_symbols[ws] = set()

    async def disconnect(self, ws: WebSocket) -> None:
        async with self._lock:
            syms = self._ws_symbols.pop(ws, set())
            for s in syms:
                self._drop(s, ws)

    async def subscribe(self, ws: WebSocket, symbols: list[str]) -> None:
        if not symbols:
            return
        async with self._lock:
            mine = self._ws_symbols.setdefault(ws, set())
            for s in symbols:
                mine.add(s)
                self._symbols.setdefault(s, set()).add(ws)

    async def unsubscribe(self, ws: WebSocket, symbols: list[str]) -> None:
        if not symbols:
            return
        async with self._lock:
            mine = self._ws_symbols.get(ws)
            for s in symbols:
                if mine is not None:
                    mine.discard(s)
                self._drop(s, ws)

    def _drop(self, symbol: str, ws: WebSocket) -> None:
        """Drop `ws` from one symbol's subscriber set (caller holds the lock)."""
        group = self._symbols.get(symbol)
        if group:
            group.discard(ws)
            if not group:
                self._symbols.pop(symbol, None)

    async def push_candle(self, candle: Candle) -> None:
        """Fan a closed 1-minute candle out to subscribers of that symbol."""
        async with self._lock:
            targets = set(self._symbols.get(candle.symbol, ()))
        if not targets:
            return

        payload = {
            "type": "candle",
            "symbol": candle.symbol,
            "candle": {
                "time": int(candle.start.timestamp()),
                "open": round(candle.open, 2),
                "high": round(candle.high, 2),
                "low": round(candle.low, 2),
                "close": round(candle.close, 2),
                "volume": round(candle.volume, 0),
            },
        }

        async def _send(ws: WebSocket) -> WebSocket | None:
            try:
                await asyncio.wait_for(ws.send_json(payload), timeout=3.0)
                return None
            except Exception:
                return ws

        results = await asyncio.gather(*(_send(ws) for ws in targets))
        dead = [ws for ws in results if ws is not None]
        if dead:
            async with self._lock:
                for ws in dead:
                    syms = self._ws_symbols.pop(ws, set())
                    for s in syms:
                        self._drop(s, ws)


chart_manager = ChartManager()
