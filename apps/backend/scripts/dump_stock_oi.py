"""Dump one stock's raw option chain from Angel and total it -- the OI debug tool.

Prints, for the nearest expiry: strike, CE OI, PE OI, CE/PE LTP and the lot
size, then the totals in SHARES next to the same numbers converted the old
(broken) way, so the inflation is visible line by line. Compare the totals with
Sensibull's option chain for the same expiry and minute.

USAGE (from apps/backend, with the Angel credentials in .env)
    python -m scripts.dump_stock_oi TCS
    python -m scripts.dump_stock_oi TCS RELIANCE HDFCBANK INFY --csv out.csv

Pass --sensibull CALL PUT (in shares, e.g. 12300000 7488000) for one symbol
to print the % difference; the acceptance bar is 1 %.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import sys

from dotenv import load_dotenv


def _fmt(v: float) -> str:
    a = abs(v)
    if a >= 1e7:
        return f"{v / 1e7:.2f} Cr"
    if a >= 1e5:
        return f"{v / 1e5:.2f} L"
    return f"{v:,.0f}"


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("symbols", nargs="+")
    ap.add_argument("--csv")
    ap.add_argument("--sensibull", nargs=2, type=float, metavar=("CALL", "PUT"))
    args = ap.parse_args()

    load_dotenv(".env")
    from app.data.angel_one import AngelOneDataSource
    from app.services.stock_oi_ingest import aggregate_quotes

    ds = AngelOneDataSource()
    await ds.load_instruments()
    await ds._ensure_stock_option_index()
    out_rows = []
    for sym in (s.upper() for s in args.symbols):
        chain = ds._stk_opt_chains.get(sym)
        if not chain:
            print(f"{sym}: no OPTSTK chain in the scrip master")
            continue
        meta = {str(r["token"]): {"symbol": sym, "strike": r["strike"], "type": r["type"], "lot": r["lot"]}
                for r in chain["rows"]}
        toks, quotes = list(meta), []
        for i in range(0, len(toks), 50):
            md = await ds._market_data(mode="FULL", exchange_tokens={"NFO": toks[i:i + 50]})
            quotes += ((md or {}).get("data") or {}).get("fetched") or []
        agg = aggregate_quotes(meta, quotes)[sym]
        lot = chain["rows"][0]["lot"]
        print(f"\n{sym}  expiry {chain['expiry']}  lot {lot}  tokens {agg['received']}/{agg['expected']}")
        print(f"{'strike':>10} {'CE OI':>14} {'PE OI':>14} {'CE LTP':>9} {'PE LTP':>9}")
        old_c = old_p = 0.0
        for k in sorted(agg["strikes"], key=float):
            ce, pe, cl, pl = agg["strikes"][k]
            old_c += ce * lot * cl
            old_p += pe * lot * pl
            print(f"{k:>10} {ce:>14,.0f} {pe:>14,.0f} {cl:>9.2f} {pl:>9.2f}")
            out_rows.append([sym, chain["expiry"], k, ce, pe, cl, pl, lot])
        c, p = agg["call_oi"], agg["put_oi"]
        print(f"TOTAL (shares)   Call {_fmt(c)}   Put {_fmt(p)}   PCR {p / c:.2f}" if c else "no call OI")
        print(f"OLD page value   Call {_fmt(old_c)}   Put {_fmt(old_p)}   (= OI x lot x premium, ₹)")
        if args.sensibull and len(args.symbols) == 1:
            sc, sp = args.sensibull
            print(f"vs Sensibull     Call {(c / sc - 1) * 100:+.2f}%   Put {(p / sp - 1) * 100:+.2f}%   "
                  f"PCR ours {p / c:.3f} vs {sp / sc:.3f}")
    if args.csv:
        with open(args.csv, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["symbol", "expiry", "strike", "ce_oi", "pe_oi", "ce_ltp", "pe_ltp", "lot"])
            w.writerows(out_rows)
        print(f"\nwrote {args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
