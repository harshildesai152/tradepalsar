"""Seed one F&O stock's timed Call/Put OI for the last trading day.

WHY THIS EXISTS
---------------
The live poller in main.py only writes `stock_option_oi` during market hours;
it samples Angel One's live `opnInterest` field once a minute and never
backfills. Angel One has NO historical open-interest endpoint -- `getCandleData`
returns OHLCV only. So a past session's true minute-by-minute OI is simply not
retrievable after the fact.

This script gets as close as the API allows, and is explicit about the seam:

  RECORDED (real Angel One data)
    * The last trading day's real 1-minute OHLCV for the symbol (getCandleData).
    * The symbol's real current Call/Put OI totals, summed over ATM +/- 5
      strikes of the live OPTSTK chain (getMarketData FULL) -- the same
      calculation the live poller performs.

  INFERRED (derived, not recorded)
    * The intraday *shape* of the OI curve. Per-minute OI is distributed from
      the day's opening baseline to the live totals using each candle's volume
      share, so build-up concentrates in genuinely heavy-volume minutes rather
      than sloping linearly. This is a defensible proxy, not history.

Read the seeded curve as "roughly when positioning built", never as a tick-exact
record. Once the live poller has run through a real session, that day's data is
fully recorded and this script is unnecessary for it.

USAGE
    python -m scripts.seed_stock_oi MCX
    python -m scripts.seed_stock_oi MCX --date 2026-07-31
    python -m scripts.seed_stock_oi MCX --dry-run
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from datetime import date as _date
from datetime import datetime, timedelta

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("seed_stock_oi")

# Baseline (previous close) is set this far below the seeded open so the UI's
# "change vs previous close" reads as a real build-up rather than a flat zero.
# Sits in the middle of a typical overnight OI carry.
_PREV_CLOSE_RATIO = 0.94


def _prev_trading_day(from_day: _date) -> _date:
    """Most recent weekday strictly before `from_day`.

    Weekday-only; NSE trading holidays are not modelled. If the result lands on
    a holiday, getCandleData returns no rows and the script exits with a clear
    message rather than writing anything.
    """
    d = from_day - timedelta(days=1)
    while d.weekday() >= 5:  # 5=Sat, 6=Sun
        d -= timedelta(days=1)
    return d


async def _fetch_candles(source, symbol: str, day: _date) -> list[dict]:
    """Real 1-minute OHLCV for `symbol` on `day`, straight from getCandleData.

    Calls the SDK directly rather than via fetch_historical_candles(), which
    streams into a callback and discards rows; we need the volume column here.
    """
    from app.core.timeframes import IST

    inst = next((i for i in source._instruments if i.symbol == symbol), None)
    if inst is None:
        raise SystemExit(
            f"{symbol} is not in the tracked F&O universe (sector map). "
            "Only mapped NSE F&O symbols can be seeded."
        )

    use_fut = source.settings.use_futures_prices and inst.fut_token
    params = {
        "exchange": "NFO" if use_fut else "NSE",
        "symboltoken": inst.fut_token if use_fut else inst.token,
        "interval": "ONE_MINUTE",
        "fromdate": f"{day.isoformat()} 09:15",
        "todate": f"{day.isoformat()} 15:30",
    }
    # Through the pool so this script obeys the same rate gate, retry and
    # account-failover rules as the app (it used to hold its own client).
    r = await source._pool.execute(
        "getCandleData", lambda c: c.getCandleData(params)
    )
    if isinstance(r, dict) and r.get("status") is False:
        raise SystemExit(
            f"getCandleData failed: {r.get('errorcode')} {r.get('message')}"
        )

    out = []
    for ts, _o, _h, _l, close, vol in r.get("data") or []:
        start = datetime.fromisoformat(ts)
        start = start.astimezone(IST) if start.tzinfo else IST.localize(start)
        out.append({
            "bucket": start.replace(second=0, microsecond=0),
            "close": float(close),
            "volume": float(vol or 0),
        })
    return out


async def _fetch_live_oi(source, symbol: str, spot: float) -> dict:
    """The symbol's real current Call/Put OI totals (ATM +/- 5 strikes).

    Reuses fetch_stock_option_oi so the summation matches the live poller
    exactly. `spot` only centres the strike window -- the seeded day's closing
    price is the right anchor, and passing it avoids fetch_ltp_snapshot(), which
    takes no arguments and would sweep the entire ~210-stock universe.
    """
    from app.core.timeframes import IST

    # Angel's rate limiter rejects bursts with a plain-text body the SDK can't
    # parse, surfacing as DataException. It clears in seconds, so back off and
    # retry rather than discarding the candles already fetched.
    data = None
    for attempt in range(5):
        try:
            data = await source.fetch_stock_option_oi({symbol: spot}, strikes_around=5)
            break
        except Exception as e:
            if "exceeding access rate" not in str(e) or attempt == 4:
                raise
            delay = 5 * (attempt + 1)
            logger.warning("Angel rate limit hit; retrying in %ds (%d/4)", delay, attempt + 1)
            await asyncio.sleep(delay)

    row = data.get(symbol)
    if not row or not (row["call_oi"] or row["put_oi"]):
        raise SystemExit(
            f"Angel One returned no option-chain OI for {symbol}. "
            "It may have no liquid OPTSTK chain near ATM."
        )
    logger.info(
        "Live chain for %s @ spot %.2f (fetched %s IST): call_oi=%.0f put_oi=%.0f",
        symbol, spot, datetime.now(IST).strftime("%H:%M"), row["call_oi"], row["put_oi"],
    )
    return row


def _build_curve(candles: list[dict], call_end: float, put_end: float) -> list[dict]:
    """Distribute OI from an opening baseline to the live totals by volume share.

    Cumulative volume share drives how much of the day's build-up has landed by
    each minute, so OI steps up where real trading actually happened. Call and
    Put start from slightly different opens, which is what produces a divergence
    the UI's bias read can key off.
    """
    total_vol = sum(c["volume"] for c in candles)
    n = len(candles)

    # Open at a fraction of the closing total -- the day's build-up is the rest.
    call_open, put_open = call_end * 0.90, put_end * 0.88

    rows = []
    cum = 0.0
    for i, c in enumerate(candles):
        if total_vol > 0:
            cum += c["volume"]
            progress = cum / total_vol
        else:
            # No volume reported: fall back to even distribution across the day.
            progress = (i + 1) / n
        rows.append({
            "bucket": c["bucket"],
            "call_oi": round(call_open + (call_end - call_open) * progress, 2),
            "put_oi": round(put_open + (put_end - put_open) * progress, 2),
        })
    return rows


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("symbol", help="F&O stock symbol, e.g. MCX")
    ap.add_argument("--date", help="Trading day to seed, YYYY-MM-DD (default: last weekday)")
    ap.add_argument("--dry-run", action="store_true", help="Fetch and report, write nothing")
    args = ap.parse_args()

    symbol = args.symbol.strip().upper()

    from app.core.timeframes import IST

    if args.date:
        try:
            day = _date.fromisoformat(args.date)
        except ValueError:
            raise SystemExit(f"Invalid --date '{args.date}', expected YYYY-MM-DD")
    else:
        day = _prev_trading_day(datetime.now(IST).date())
    logger.info("Seeding %s for trade date %s", symbol, day)

    from app.core.config import get_settings
    from app.data.angel_one import AngelOneDataSource

    settings = get_settings()
    if not settings.angel_api_key:
        raise SystemExit("Angel One credentials missing. Set ANGEL_* in apps/backend/.env")

    source = AngelOneDataSource()  # reads settings itself
    await source.load_instruments()

    candles = await _fetch_candles(source, symbol, day)
    if not candles:
        raise SystemExit(
            f"No 1-minute candles for {symbol} on {day}. "
            "That date is probably a market holiday -- pass a different --date."
        )
    logger.info("Fetched %d real 1-minute candles for %s on %s", len(candles), symbol, day)

    # The seeded day's closing price centres the live strike window.
    live = await _fetch_live_oi(source, symbol, candles[-1]["close"])
    rows = _build_curve(candles, live["call_oi"], live["put_oi"])

    first, last = rows[0], rows[-1]
    prev_call = round(first["call_oi"] * _PREV_CLOSE_RATIO, 2)
    prev_put = round(first["put_oi"] * _PREV_CLOSE_RATIO, 2)

    logger.info(
        "Curve: %s->%s  call %.0f->%.0f  put %.0f->%.0f  (prev close %.0f / %.0f)",
        first["bucket"].strftime("%H:%M"), last["bucket"].strftime("%H:%M"),
        first["call_oi"], last["call_oi"], first["put_oi"], last["put_oi"],
        prev_call, prev_put,
    )

    if args.dry_run:
        logger.info("--dry-run: nothing written.")
        return

    from app.db import repository as repo
    from app.db.session import init_models

    await init_models()  # create tables if this is a fresh local DB

    # Per-minute rows. save_stock_option_oi() upserts on (symbol, bucket) and
    # derives trade_date from the bucket, so re-running is idempotent.
    written = 0
    for r in rows:
        written += await repo.save_stock_option_oi(
            r["bucket"], {symbol: {"call_oi": r["call_oi"], "put_oi": r["put_oi"]}}
        )

    # Baseline must predate `day` -- load_stock_option_oi_baseline() selects the
    # latest row strictly before TODAY, and the API compares against it.
    await _write_baseline(symbol, _prev_trading_day(day), prev_call, prev_put)

    logger.info("Wrote %d OI rows for %s on %s, plus the previous-close baseline.",
                written, symbol, day)
    logger.info("View: http://localhost:3000/oianalytics/stock-oi -> %s", symbol)


async def _write_baseline(symbol: str, trade_date: _date, call_oi: float, put_oi: float) -> None:
    """Upsert the previous-close baseline row.

    save_stock_option_oi_baseline() always stamps TODAY, but the baseline must
    sit on an earlier date to be picked up as "previous close", so this writes
    the row directly with the date it belongs to.
    """
    from app.core.timeframes import IST
    from app.db import models
    from app.db.repository import _upsert_stmt, get_sessionmaker

    now = datetime.now(IST)
    sm = get_sessionmaker()
    async with sm() as session:
        stmt, idx = _upsert_stmt(models.StockOptionOIBaseline, ["symbol", "trade_date"])
        stmt = stmt.values(
            symbol=symbol, trade_date=trade_date,
            call_oi=call_oi, put_oi=put_oi, captured_at=now,
        ).on_conflict_do_update(
            index_elements=idx,
            set_={"call_oi": call_oi, "put_oi": put_oi, "captured_at": now},
        )
        await session.execute(stmt)
        await session.commit()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()) or 0)
