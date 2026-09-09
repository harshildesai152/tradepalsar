"""Replay data source -- feeds a recorded day from a JSON file.

This lets the full engine + scheduler + API run end-to-end with no live feed,
which is how we demonstrate correctness against the documented examples.

JSON schema (see data/replay_sample.json):
{
  "instruments": [
    {"symbol": "OFSS", "token": "1001", "sector": "IT", "is_nifty": true,
     "is_liquid": false}
  ],
  "indices": {"NIFTY 50": 0.8, "BANK NIFTY": 0.6},
  "minutes": [
    {"symbol": "OFSS", "time": "09:15", "open": 10520, "high": 10525,
     "low": 10515, "close": 10522}
  ]
}

`time` is IST "HH:MM"; the replay date is arbitrary (defaults to today IST).
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from pathlib import Path

from app.core.timeframes import IST
from app.models.domain import Candle, Instrument


class ReplayDataSource:
    def __init__(self, path: str, speed: float = 0.0, day: datetime | None = None) -> None:
        """`speed` = seconds to sleep between minute candles (0 = as fast as
        possible). `day` overrides the calendar date stamped on candles.
        """
        self.path = Path(path)
        self.speed = speed
        self._raw = json.loads(self.path.read_text(encoding="utf-8"))
        base = day or datetime.now(IST)
        self._day = base.replace(hour=0, minute=0, second=0, microsecond=0)
        # Precompute snapshot (last close + day % change) as minutes arrive.
        self._last_price: dict[str, float] = {}
        self._open_price: dict[str, float] = {}

    def _dt(self, hhmm: str) -> datetime:
        h, m = map(int, hhmm.split(":"))
        naive = self._day.replace(hour=h, minute=m)
        return IST.localize(naive) if naive.tzinfo is None else naive

    async def load_instruments(self) -> list[Instrument]:
        return [Instrument(**inst) for inst in self._raw.get("instruments", [])]

    async def stream_minute_candles(self) -> AsyncIterator[Candle]:
        minutes = sorted(self._raw.get("minutes", []), key=lambda r: r["time"])
        for row in minutes:
            start = self._dt(row["time"])
            candle = Candle(
                symbol=row["symbol"],
                start=start,
                end=start + timedelta(minutes=1),
                open=row["open"],
                high=row["high"],
                low=row["low"],
                close=row["close"],
                volume=row.get("volume", 0.0),
            )
            self._open_price.setdefault(candle.symbol, candle.open)
            self._last_price[candle.symbol] = candle.close
            if self.speed:
                await asyncio.sleep(self.speed)
            yield candle

    async def index_pct_changes(self) -> dict[str, float]:
        return dict(self._raw.get("indices", {}))

    async def snapshot_pct_changes(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for symbol, last in self._last_price.items():
            op = self._open_price.get(symbol, last)
            out[symbol] = round((last - op) / op * 100.0, 2) if op else 0.0
        return out

    @property
    def last_prices(self) -> dict[str, float]:
        return dict(self._last_price)

    async def close(self) -> None:
        return None
