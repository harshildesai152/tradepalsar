"""Live price and day change of the stocks on the News page's calendar.

F&O stocks stream into the engine already: same price and same day change as Sector Scope
(against the previous close). Any other NSE share is read from the broker when a reader has
it on screen: at most one call every 10 seconds for everybody, at the lowest priority, and
none while the broker budget is low.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import date, datetime, time as clock

from app.core.timeframes import IST
from app.data.angel_pool import angel_priority

logger = logging.getLogger(__name__)

PRE_OPEN, SESSION_START, SESSION_END = clock(9, 0), clock(9, 15), clock(15, 30)
QUOTE_SECONDS, QUOTE_SECONDS_SHUT = 45, 1800
CALL_GAP = 10
CASH_SERIES = ("EQ", "BE", "BZ", "SM", "ST", "SZ")

_contracts: tuple[date, frozenset[str], dict[str, str]] | None = None   # day, F&O names, share tokens
_session_base: tuple[date, dict[str, float]] | None = None              # a past session's previous closes
_quotes: dict[str, dict] = {}
_next_call = 0.0


def forget() -> None:
    """Drop everything kept in memory (tests)."""
    global _contracts, _session_base, _next_call
    _contracts, _session_base, _next_call = None, None, 0.0
    _quotes.clear()


# --- the broker's contract list -----------------------------------------------


def _read_contracts(scrips) -> tuple[frozenset[str], dict[str, str]]:
    fno: set[str] = set()
    tokens: dict[str, str] = {}
    for s in scrips:
        segment = s.get("exch_seg")
        if segment == "NFO":
            if s.get("instrumenttype") == "FUTSTK":
                fno.add(s.get("name"))
        elif segment == "NSE":
            base, _, series = (s.get("symbol") or "").rpartition("-")
            if base and series in CASH_SERIES and (series == "EQ" or base not in tokens):
                tokens[base] = s.get("token")
    return frozenset(fno), tokens


async def _load_contracts(source) -> tuple[frozenset[str], dict[str, str]]:
    """Today's F&O names and share tokens; empty until the broker's list is loaded."""
    global _contracts
    cache = getattr(source, "_scrip_cache", None)
    if cache and (_contracts is None or _contracts[0] != cache[0]):
        # 150,000 rows: off the event loop
        _contracts = (cache[0], *await asyncio.to_thread(_read_contracts, cache[1]))
        logger.info("calendar prices: %d F&O stocks, %d NSE shares in the broker's list",
                    len(_contracts[1]), len(_contracts[2]))
    return _contracts[1:] if _contracts else (frozenset(), {})


async def fno_symbols(source) -> frozenset[str]:
    """Stocks with futures today (the exchange changes this list every few months)."""
    return (await _load_contracts(source))[0]


# --- prices ---------------------------------------------------------------------


def _session_day(orch) -> date | None:
    """The day of the newest candles: today during a session, the last one otherwise."""
    days = [orch.books[i.symbol].trading_date for i in orch.instruments[:12] if i.symbol in orch.books]
    return max((d for d in days if d), default=None)


async def _bases_of(day: date) -> dict[str, float]:
    """The exchange's previous closes of a past session (kept for 8 days by Sector Scope)."""
    global _session_base
    if _session_base is None or _session_base[0] != day:
        from app.core.config import get_settings
        from app.db.repository import get_system_setting
        from app.services.breakout_board import PREV_CLOSE_KEY

        raw = await get_system_setting(f"{PREV_CLOSE_KEY}{day.isoformat()}", "") \
            if get_settings().persistence_enabled else ""
        _session_base = (day, {k: float(v) for k, v in json.loads(raw or "{}").items() if v})
    return _session_base[1]


def in_session(orch, now: datetime) -> bool:
    """The stock market is trading: right on holidays too, when no candle of today comes in."""
    return SESSION_START <= now.time() < SESSION_END and _session_day(orch) == now.date()


def _change(price: float, base: float | None) -> float | None:
    return round((price / base - 1) * 100, 2) if base else None


async def _streamed(orch, symbols: list[str], now: datetime) -> dict[str, dict]:
    from app.api.payloads import _board_price

    day, today, out = _session_day(orch), now.date(), {}
    bases = await _bases_of(day) if day and day != today else {}
    for symbol in symbols:
        if day == today:
            price, change = _board_price(orch, symbol, today)
        else:       # before the open, on a weekend or a holiday: the last session's own change
            price, _ = orch.newest_price(symbol)
            change = _change(price, bases.get(symbol)) if price else None
        if price:
            out[symbol] = {"price": round(price, 2), "change_pct": change}
    return out


async def _from_broker(source, symbols: list[str], day: date | None, live: bool,
                       now: datetime) -> tuple[dict[str, dict], bool]:
    """-> (prices, True when some are only waiting for the next allowed call)."""
    global _next_call
    _, tokens = await _load_contracts(source)
    keep = QUOTE_SECONDS if live else QUOTE_SECONDS_SHUT
    mono = time.monotonic()
    wanted = [s for s in symbols if s in tokens and (s not in _quotes or mono - _quotes[s]["read"] > keep)]
    auction = not live and PRE_OPEN <= now.time() < SESSION_START   # prices of a session that has not begun
    waiting = bool(wanted) and mono < _next_call and not auction
    if wanted and mono >= _next_call and not auction and not await source.rest_budget_low():
        _next_call = mono + CALL_GAP
        by_token = {str(tokens[s]): s for s in wanted[:50]}
        try:
            with angel_priority(4):
                answer = await asyncio.wait_for(
                    source._market_data(mode="OHLC", exchange_tokens={"NSE": list(by_token)}), 6)
            for q in ((answer or {}).get("data") or {}).get("fetched") or []:
                symbol, price = by_token.get(str(q.get("symbolToken"))), float(q.get("ltp") or 0)
                if not symbol or price <= 0:
                    continue
                kept = _quotes.get(symbol, {})
                # `close` is the previous close only while the market is open; later it can be
                # today's. After hours the one read during the same session is used, or none.
                base, base_day = (float(q.get("close") or 0), day) if live else \
                    (kept.get("base"), kept.get("base_day"))
                _quotes[symbol] = {"price": round(price, 2), "base": base, "base_day": base_day, "read": mono}
        except Exception as exc:
            logger.warning("calendar prices: no broker quote (%s)", type(exc).__name__)

    out = {}
    for symbol in symbols:
        q = _quotes.get(symbol)
        if q:
            change = _change(q["price"], q["base"]) if q["base_day"] == day else None
            # NSE's widest band for these stocks is 20%: more means a split or bonus lies between
            out[symbol] = {"price": q["price"],
                           "change_pct": change if change is not None and abs(change) <= 21 else None}
    return out, waiting


async def prices_for(orch, source, symbols: list[str], broker: bool = True) -> tuple[dict[str, dict], bool]:
    """-> ({symbol: {price, change_pct}}, ask again soon for the rest?).

    A symbol we know nothing about is left out."""
    now = datetime.now(IST)
    streamed = {i.symbol for i in orch.instruments}
    out = await _streamed(orch, [s for s in symbols if s in streamed], now)
    rest, waiting = [s for s in symbols if s not in out], False
    if broker and rest and hasattr(source, "_market_data"):
        more, waiting = await _from_broker(source, rest, _session_day(orch), in_session(orch, now), now)
        out.update(more)
    return out, waiting
