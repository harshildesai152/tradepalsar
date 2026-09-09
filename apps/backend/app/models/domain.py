"""Core domain types shared across the engine.

These are plain pydantic models (not DB rows) representing the live, in-memory
state the engine works on. Persistence models live in models/db.py.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class MarketDirection(str, Enum):
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"


class StockCategory(str, Enum):
    """Display category for the Overall Top-30 tabs (Part 2.7)."""
    NIFTY = "NIFTY"
    NON_NIFTY = "NON_NIFTY"
    NON_NIFTY_LIQUID = "NON_NIFTY_LIQUID"


class CZSignal(str, Enum):
    """Consolidation Zone signal (Part 4 / 4B)."""
    FORMATION = "FORMATION"   # blue  -- CZ formed/continues (both directions)
    BREAKOUT = "BREAKOUT"     # green -- bullish: price closed ABOVE base high
    BREAKDOWN = "BREAKDOWN"   # red   -- bearish: price closed BELOW base low


class CZStatus(str, Enum):
    FORMING = "FORMING"
    ACTIVE = "ACTIVE"
    BREAKOUT = "BREAKOUT"
    BREAKDOWN = "BREAKDOWN"
    EXPIRED = "EXPIRED"


class Candle(BaseModel):
    """A single OHLC candle for one symbol over one interval."""
    symbol: str
    start: datetime
    end: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0

    def merge(self, other: "Candle") -> "Candle":
        """Fold a later (sub-)candle into this one to extend the interval."""
        return Candle(
            symbol=self.symbol,
            start=self.start,
            end=other.end,
            open=self.open,
            high=max(self.high, other.high),
            low=min(self.low, other.low),
            close=other.close,
            volume=self.volume + other.volume,
        )


class Instrument(BaseModel):
    """An F&O-eligible tradable, mapped to a sector and index membership."""
    symbol: str
    token: str                      # Angel One NSE equity (cash) token
    fut_token: str = ""             # nearest-expiry futures token (for OI)
    name: str = ""
    sector: str
    is_nifty: bool = False          # member of NIFTY 50
    is_liquid: bool = False         # non-nifty liquid (Part 2.7 tab)
    is_fo: bool = True


class StockSP(BaseModel):
    """Per-stock SP values across all timeframes for the current session."""
    symbol: str
    sector: str
    category: StockCategory = StockCategory.NON_NIFTY
    sp: dict[str, float] = Field(default_factory=dict)   # {"5M": 97.0, "1H": 71.0, ...}
    bias: str = "bullish"                                 # fixed 1st-5M bias: "bullish"|"bearish"
    pct_change: float = 0.0                               # day % change (for Sector Scope)
    last_price: float = 0.0
    rank: int | None = None                              # current sector rank
