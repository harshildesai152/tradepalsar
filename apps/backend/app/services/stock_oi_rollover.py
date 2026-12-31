"""Make sure every F&O stock has a previous-close OI for its NEXT session.

Why (Dec 29 2026, an expiry day): "OI change" on the Stock OI / Sectorial OI pages is
measured against the previous close of the SAME expiry (stock_oi_calc.resolve_baseline).
The closing pass stores the chain that was traded that day, so after an expiry it is the
close of a dead series: the next morning no stock had a usable base, every change started
at 0 % from the first snapshot and the page said "prev close n/a" for the whole session.
NSE's bhavcopy normally repairs this at ~18:00, but NSE refuses our server (HTTP 403).

So, once a session is over, the chain each stock trades NEXT session is compared with the
stored close; stocks without a close of that expiry (all of them after an expiry, a few
when a quote batch failed in the closing pass) are read once more from Angel. OI does not
change between the close and the next open, so the reading is that session's closing OI.

Nothing is estimated: a stock whose chain comes back incomplete is not stored (and tried
again), and the page keeps saying that its previous close is not available.

Strikes (Dec 31 2026): the contract file of a day lists the strikes of that morning. Strikes
the exchange adds during the session (CUPID fell 23 % on its first F&O day) are not in our
closing pass, and the next day their whole OI looked like a build-up: CUPID opened with PUT OI
+122 % and lifted FMCG to the top of the sectors. `complete_close_strikes` adds them to the
stored close, from what those contracts opened with.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, time

from app.core.timeframes import IST, is_trading_day
from app.engine.stock_oi_calc import SESSION_CLOSE, previous_session

logger = logging.getLogger(__name__)

SETTLED = time(16, 5)    # the exchange's final OI is out (the closing pass reads from 16:00)
PRE_OPEN = time(9, 0)    # orders are accepted from here on: too late to read yesterday's close


def readable_close(now: datetime) -> date | None:
    """The session whose closing OI the quotes still show at `now` (IST), else None."""
    today, t = now.date(), now.time()
    if not is_trading_day(today):
        return previous_session(today)
    if t >= SETTLED:
        return today
    return previous_session(today) if t < PRE_OPEN else None


def stocks_without_close(chains: dict[str, dict], stored: dict[str, date | None]) -> set[str]:
    """Stocks whose stored close is missing or belongs to another expiry than `chains`."""
    out = set()
    for sym, chain in chains.items():
        try:
            expiry = datetime.strptime(str(chain.get("expiry", "")).upper(), "%d%b%Y").date()
        except ValueError:
            continue
        if stored.get(sym) != expiry:
            out.add(sym)
    return out


async def store_missing_closes(source, now: datetime | None = None) -> dict:
    """Store the missing closes of the last finished session. Cheap when none is missing.

    Returns {"day", "missing", "saved"}; day is None while a session is running.
    """
    from app.core.config import get_settings
    from app.db import repository as repo

    now = now or datetime.now(IST)
    day = readable_close(now)
    if day is None or not hasattr(source, "next_expiry_stock_chains"):
        return {"day": None, "missing": 0, "saved": 0}
    chains = await source.next_expiry_stock_chains(day)
    missing = stocks_without_close(chains, await repo.stock_oi_baseline_expiries(day))
    if not missing:
        return {"day": day, "missing": 0, "saved": 0}
    close = datetime.combine(day, SESSION_CLOSE)
    bucket = IST.localize(close) if hasattr(IST, "localize") else close.replace(tzinfo=IST)
    saved = 0

    async def _on_chunk(kept: dict, _dropped: list) -> None:
        nonlocal saved
        # A slow pass must not run into the next session's trading.
        if kept and readable_close(datetime.now(IST)) == day:
            rows = {s: {**r, "bucket": bucket, "source": "angel_close"} for s, r in kept.items()}
            saved += await repo.save_stock_option_oi_baseline(rows, trade_date=day)

    await source.fetch_stock_option_oi(
        symbols=missing, chains={s: chains[s] for s in missing}, with_prices=False, strikes_around=0,
        on_chunk=_on_chunk, chunk_size=max(1, get_settings().stock_oi_save_chunk),
    )
    logger.info(
        "stock-OI: closing OI of %s stored for %d of %d stocks that had none for their next expiry",
        day, saved, len(missing),
    )
    return {"day": day, "missing": len(missing), "saved": saved}


_strikes_done: tuple | None = None     # (day, number of the contract file) with nothing left to add


async def complete_close_strikes(source, now: datetime | None = None) -> int:
    """During a session: add to each stock's previous close the strikes of today's chain it
    does not have, with the OI they opened with. Returns the stocks still incomplete."""
    global _strikes_done
    from app.db import repository as repo
    from app.services.stock_oi_ingest import parse_strikes, strike_key

    now = (now or datetime.now(IST)).astimezone(IST)
    if not hasattr(source, "stock_option_open_oi"):
        return 0
    no, chains = await source.stock_option_chains()
    if _strikes_done == (now.date(), no):
        return 0
    close_day = previous_session(now.date())
    closes = await repo.load_stock_option_oi_baselines(before=now.date())
    todo: dict[str, list[dict]] = {}
    for sym, chain in chains.items():
        base = closes.get(sym)
        if (not base or base["trade_date"] != close_day
                or stocks_without_close({sym: chain}, {sym: base["expiry"]})):
            continue        # no close of this expiry at all: store_missing_closes
        known = parse_strikes(base["strikes"])
        if lacking := [r for r in chain.get("rows") or [] if strike_key(r["strike"]) not in known]:
            todo[sym] = lacking
    left = 0
    for sym, rows in todo.items():
        try:
            oi = await source.stock_option_open_oi(sym, [str(r["token"]) for r in rows], now)
        except Exception as exc:
            logger.warning("stock-OI: opening OI of the added strikes of %s not read: %r", sym, exc)
            left += 1
            continue
        add: dict[str, list] = {}
        for r in rows:
            add.setdefault(strike_key(r["strike"]), [None, None])[0 if r["type"] == "CE" else 1] = oi.get(str(r["token"]))
        whole = {k: v for k, v in add.items() if None not in v}
        left += len(whole) < len(add)
        if whole:
            await repo.add_close_strikes(sym, close_day, whole)
            call, put = (sum(v[i] for v in whole.values()) for i in (0, 1))
            if call or put:
                logger.info("stock-OI: previous close of %s: %d strikes added, call OI +%.0f, put OI +%.0f",
                            sym, len(whole), call, put)
    if todo:
        logger.info("stock-OI: strikes missing in the previous close: %d stocks, %d still incomplete", len(todo), left)
    if not left:
        _strikes_done = (now.date(), no)
    return left
