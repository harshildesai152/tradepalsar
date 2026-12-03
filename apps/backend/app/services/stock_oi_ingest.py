"""Pure helpers for the per-stock option-OI ingestion pipeline.

Kept free of Angel / DB imports so the rules are unit-testable.

Units
-----
Angel's `opnInterest` for NFO options is a QUANTITY (number of shares), the
same unit Sensibull shows as "1.23 Cr". The pipeline stores that raw number and
never multiplies it by the lot size or by a price. The only ₹ figure kept is
the option-premium value `oi * ltp` per side (stored as call_val / put_val and
always labelled "OI value ₹" in the API).

History of the bug this replaces (Dec 2026)
-------------------------------------------
* `call_val = oi * lot_size * ltp` was served as "OI": the lot multiply is a
  second scaling on top of shares, and the premium turns it into ₹. For TCS
  (lot 175, ~₹40 premium) that is the ~6,000-7,000x seen on the page, and
  the factor differs between calls and puts because their premiums differ,
  which also broke the PCR.
* Only ATM +/- 5 strikes were summed, so totals covered part of the chain
  and the strike set moved with the spot during the day.
* A batch that came back empty silently lowered a symbol's total.
"""
from __future__ import annotations

import json
from datetime import datetime

OPEN_MINUTE = 9 * 60 + 15
CLOSE_MINUTE = 15 * 60 + 30  # last OI bucket of the session (exchange close)


def strike_key(strike: float) -> str:
    """Canonical JSON key for a strike: 2500.0 -> "2500", 2512.5 -> "2512.5"."""
    return f"{float(strike):g}"


def bucket_of(now: datetime, minutes: int = 3) -> datetime:
    """Floor an IST datetime to its snapshot bucket, anchored at 09:15.

    09:15-09:17 -> 09:15, 09:18-09:20 -> 09:18, ... Never later than 15:30.
    """
    minutes = max(1, int(minutes))
    m = now.hour * 60 + now.minute
    m = min(max(m, OPEN_MINUTE), CLOSE_MINUTE)
    m = OPEN_MINUTE + ((m - OPEN_MINUTE) // minutes) * minutes
    return now.replace(hour=m // 60, minute=m % 60, second=0, microsecond=0)


def aggregate_quotes(
    tok_meta: dict[str, dict],
    quotes: list[dict],
    oi_unit: str = "shares",
) -> dict[str, dict]:
    """Fold raw Angel FULL quotes into one record per symbol.

    tok_meta: token -> {symbol, strike, type ("CE"/"PE"), lot}
    quotes:   Angel `data.fetched` rows ({symbolToken, opnInterest, ltp, ...})

    Returns symbol -> {
        call_oi, put_oi          shares, summed over every strike received
        call_val, put_val        ₹ premium value = sum(oi * ltp)
        strikes                  {strike_key: [ce_oi, pe_oi, ce_ltp, pe_ltp]}
        expected, received       token counts, for the coverage check
    }
    A token that appears twice in `quotes` is counted once (last wins), so a
    retried batch can never double a strike.
    """
    seen: dict[str, dict] = {}
    for q in quotes:
        tok = str(q.get("symbolToken") or "")
        if tok in tok_meta:
            seen[tok] = q

    out: dict[str, dict] = {}
    for tok, meta in tok_meta.items():
        rec = out.setdefault(meta["symbol"], {
            "call_oi": 0.0, "put_oi": 0.0, "call_val": 0.0, "put_val": 0.0,
            "strikes": {}, "expected": 0, "received": 0,
        })
        rec["expected"] += 1
        q = seen.get(tok)
        if q is None:
            continue
        rec["received"] += 1
        oi = float(q.get("opnInterest", 0) or 0)
        if oi_unit == "contracts":
            oi *= int(meta.get("lot") or 1)
        ltp = float(q.get("ltp", 0) or 0)
        row = rec["strikes"].setdefault(strike_key(meta["strike"]), [0.0, 0.0, 0.0, 0.0])
        if meta["type"] == "CE":
            row[0], row[2] = oi, ltp
            rec["call_oi"] += oi
            rec["call_val"] += oi * ltp
        else:
            row[1], row[3] = oi, ltp
            rec["put_oi"] += oi
            rec["put_val"] += oi * ltp
    return out


def complete_only(agg: dict[str, dict], min_coverage: float = 0.98) -> tuple[dict, list[str]]:
    """Drop symbols whose sweep was incomplete. Returns (kept, dropped symbols).

    A missing batch must not be stored as a lower OI (or as 0): the symbol is
    simply skipped for this bucket and the chart shows a gap.
    """
    kept, dropped = {}, []
    for sym, rec in agg.items():
        exp = rec.get("expected") or 0
        cov = (rec.get("received") or 0) / exp if exp else 0.0
        if cov < min_coverage or (rec["call_oi"] <= 0 and rec["put_oi"] <= 0):
            dropped.append(sym)
            continue
        kept[sym] = rec
    return kept, dropped


def screen_jumps(
    data: dict[str, dict],
    last_saved: dict[str, float],
    pending: dict[str, float],
    jump_pct: float = 25.0,
) -> tuple[dict, list[str]]:
    """Hold back a symbol whose total OI jumped > jump_pct vs its last saved total.

    The held value is remembered in `pending`; if the NEXT sweep lands within
    jump_pct of the held value the move is real and is accepted. `last_saved`
    and `pending` are updated in place by the caller via the returned dict.
    Returns (accepted, flagged symbols).
    """
    accepted, flagged = {}, []
    for sym, rec in data.items():
        total = float(rec.get("call_oi", 0) or 0) + float(rec.get("put_oi", 0) or 0)
        prev = last_saved.get(sym)
        if not prev or prev <= 0:
            accepted[sym] = rec
            pending.pop(sym, None)
            continue
        if abs(total - prev) / prev * 100 <= jump_pct:
            accepted[sym] = rec
            pending.pop(sym, None)
            continue
        held = pending.get(sym)
        if held and held > 0 and abs(total - held) / held * 100 <= jump_pct:
            accepted[sym] = rec  # confirmed by two consecutive sweeps
            pending.pop(sym, None)
        else:
            pending[sym] = total
            flagged.append(sym)
    return accepted, flagged


def strikes_json(strikes: dict) -> str:
    return json.dumps(strikes, separators=(",", ":"), sort_keys=True)


def parse_strikes(raw) -> dict[str, list[float]]:
    """Stored strikes JSON -> {strike_key: [ce_oi, pe_oi, ce_ltp, pe_ltp]}."""
    if not raw:
        return {}
    if isinstance(raw, dict):
        return raw
    try:
        val = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return val if isinstance(val, dict) else {}
