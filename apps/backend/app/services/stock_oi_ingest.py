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
# Stock futures and options trade until 15:45 since 7 Dec 2026 (until 15:40 from 3 Aug 2026,
# until 15:30 before). The shares themselves stop at 15:30 and go into the closing auction.
CLOSE_MINUTE = 15 * 60 + 45  # last OI bucket of the session


def strike_key(strike: float) -> str:
    """Canonical JSON key for a strike: 2500.0 -> "2500", 2512.5 -> "2512.5"."""
    return f"{float(strike):g}"


def bucket_of(now: datetime, minutes: int = 3) -> datetime:
    """Floor an IST datetime to its snapshot bucket, anchored at 09:15.

    09:15-09:17 -> 09:15, 09:18-09:20 -> 09:18, ... Never later than the close.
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


# --- Gap backfill from Angel's historical OI ---------------------------------
# A focused stock is collected live every minute, but nothing exists for the
# minutes before anyone opened its page (or across an outage). Angel's
# getOIData returns each contract's OI per minute, so the missing snapshots can
# be rebuilt from exchange data instead of being left as a cut in the chart.
# Kept pure (no Angel / DB) so the rules are unit-tested.


def missing_minutes(have: set[int], last_minute: int, first_minute: int = OPEN_MINUTE) -> list[int]:
    """Session minutes in [first_minute, last_minute] with no stored snapshot."""
    last_minute = min(last_minute, CLOSE_MINUTE)
    return [m for m in range(first_minute, last_minute + 1) if m not in have]


def has_hole(have: set[int], last_minute: int, size: int, first_minute: int = OPEN_MINUTE) -> bool:
    """Is there a stretch of at least `size` minutes in a row without a snapshot?"""
    run = 0
    for m in range(first_minute, min(last_minute, CLOSE_MINUTE) + 1):
        run = 0 if m in have else run + 1
        if run >= size:
            return True
    return False


def stale_grid_minutes(have: set[int], last_minute: int, step: int) -> list[int]:
    """Minutes of the 09:15-anchored `step` grid with no snapshot in the `step` minutes up to them."""
    return [m for m in range(OPEN_MINUTE, min(last_minute, CLOSE_MINUTE) + 1, step)
            if not any(k in have for k in range(m - step + 1, m + 1))]


def rebuild_minutes(
    contracts: list[dict],
    history: dict[str, list[tuple[int, float]]],
    baseline: dict[str, list],
    minutes: list[int],
) -> dict[int, dict]:
    """Per-minute chain snapshots rebuilt from per-contract OI history.

    contracts: [{token, strike, type: "CE"/"PE"}] -- the full chain.
    history:   token -> [(minute of day, oi), ...] ascending (Angel getOIData).
    baseline:  previous-close strikes {strike_key: [ce_oi, pe_oi, ...]}: a
               contract's OI before its first history row today is its
               previous close (OI only changes on trades).
    Returns minute -> {call_oi, put_oi, strikes {key: [ce, pe, None, None]}}.
    LTP is unknown from OI history, so it is stored as null (never 0 or a
    copied price); the premium value of such a row is reported as unavailable.
    """
    out: dict[int, dict] = {}
    if not minutes:
        return out
    idx = {c["token"]: 0 for c in contracts}
    cur: dict[str, float] = {}
    for c in contracts:
        prev = (baseline.get(strike_key(c["strike"])) or [0, 0])
        cur[c["token"]] = float(prev[0 if c["type"] == "CE" else 1] or 0)
    for m in sorted(minutes):
        for c in contracts:
            tok = c["token"]
            rows = history.get(tok) or []
            i = idx[tok]
            while i < len(rows) and rows[i][0] <= m:
                cur[tok] = float(rows[i][1] or 0)
                i += 1
            idx[tok] = i
        strikes: dict[str, list] = {}
        call = put = 0.0
        for c in contracts:
            row = strikes.setdefault(strike_key(c["strike"]), [0.0, 0.0, None, None])
            oi = cur[c["token"]]
            if c["type"] == "CE":
                row[0] = oi
                call += oi
            else:
                row[1] = oi
                put += oi
        out[m] = {"call_oi": call, "put_oi": put, "strikes": strikes}
    return out


def overlap_check(
    rebuilt: dict[int, dict],
    live: dict[int, tuple[float, float]],
    tol_pct: float = 1.0,
) -> tuple[bool, int, float]:
    """Do the rebuilt totals agree with the live snapshots of the same minutes?

    live: minute -> (call_oi, put_oi) of stored snapshots. Returns
    (ok, minutes compared, median abs deviation %). ok needs at least one
    common minute and a median deviation <= tol_pct on both sides; it guards
    against a unit mismatch or an incomplete history ever being stored.
    """
    devs_c, devs_p = [], []
    for m, (lc, lp) in live.items():
        r = rebuilt.get(m)
        if not r or lc <= 0 or lp <= 0:
            continue
        devs_c.append(abs(r["call_oi"] - lc) / lc * 100)
        devs_p.append(abs(r["put_oi"] - lp) / lp * 100)
    if not devs_c:
        return False, 0, float("inf")

    def _med(v: list[float]) -> float:
        s = sorted(v)
        n = len(s)
        return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2

    worst = max(_med(devs_c), _med(devs_p))
    return worst <= tol_pct, len(devs_c), worst
