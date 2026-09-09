"""Generate data/replay_sample.json -- a synthetic but documented trading day.

Produces 1-minute candles whose folded SP/CZ values reproduce the strategy
docs' IT-sector example (OFSS leads on 5M, INFY leads on 1H) plus a CZ on
TATACONSUMER. Run:  python data/generate_replay.py
"""
from __future__ import annotations

import json
from datetime import time
from pathlib import Path

# (symbol, sector, is_nifty, is_liquid)
INSTRUMENTS = [
    ("OFSS", "IT", True, False),
    ("INFY", "IT", True, False),
    ("TCS", "IT", True, False),
    ("WIPRO", "IT", True, False),
    ("HCLTECH", "IT", True, False),
    ("TATACONSUMER", "FMCG", True, False),
]

INDICES = {"NIFTY 50": 0.85, "BANK NIFTY": 0.6, "NIFTY IT": 1.8}


def minutes_for_first_candle(symbol, start, end, open_, high, low, close):
    """Emit 1-min candles spanning [start,end) so the fold gives exact OHLC."""
    rows = []
    cur_h, cur_m = start
    end_h, end_m = end
    seq = []
    while (cur_h, cur_m) < (end_h, end_m):
        seq.append((cur_h, cur_m))
        cur_m += 1
        if cur_m == 60:
            cur_m = 0
            cur_h += 1
    n = len(seq)
    mid = open_
    for i, (h, m) in enumerate(seq):
        t = f"{h:02d}:{m:02d}"
        if i == 0:
            o = hi = lo = c = open_
        elif i == 1:
            o, hi, lo, c = mid, high, mid, mid
        elif i == 2:
            o, hi, lo, c = mid, mid, low, mid
        elif i == n - 1:
            o, hi, lo, c = mid, mid, mid, close
        else:
            o, hi, lo, c = mid, mid, mid, mid
        rows.append({"symbol": symbol, "time": t, "open": o, "high": hi,
                     "low": lo, "close": c})
    return rows


# Per-stock 1H zone (09:15-10:15) chosen so 5M leader = OFSS, 1H leader = INFY.
# We approximate by setting the whole first hour as one shaped candle; the
# cumulative 5M/10M/etc. all read the same OHLC here (good enough for a demo).
ZONES = {
    #            open    high    low     close   (1H SP target)
    "OFSS":     (10520, 10630, 10410, 10500),   # close near low-ish -> lower 1H SP
    "INFY":     (1870,  1925,  1860,  1923),    # close near high -> high 1H SP
    "TCS":      (3800,  3860,  3790,  3850),
    "WIPRO":    (450,   460,   445,   456),
    "HCLTECH":  (1450,  1470,  1445,  1452),
}


def build():
    minutes = []
    for symbol, zone in ZONES.items():
        o, hi, lo, c = zone
        minutes += minutes_for_first_candle(symbol, (9, 15), (10, 15), o, hi, lo, c)
        # A breakout minute at 10:22 above the zone high (Part 3 demo).
        minutes.append({"symbol": symbol, "time": "10:22",
                        "open": hi + 5, "high": hi + 6, "low": hi + 4, "close": hi + 5})

    # TATACONSUMER: CZ demo. 1st hour H1109/L1100, 2nd hour H1107/L1101 (inside),
    # then a breakout minute above 1109 at 11:44 (Case 1).
    minutes += minutes_for_first_candle("TATACONSUMER", (9, 15), (10, 15),
                                        1105, 1109, 1100, 1106)
    minutes += minutes_for_first_candle("TATACONSUMER", (10, 15), (11, 15),
                                        1104, 1107, 1101, 1105)
    minutes.append({"symbol": "TATACONSUMER", "time": "11:44",
                    "open": 1112, "high": 1113, "low": 1111, "close": 1112})

    data = {
        "instruments": [
            {"symbol": s, "token": str(1000 + i), "sector": sec,
             "is_nifty": nifty, "is_liquid": liq}
            for i, (s, sec, nifty, liq) in enumerate(INSTRUMENTS)
        ],
        "indices": INDICES,
        "minutes": minutes,
    }
    out = Path(__file__).parent / "replay_sample.json"
    out.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"Wrote {out} with {len(minutes)} minute candles.")


if __name__ == "__main__":
    build()
