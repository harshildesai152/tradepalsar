"""Strike-level OI change comparison for one index + expiry (debug aid).

Prints ATM +/- N strikes with our previous-day close OI (getOIData daily
candle), current OI (getMarketData FULL) and our change, plus an empty column
to fill in from Sensibull / the NSE option chain. The live app now prefers the
exchange's own OI change % from the WS feed; compare its per-strike change
(the /api/oi/index/<slug> `strikes[*].call_oi_change`) against this table.

Makes ~2 Angel REST calls per contract on the general pool: run it once, not
in a loop, and preferably during market hours.

USAGE
    python -m scripts.oi_change_compare "NIFTY 50" 08DEC2026
    python -m scripts.oi_change_compare "NIFTY 50" 08DEC2026 --around 10
"""
from __future__ import annotations

import argparse
import asyncio

from app.data.angel_one import AngelOneDataSource


def _fmt(v: float) -> str:
    return f"{v:>14,.0f}"


async def main(index: str, expiry: str, around: int) -> None:
    src = AngelOneDataSource()
    chain = await src.fetch_option_chain_multi(index, [expiry], strikes_around=around)
    rows = chain.get("strikes_by_expiry", {}).get(expiry) or []
    if not rows:
        raise SystemExit(f"No chain for {index} {expiry}")
    prev = await src.prev_day_oi(index, expiry)
    day = src.prev_oi_date.get(f"{index}:{expiry}")
    print(f"{index} {expiry}  spot {chain.get('spot')}  prev close day {day}")
    print(f"{'Strike':>9} {'Type':>4} {'Our Prev OI':>14} {'Current OI':>14} {'Our Change':>14}  Sensibull change")
    tot = {"CE": [0.0, 0.0], "PE": [0.0, 0.0]}
    for r in sorted(rows, key=lambda r: r["strike"]):
        p = prev.get(float(r["strike"]), {})
        for typ, side in (("CE", "call"), ("PE", "put")):
            cur = float(r.get(f"{side}_oi", 0) or 0)
            before = float(p.get(f"{side}_oi", 0.0))
            tot[typ][0] += before
            tot[typ][1] += cur
            print(f"{r['strike']:>9.0f} {typ:>4} {_fmt(before)} {_fmt(cur)} {_fmt(cur - before)}  ______")
    for typ, (before, cur) in tot.items():
        print(f"{typ} shown strikes: prev {before:,.0f}  current {cur:,.0f}  net {cur - before:,.0f}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("index")
    ap.add_argument("expiry")
    ap.add_argument("--around", type=int, default=10)
    a = ap.parse_args()
    asyncio.run(main(a.index, a.expiry, a.around))
