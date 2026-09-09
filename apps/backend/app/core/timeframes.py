"""Timeframe definitions and the strategy's fixed intraday schedule (IST).

All timings come directly from the strategy docs (Parts 1-4):
  - 5M rank set at 09:20, locked until 1H close.
  - 10M/15M/30M observed at 09:25 / 09:30 / 09:45 (no rank change).
  - 1H final rank at 10:15.
  - Breakout filter active 10:15 -> 11:00 only.
  - Consolidation Zone calculation starts at 11:15.
  - Six 1H candles span 09:15 -> 15:15.
"""
from __future__ import annotations

from datetime import time
from enum import Enum

import pytz

IST = pytz.timezone("Asia/Kolkata")


class Timeframe(str, Enum):
    M5 = "5M"
    M10 = "10M"
    M15 = "15M"
    M30 = "30M"
    H1 = "1H"


# Minutes per timeframe, used by the aggregator.
TIMEFRAME_MINUTES: dict[Timeframe, int] = {
    Timeframe.M5: 5,
    Timeframe.M10: 10,
    Timeframe.M15: 15,
    Timeframe.M30: 30,
    Timeframe.H1: 60,
}

# Market session.
MARKET_OPEN = time(9, 15)
MARKET_CLOSE = time(15, 30)

# Each "first" timeframe candle starts at market open (09:15) and closes after N minutes.
# These are the snapshot moments the docs describe.
SP_SNAPSHOTS: dict[Timeframe, time] = {
    Timeframe.M5: time(9, 20),
    Timeframe.M10: time(9, 25),
    Timeframe.M15: time(9, 30),
    Timeframe.M30: time(9, 45),
    Timeframe.H1: time(10, 15),
}

# Ranking is set on 5M and finalised on 1H (Part 2, Rules 1 & 2).
INITIAL_RANK_TF = Timeframe.M5
FINAL_RANK_TF = Timeframe.H1

# Breakout filter window (Part 3).
BREAKOUT_WINDOW_START = time(10, 15)
BREAKOUT_WINDOW_END = time(11, 0)

# Consolidation Zone activation (Part 4).
CZ_START = time(11, 15)

# The six 1H candle boundaries (start, end) used by the CZ engine.
HOUR_CANDLES: list[tuple[time, time]] = [
    (time(9, 15), time(10, 15)),   # 1st 1H  -> base / reference
    (time(10, 15), time(11, 15)),  # 2nd 1H  -> CZ check starts at 11:15
    (time(11, 15), time(12, 15)),  # 3rd 1H
    (time(12, 15), time(13, 15)),  # 4th 1H
    (time(13, 15), time(14, 15)),  # 5th 1H
    (time(14, 15), time(15, 15)),  # 6th 1H
]
