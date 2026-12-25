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

from datetime import date, time, timedelta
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
MARKET_CLOSE = time(15, 40)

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

# Sector Scope "1H SP Breakout Panel" display window: only events whose
# 1-minute breakout/breakdown candle closed during the 2nd 1H candle
# (after 10:15, up to and including 11:15) are listed. Display-only -- the
# breakout engine itself keeps recording events after this time.
SP_PANEL_WINDOW_START = time(10, 15)
SP_PANEL_WINDOW_END = time(11, 15)

# Consolidation Zone activation (Part 4).
CZ_START = time(11, 15)
# Last 1-min close the CZ breakout/breakdown scan considers (the 15:29-15:30
# candle). The six 1H candles end at 15:15; breaks after that still count.
CZ_SCAN_END = time(15, 30)
# Regular trading in F&O stocks ends at 15:15 (closing auction), so no later trade
# confirms that the 15:15 and 15:30 closes are complete. From these times on they are.
CZ_LAST_HOUR_SCAN = time(15, 17)
CZ_FINAL_SCAN = time(15, 32)

# The six 1H candle boundaries (start, end) used by the CZ engine.
HOUR_CANDLES: list[tuple[time, time]] = [
    (time(9, 15), time(10, 15)),   # 1st 1H  -> base / reference
    (time(10, 15), time(11, 15)),  # 2nd 1H  -> CZ check starts at 11:15
    (time(11, 15), time(12, 15)),  # 3rd 1H
    (time(12, 15), time(13, 15)),  # 4th 1H
    (time(13, 15), time(14, 15)),  # 5th 1H
    (time(14, 15), time(15, 15)),  # 6th 1H
]


# --- OI analytics bucketing -------------------------------------------------
# Index option-chain OI is sampled into fixed intraday buckets. THREE minutes is
# the storage atom: it is the resolution requested for DB storage (9:15, 9:18, ...),
# and can be folded into coarser views (15/30/60).
OI_BUCKET_MINUTES = 3

# Read-side intervals the history API will aggregate to.
OI_ALLOWED_INTERVALS: tuple[int, ...] = (3, 5, 15, 30, 60)

# Buckets in one session: 09:15 -> 15:40 inclusive of the opening bucket.
# 385 minutes / 3 = 128 intervals -> 129 bucket starts (09:15 through 15:40).
OI_BUCKETS_PER_DAY = 129


def floor_to_bucket(dt, minutes: int = OI_BUCKET_MINUTES):
    """Floor a datetime to the start of its `minutes`-wide bucket.

    Seconds/microseconds are dropped. Tz-awareness is preserved -- callers pass
    IST-aware datetimes and get IST-aware ones back.

    The single source of truth for OI bucket alignment: writers use it to stamp
    rows, the history route uses it to anchor its cache key and gap synthesis,
    and the aggregator uses it to fold 3-min rows into coarser intervals.
    For 3-min interval, 15:36 is followed by 15:40 at market close.
    """
    if minutes <= 0:
        raise ValueError(f"bucket minutes must be positive, got {minutes}")
    res = dt.replace(minute=(dt.minute // minutes) * minutes,
                      second=0, microsecond=0)
    if minutes == 3 and res.time().hour == 15 and res.time().minute == 39:
        res = res.replace(minute=40)
    return res


def to_ist(dt):
    """Attach IST correctly to a naive datetime (or convert an aware one).

    MUST be used instead of `dt.replace(tzinfo=IST)`. IST is a pytz zone, and
    pytz tzinfo objects carry a per-date offset: assigning one directly yields
    Local Mean Time (+05:53, the 1870s Bombay offset) rather than +05:30. That
    23-minute skew silently breaks any comparison against a correctly-localized
    timestamp -- bucket timestamps stop matching, so stored rows look missing.
    """
    if dt.tzinfo is not None:
        return dt.astimezone(IST)
    return IST.localize(dt) if hasattr(IST, "localize") else dt.replace(tzinfo=IST)


# NSE holidays, kept up to date by the list of the News page (services/market_calendar).
_holidays: frozenset[date] = frozenset()


def set_holidays(days) -> None:
    global _holidays
    _holidays = frozenset(days)


def holidays() -> frozenset[date]:
    return _holidays


def is_trading_day(day: date) -> bool:
    """A weekday that is not an NSE holiday."""
    return day.weekday() < 5 and day not in _holidays


def last_trading_day(day: date) -> date:
    """`day` itself when the market trades on it, else the trading day before it."""
    while not is_trading_day(day):
        day -= timedelta(days=1)
    return day


def session_day(now=None, asked: date | None = None) -> date:
    """The trading day whose data the pages show.

    Today's from the 09:15 open on. Until then -- before the open, on weekends and on
    holidays -- the last session's, so there is always a full day to look at. `asked` is
    the date a page requested: a day without trading gives the session before it."""
    from datetime import datetime

    from app.core.config import get_settings

    now = datetime.now(IST) if now is None else to_ist(now)
    if get_settings().replay_mode:      # a recorded day is stamped with today's date
        return asked or now.date()
    newest = now.date() if now.time() >= MARKET_OPEN else now.date() - timedelta(days=1)
    return last_trading_day(newest if asked is None else min(asked, newest))


def is_market_open(dt=None) -> bool:
    """True during NSE market hours (09:15 to 15:40 IST on trading days)."""
    from datetime import datetime
    if dt is None:
        dt = datetime.now(IST)
    else:
        dt = to_ist(dt)
    if not is_trading_day(dt.date()):
        return False
    return MARKET_OPEN <= dt.time() <= MARKET_CLOSE

