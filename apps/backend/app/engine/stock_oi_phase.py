"""Phase of a stock's option OI: what the price and each side's OI did TOGETHER.

    CALL BUILD-UP : price up   & Call OI up      CALL UNWINDING : price down & Call OI down
    PUT BUILD-UP  : price down & Put OI up       PUT UNWINDING  : price up   & Put OI down

A move counts only when it is at least `pricePct` % of the price / `oiPct` % of that side's
OI. When a Call and a Put phase fit at once, the larger relative OI move wins if it is
`dominance` times the other one; else the stretch is NEUTRAL, like one where nothing moved.
The price is the FUTURES price, or the stock's own where a reading has no futures price.

Measured over blocks of PHASE_MINUTES from 09:15. From one minute to the next the price and
the OI hardly move: one-minute phases left 94 % of RELIANCE's 30 Dec 2026 session neutral.
The block length does not depend on how often a stock is read (1 minute while its page is
open, ~5 minutes otherwise), so the phases of all stocks can be compared.

Pure functions over the rows of `stock_option_oi` (bucket, call_oi, put_oi, spot, fut).
"""
from __future__ import annotations

from app.engine.stock_oi_calc import IST, SESSION_CLOSE, SESSION_OPEN

PHASE_MINUTES = 15
PHASE_CONFIG = {"pricePct": 0.03, "oiPct": 0.1, "dominance": 1.5}
PHASES = ("CALL_BU", "CALL_UW", "PUT_BU", "PUT_UW", "NEUTRAL")

_OPEN = SESSION_OPEN.hour * 60 + SESSION_OPEN.minute
_CLOSE = SESSION_CLOSE.hour * 60 + SESSION_CLOSE.minute


def _minute(row: dict) -> int:
    t = row["bucket"].astimezone(IST)
    return t.hour * 60 + t.minute


def _hhmm(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def _pct(a, b) -> float | None:
    return (b - a) / a * 100 if a and b is not None and a > 0 else None


def classify(start: dict, end: dict, cfg: dict) -> dict:
    """{phase, price, call, put}: the phase from `start` to `end` and the % changes behind it.

    Both are {call_oi, put_oi, spot, fut}; a missing price is None or 0 and makes it NEUTRAL.
    """
    key = "fut" if start.get("fut") and end.get("fut") else "spot"
    price = _pct(start.get(key), end.get(key) or None)
    call, put = _pct(start.get("call_oi"), end.get("call_oi")), _pct(start.get("put_oi"), end.get("put_oi"))

    def way(v: float | None, least: float) -> int:
        return 0 if v is None or abs(v) < least else (1 if v > 0 else -1)

    p, c, u = way(price, cfg["pricePct"]), way(call, cfg["oiPct"]), way(put, cfg["oiPct"])
    hits = []
    if p and p == c:
        hits.append((abs(call), "CALL_BU" if p > 0 else "CALL_UW"))
    if p and p == -u:
        hits.append((abs(put), "PUT_BU" if p < 0 else "PUT_UW"))
    hits.sort(reverse=True)
    clear = len(hits) == 1 or (len(hits) == 2 and hits[0][0] >= hits[1][0] * cfg["dominance"])
    rounded = {k: None if v is None else round(v, 2) for k, v in (("price", price), ("call", call), ("put", put))}
    return {"phase": hits[0][1] if clear else "NEUTRAL", **rounded}


def phase_blocks(rows: list[dict], minutes: int = PHASE_MINUTES, cfg: dict | None = None) -> list[dict]:
    """The day in blocks of `minutes`: [{from, to, phase, price, call, put, running}], oldest first.

    A block runs from the newest reading at its start to the newest one at its end. After a
    stop of the feed it starts at the first reading that came back; a block without two
    readings is left out, never guessed. The last one is `running` until its end is reached.
    """
    cfg = cfg or PHASE_CONFIG
    rows = sorted((r for r in rows if _OPEN <= _minute(r) <= _CLOSE), key=_minute)
    if len(rows) < 2:
        return []
    newest = _minute(rows[-1])
    out = []
    for a in range(_OPEN, min(newest, _CLOSE - 1) + 1, minutes):
        b = min(a + minutes, _CLOSE)
        inside = [r for r in rows if a < _minute(r) <= b]
        before = [r for r in rows if a - minutes < _minute(r) <= a]
        start = before[-1] if before else (inside[0] if inside else None)
        if not inside or start is inside[-1]:
            continue
        end = inside[-1]
        out.append({
            "from": _hhmm(max(a, _minute(start))),
            "to": _hhmm(b if newest >= b else _minute(end)),
            **classify(start, end, cfg),
            "running": newest < b,
        })
    return out


def phase_minutes(blocks: list[dict]) -> dict[str, int]:
    """Minutes the day spent in each phase."""
    total = dict.fromkeys(PHASES, 0)
    for b in blocks:
        (h0, m0), (h1, m1) = (map(int, b[k].split(":")) for k in ("from", "to"))
        total[b["phase"]] += (h1 - h0) * 60 + m1 - m0
    return total
