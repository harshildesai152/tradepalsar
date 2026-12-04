"""Which stocks get the 1-minute full-chain refresh.

Angel's quote limit (5000 calls/hour per account) cannot cover the full option
chain of every F&O stock every minute (~400 calls per pass). So the collector
runs in two tiers: every stock every `stock_oi_sweep_minutes`, and the
"focused" stocks every `stock_oi_focus_interval_seconds`.

A stock is focused when the Stock OI page asked for it recently (the API calls
`touch()` on every request) or when it is in STOCK_OI_FOCUS_SYMBOLS.

Pure in-process state: one Render instance, so no shared store is needed. It
resets on restart, which only means the next page request re-focuses the stock.
"""
from __future__ import annotations

import time

_last_seen: dict[str, float] = {}


def touch(symbol: str) -> None:
    """Mark `symbol` as being viewed now."""
    if symbol:
        _last_seen[symbol.upper()] = time.monotonic()


def fixed_symbols(raw: str) -> list[str]:
    return [s.strip().upper() for s in (raw or "").split(",") if s.strip()]


def active(ttl_seconds: float, max_n: int, fixed: list[str] | None = None) -> list[str]:
    """Symbols to refresh this cycle: the fixed list first, then the most
    recently viewed ones, capped at `max_n` in total."""
    now = time.monotonic()
    for sym, seen in list(_last_seen.items()):
        if now - seen > ttl_seconds:
            _last_seen.pop(sym, None)
    out: list[str] = []
    for sym in fixed or []:
        if sym not in out:
            out.append(sym)
    for sym, _ in sorted(_last_seen.items(), key=lambda kv: kv[1], reverse=True):
        if sym not in out:
            out.append(sym)
    return out[: max(0, int(max_n))]


def is_focused(symbol: str, ttl_seconds: float, max_n: int, fixed: list[str] | None = None) -> bool:
    return (symbol or "").upper() in active(ttl_seconds, max_n, fixed)


def reset() -> None:
    """Test helper."""
    _last_seen.clear()
