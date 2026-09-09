"""Data source abstraction.

The engine depends only on this protocol, never on Angel One directly. That
keeps the strategy logic testable and lets us swap a live feed for a recorded
replay without touching the engine.

A data source must provide:
  - the instrument universe (symbol -> token, sector, index membership),
  - a stream of completed 1-minute candles per symbol,
  - the day's index % changes (for market-direction detection),
  - per-symbol day % change and last price (for Sector Scope).
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol, runtime_checkable

from app.models.domain import Candle, Instrument


@runtime_checkable
class DataSource(Protocol):
    async def load_instruments(self) -> list[Instrument]:
        """Return the F&O universe with sector + index-membership mapping."""
        ...

    async def stream_minute_candles(self) -> AsyncIterator[Candle]:
        """Yield completed 1-minute candles as they form (live or replayed)."""
        ...

    async def index_pct_changes(self) -> dict[str, float]:
        """Current % change of tracked indices, for market-direction logic."""
        ...

    async def snapshot_pct_changes(self) -> dict[str, float]:
        """Current day % change per symbol (Sector Scope ordering)."""
        ...

    async def close(self) -> None:
        """Release any network resources."""
        ...
