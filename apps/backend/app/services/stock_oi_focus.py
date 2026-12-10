"""Which stocks get the 1-minute full-chain refresh.

Angel's quote limit (5000 calls/hour per account) cannot cover the full option
chain of every F&O stock every minute (~400 calls per pass). So the collector
runs in two tiers: every stock every `stock_oi_sweep_minutes`, and the
"focused" stocks every `stock_oi_focus_interval_seconds`.

A stock is focused when the Stock OI page asked for it recently (the API calls
`touch()` on every request) or when it is in STOCK_OI_FOCUS_SYMBOLS.

Sticky day focus (Dec 10 2026 fix): focus used to lapse `ttl` seconds after the
last page request. A phone in a pocket (the page stops polling while hidden),
a second tab, or a server restart then stopped the 1-minute collection, and the
Stock OI charts were cut for every minute nobody was watching (RELIANCE had
rows only 10:21-10:31 and 12:03-12:47 that day). With `sticky_day` set, a
stock viewed today stays focused until the end of that IST day (still capped
at `max_n`, most recent first). `restore()` re-seeds it after a restart from
the collection ledger.

Pure in-process state: one Render instance, so no shared store is needed.
"""
from __future__ import annotations

import time
from datetime import date

# symbol -> (monotonic time last seen, IST day it was seen on)
_last_seen: dict[str, tuple[float, date | None]] = {}


def touch(symbol: str, day: date | None = None) -> None:
    """Mark `symbol` as being viewed now (on IST `day`)."""
    if symbol:
        _last_seen[symbol.upper()] = (time.monotonic(), day)


def restore(symbols: list[str], day: date) -> None:
    """Re-focus stocks that were being collected earlier today (after a restart).

    `symbols` are oldest first; each keeps its order of recency. A symbol that
    was touched since the restart keeps its newer timestamp.
    """
    base = time.monotonic() - len(symbols) - 1
    for i, sym in enumerate(symbols):
        sym = (sym or "").upper()
        if sym and sym not in _last_seen:
            _last_seen[sym] = (base + i, day)


def fixed_symbols(raw: str) -> list[str]:
    return [s.strip().upper() for s in (raw or "").split(",") if s.strip()]


def active(
    ttl_seconds: float,
    max_n: int,
    fixed: list[str] | None = None,
    sticky_day: date | None = None,
) -> list[str]:
    """Symbols to refresh this cycle: the fixed list first, then the most
    recently viewed ones, capped at `max_n` in total.

    `sticky_day`: a symbol seen on that day never expires by ttl (it is
    dropped once the day changes); None = plain ttl expiry.
    """
    now = time.monotonic()
    for sym, (seen, day) in list(_last_seen.items()):
        if sticky_day is not None and day == sticky_day:
            continue
        if sticky_day is not None and day is not None and day != sticky_day:
            _last_seen.pop(sym, None)
            continue
        if now - seen > ttl_seconds:
            _last_seen.pop(sym, None)
    out: list[str] = []
    for sym in fixed or []:
        if sym not in out:
            out.append(sym)
    for sym, _ in sorted(_last_seen.items(), key=lambda kv: kv[1][0], reverse=True):
        if sym not in out:
            out.append(sym)
    return out[: max(0, int(max_n))]


def is_focused(
    symbol: str,
    ttl_seconds: float,
    max_n: int,
    fixed: list[str] | None = None,
    sticky_day: date | None = None,
) -> bool:
    return (symbol or "").upper() in active(ttl_seconds, max_n, fixed, sticky_day)


def reset() -> None:
    """Test helper."""
    _last_seen.clear()
