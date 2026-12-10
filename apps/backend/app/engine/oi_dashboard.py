"""OI Analytics page: every number the dashboard shows, computed in one place (pure, no I/O).

Why this exists (Dec 2026)
--------------------------
The OI Analytics page used to download a whole day of strike rows from
`/api/oi/index/{index}/history` and run the maths in the browser
(`lib/oiAnalyticsTransform.js`): window totals, build-up / unwinding, PCR,
max pain, the strike distribution. Strategy maths belongs in the backend, so
that logic now lives here and the page only renders the result. The rules are
ported 1:1 from the old JS so the numbers do not move:

  * Window: with no start (or a start at/before the first bucket of the day)
    every change is measured against the previous trading day's close (the
    history rows are already rebased on it by `oi_prev_close`). With a later
    start (e.g. 10:00 -> 11:00, like Sensibull) the change is OI at the end
    bucket minus OI at the start bucket, per strike. Previous-day PCR always
    stays on the previous close.
  * Multi-expiry: rows of the same bucket are summed across expiries.
  * A bucket stored while no prev-close baseline was known carries all-zero
    changes. The baseline is constant for the day, so it is recovered from the
    latest earlier bucket that has one (prev = oi - change). When no bucket of
    the day has a baseline, prev is reported as 0 (unknown), never as today's OI.
  * Build up = sum of positive per-strike changes, unwinding = sum of negative
    ones, each as a % of the previous day's total for that side.
  * The strike-count filter (N strikes each side of ATM, or all) applies to the
    chart AND to every total, exactly like before.

New for the redesigned page: previous-day PCR, the combined net change, and the
put/call share of net OI added (a side whose OI fell contributes 0).

Expiry choices (`expiry_options`) follow the exchange calendar, read from the
real contract list: an index with more than one expiry in a month is weekly and
shows its next 3 expiries; a monthly-only index shows its next 2.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time

# Strike gap per index. Falls back to the smallest gap seen in the data.
STRIKE_STEP = {
    "NIFTY 50": 50,
    "BANK NIFTY": 100,
    "FIN NIFTY": 50,
    "FINNIFTY": 50,
    "SENSEX": 100,
    "MIDCPNIFTY": 25,
    "NIFTY NEXT 50": 100,
    "BANKEX": 100,
    "SENSEX 50": 100,
}

WEEKLY_OPTION_COUNT = 3
MONTHLY_OPTION_COUNT = 2

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


# ---------------------------------------------------------------- helpers ----

def _num(v) -> float:
    if v is None:
        return 0.0
    if isinstance(v, str):
        v = v.replace(",", "").strip()
        if not v:
            return 0.0
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


BUCKET_MINUTES = 3  # stored OI bucket width (app.core.timeframes.OI_BUCKET_MINUTES)


def _clock(bucket) -> str | None:
    """IST wall clock 'HH:MM' of a bucket (ISO string or datetime)."""
    if bucket is None:
        return None
    if isinstance(bucket, datetime):
        return bucket.strftime("%H:%M")
    s = str(bucket)
    i = s.find("T")
    part = s[i + 1:] if i >= 0 else s
    return part[:5] if len(part) >= 5 and part[2] == ":" else None


def _mins(clock: str) -> int:
    h, m = clock.split(":")
    return int(h) * 60 + int(m)


def _pct(part: float, whole: float) -> float:
    return round(part / whole * 100, 2) if whole > 0 else 0.0


def parse_expiry(expiry: str) -> date | None:
    try:
        return datetime.strptime(str(expiry).upper(), "%d%b%Y").date()
    except (TypeError, ValueError):
        return None


def expiry_label(expiry: str) -> str:
    d = parse_expiry(expiry)
    return f"{d.day:02d} {_MONTHS[d.month - 1]} {d.year}" if d else str(expiry)


def strike_step_for(index: str, strikes: list[float]) -> float:
    if index in STRIKE_STEP:
        return float(STRIKE_STEP[index])
    ks = sorted(set(strikes))
    gaps = [b - a for a, b in zip(ks, ks[1:]) if b - a > 0]
    return float(min(gaps)) if gaps else 50.0


# --------------------------------------------------------- expiry options ----

def expiry_options(all_expiries: list[str], today: date, stored: set[str] | None = None) -> list[dict]:
    """Upcoming expiries to offer for one index: 3 for weekly indices, 2 for monthly-only.

    `all_expiries` is the full contract list (Angel instrument master), so the
    last expiry of each month is the monthly contract.
    """
    stored = stored or set()
    dated = sorted(
        {(d, e.upper()) for e in all_expiries if (d := parse_expiry(e)) is not None and d >= today}
    )
    if not dated:
        return []
    per_month: dict[tuple[int, int], list[date]] = defaultdict(list)
    for d, _ in dated:
        per_month[(d.year, d.month)].append(d)
    weekly = any(len(v) > 1 for v in per_month.values())
    count = WEEKLY_OPTION_COUNT if weekly else MONTHLY_OPTION_COUNT
    out = []
    for d, e in dated[:count]:
        is_monthly = d == max(per_month[(d.year, d.month)])
        out.append({
            "expiry": e,
            "label": expiry_label(e),
            "type": "Monthly" if is_monthly else "Weekly",
            "has_data": e in stored,
        })
    return out


# ------------------------------------------------------------- dashboard ----

def _changes_vs_prev_close(labels: list[str], strikes_by: dict, end_idx: int) -> tuple[dict, bool]:
    """Per-strike change vs the previous close at bucket `end_idx`, summed across expiries.

    Returns ({strike: [call_chg, put_chg]}, known). Port of the old JS
    `changesVsPrevClose`.
    """
    def sum_by(rows, fn):
        m: dict[float, list[float]] = {}
        for r in rows:
            c, p = fn(r)
            cur = m.setdefault(r["strike"], [0.0, 0.0])
            cur[0] += c
            cur[1] += p
        return m

    def has_change(rows):
        return any(r["call_oi_change"] != 0 or r["put_oi_change"] != 0 for r in rows)

    end_rows = strikes_by.get(labels[end_idx], [])
    if not end_rows or has_change(end_rows):
        return sum_by(end_rows, lambda r: (r["call_oi_change"], r["put_oi_change"])), has_change(end_rows)
    for i in range(end_idx - 1, -1, -1):
        rows = strikes_by.get(labels[i], [])
        if not has_change(rows):
            continue
        prev = sum_by(rows, lambda r: (r["call_oi"] - r["call_oi_change"], r["put_oi"] - r["put_oi_change"]))
        end = sum_by(end_rows, lambda r: (r["call_oi"], r["put_oi"]))
        out = {}
        for k, (c, p) in end.items():
            b = prev.get(k)
            # A strike missing from the baseline bucket has no known prev: change 0.
            out[k] = [c - b[0], p - b[1]] if b else [0.0, 0.0]
        return out, True
    return sum_by(end_rows, lambda r: (0.0, 0.0)), False


def _changes_in_window(strikes_by: dict, start_label: str, end_rows: list[dict]) -> dict:
    """Per-strike change between the start bucket and the end bucket, summed across expiries.

    A strike missing from the start bucket (it entered the stored range later)
    has no known start OI: its change is 0, never its whole OI.
    """
    start: dict[float, list[float]] = {}
    for r in strikes_by.get(start_label, []):
        cur = start.setdefault(r["strike"], [0.0, 0.0])
        cur[0] += r["call_oi"]
        cur[1] += r["put_oi"]
    end: dict[float, list[float]] = {}
    for r in end_rows:
        cur = end.setdefault(r["strike"], [0.0, 0.0])
        cur[0] += r["call_oi"]
        cur[1] += r["put_oi"]
    return {k: ([c - start[k][0], p - start[k][1]] if k in start else [0.0, 0.0]) for k, (c, p) in end.items()}


def _empty(index: str) -> dict:
    return {"index": index, "has_data": False}


def prepare_rows(summary: list[dict], strikes: list[dict]) -> dict:
    """Index a day of history rows by clock time (summed across expiries).

    Done once per loaded day; every window / strike-range query then reads
    this in-memory index instead of re-reading the whole day.
    """
    sum_by: dict[str, dict] = {}
    for s in summary or []:
        t = _clock(s.get("bucket"))
        if not t:
            continue
        call_oi, put_oi = _num(s.get("total_call_oi")), _num(s.get("total_put_oi"))
        row = sum_by.get(t)
        if row is None:
            sum_by[t] = {
                "spot": s.get("spot"),
                "atm_strike": s.get("atm_strike"),
                "total_call_oi": call_oi,
                "total_put_oi": put_oi,
                "max_pain": s.get("max_pain"),
                "bucket": s.get("bucket"),
            }
        else:
            row["total_call_oi"] += call_oi
            row["total_put_oi"] += put_oi

    strikes_by: dict[str, list[dict]] = defaultdict(list)
    for r in strikes or []:
        t = _clock(r.get("bucket"))
        k = r.get("strike")
        if not t or k is None:
            continue
        strikes_by[t].append({
            "strike": _num(k),
            "call_oi": _num(r.get("call_oi")),
            "put_oi": _num(r.get("put_oi")),
            "call_oi_change": _num(r.get("call_oi_change")),
            "put_oi_change": _num(r.get("put_oi_change")),
        })
    return {"sum_by": sum_by, "strikes_by": dict(strikes_by), "labels": sorted(sum_by)}


def build_dashboard(
    index: str,
    summary: list[dict],
    strikes: list[dict],
    *,
    to_time: time | None = None,
    from_time: time | None = None,
    strike_count: int | None = None,
) -> dict:
    """Everything the OI Analytics page shows for one index, window and strike range.

    `summary` / `strikes` are history rows (`load_index_oi_history` shape),
    already rebased on the previous close. `strike_count` = strikes each side of
    ATM, or None for all strikes. OI values are raw contract counts.
    """
    return build_from_prepared(index, prepare_rows(summary, strikes),
                               to_time=to_time, from_time=from_time, strike_count=strike_count)


def build_from_prepared(
    index: str,
    prep: dict,
    *,
    to_time: time | None = None,
    from_time: time | None = None,
    strike_count: int | None = None,
    open_baseline: bool = False,
    candle_end: bool = False,
) -> dict:
    """`build_dashboard` on rows already indexed by `prepare_rows` (read-only).

    `open_baseline`: a window starting at the open is measured from the day's
    09:15 reading instead of the stored previous close (see below).
    `candle_end`: OI "at T" is the reading at the END of the 3-min candle that
    starts at T (the next bucket), as Sensibull shows it (see below).
    """
    sum_by, labels = prep["sum_by"], prep["labels"]
    strikes_by = prep["strikes_by"]
    if not labels:
        return _empty(index)

    # ---- window end: the latest bucket at or before `to` (else the newest)
    e = len(labels) - 1
    if to_time is not None:
        limit = to_time.hour * 60 + to_time.minute
        before = [i for i, t in enumerate(labels) if _mins(t) <= limit]
        if before:
            e = before[-1]

    # Skip trailing buckets whose summary is all-zero (collector hiccup).
    se = e
    while se >= 0 and sum_by[labels[se]]["total_call_oi"] == 0 and sum_by[labels[se]]["total_put_oi"] == 0:
        se -= 1
    end_row = sum_by[labels[se if se >= 0 else e]]

    # Nearest bucket with strike rows: walk back, then forward.
    ke = e
    while ke >= 0 and not strikes_by.get(labels[ke]):
        ke -= 1
    if ke < 0:
        ke = e
        while ke < len(labels) and not strikes_by.get(labels[ke]):
            ke += 1
    if not (0 <= ke < len(labels)) or not strikes_by.get(labels[ke]):
        return _empty(index)

    # Candle end (Dec 2026): Sensibull's "OI at 11:30" is the OI at the close of
    # the 11:30-11:33 candle. Our bucket T is read at its START, so the matching
    # reading is the next bucket (NIFTY 25850: Sensibull 11:30 = 39.72 L put /
    # 26.73 L call = our 11:33 row exactly; our 11:30 row was 38.1 L / 26.5 L).
    # At the live edge (no next bucket yet) the bucket itself is used.
    def _end_of(i: int) -> int:
        if (candle_end and i + 1 < len(labels)
                and _mins(labels[i + 1]) - _mins(labels[i]) == BUCKET_MINUTES
                and strikes_by.get(labels[i + 1])):
            return i + 1
        return i

    ke_data = _end_of(ke)
    end_rows = strikes_by[labels[ke_data]]

    end_map: dict[float, list[float]] = {}
    for r in end_rows:
        cur = end_map.setdefault(r["strike"], [0.0, 0.0])
        cur[0] += r["call_oi"]
        cur[1] += r["put_oi"]
    close_map, close_known = _changes_vs_prev_close(labels, strikes_by, ke_data)

    # ---- window start: the latest bucket with strike rows at or before `from`.
    # At/before the first bucket of the day the baseline is the previous close.
    start_label = None
    baseline_kind = "window"
    if from_time is not None:
        limit = from_time.hour * 60 + from_time.minute
        if limit > _mins(labels[0]):
            cands = [i for i, t in enumerate(labels) if _mins(t) <= limit and i < ke and strikes_by.get(t)]
            if cands:
                start_label = labels[_end_of(cands[-1])]
    # Open baseline (Dec 2026, matches Sensibull's "OI at 9:15 AM"): the
    # exchange settles the closing OI overnight, so the reading taken right at
    # the open is the true previous close (NIFTY 25850 put: 17.10 L stored after
    # yesterday's close, 16.69 L at 09:15 on Angel and Sensibull). Used only
    # when that first reading exists (bucket <= 09:18) and precedes the end.
    if start_label is None and open_baseline:
        firsts = [i for i, t in enumerate(labels) if strikes_by.get(t)]
        if firsts and _mins(labels[firsts[0]]) <= 9 * 60 + 18 and firsts[0] < ke:
            start_label = labels[firsts[0]]
            baseline_kind = "open"
    if start_label is not None:
        chg_map, known = _changes_in_window(strikes_by, start_label, end_rows), True
        baseline = baseline_kind
    else:
        chg_map, known, baseline = close_map, close_known, "prev_close"

    # ---- ATM and the strike range
    all_strikes = sorted(end_map)
    step = strike_step_for(index, all_strikes)
    spot = _num(end_row.get("spot")) or None
    atm = _num(end_row.get("atm_strike")) or None
    if atm is None and spot:
        atm = round(spot / step) * step
    if atm is None:
        atm = all_strikes[len(all_strikes) // 2]
    atm = round(atm / step) * step

    shown = all_strikes
    if strike_count:
        lo, hi = atm - strike_count * step, atm + strike_count * step
        shown = [k for k in all_strikes if lo <= k <= hi]

    # ---- totals over the shown strikes
    call_oi = put_oi = call_chg = put_chg = 0.0
    call_bu = call_uw = put_bu = put_uw = 0.0
    for k in shown:
        c, p = end_map[k]
        cc, pc = chg_map.get(k, [0.0, 0.0])
        call_oi += c
        put_oi += p
        call_chg += cc
        put_chg += pc
        if cc > 0:
            call_bu += cc
        else:
            call_uw += cc
        if pc > 0:
            put_bu += pc
        else:
            put_uw += pc

    # Max pain over the shown strikes
    max_pain = end_row.get("max_pain")
    if shown:
        best, best_pain = shown[0], None
        for ep in shown:
            pain = 0.0
            for k in shown:
                c, p = end_map[k]
                if ep > k:
                    pain += (ep - k) * c
                elif ep < k:
                    pain += (k - ep) * p
            if best_pain is None or pain < best_pain:
                best, best_pain = ep, pain
        max_pain = best

    prev_call = max(0.0, call_oi - call_chg) if known else 0.0
    prev_put = max(0.0, put_oi - put_chg) if known else 0.0
    # Previous-day PCR always comes from the previous close, whatever the window.
    if baseline == "window":
        cc_sum = sum(close_map.get(k, [0.0, 0.0])[0] for k in shown)
        pc_sum = sum(close_map.get(k, [0.0, 0.0])[1] for k in shown)
        close_call = max(0.0, call_oi - cc_sum) if close_known else 0.0
        close_put = max(0.0, put_oi - pc_sum) if close_known else 0.0
    else:
        close_call, close_put = prev_call, prev_put
    total_oi = call_oi + put_oi

    def side(cur, prev, net, bu, uw):
        return {
            "prev": round(prev),
            "current": round(cur),
            "net": round(net),
            "net_pct": _pct(net, prev),
            "buildup": round(bu),
            "buildup_pct": _pct(bu, prev),
            "unwinding": round(abs(uw)),          # magnitude of OI removed
            "unwinding_pct": _pct(abs(uw), prev),  # shown as negative by the page
        }

    pcr = round(put_oi / call_oi, 2) if call_oi > 0 else 0.0
    prev_pcr = round(close_put / close_call, 2) if close_known and close_call > 0 else None
    net_total = call_chg + put_chg
    prev_total = prev_call + prev_put
    put_add, call_add = max(0.0, put_chg), max(0.0, call_chg)
    add_total = put_add + call_add

    return {
        "index": index,
        "has_data": True,
        "baseline_known": known,
        "baseline": baseline,                 # "prev_close" | "window"
        "start_time": start_label,            # window start bucket (None = previous close)
        "end_time": labels[ke],
        "as_of": end_row.get("bucket"),
        "spot": spot,
        "atm_strike": atm,
        "strike_step": step,
        "strike_count": strike_count,
        "strikes": [
            {
                "strike": k,
                "call_oi": round(end_map[k][0]),
                "put_oi": round(end_map[k][1]),
                # change over the selected window (vs window start, or vs the
                # previous close); None when no baseline is known
                "call_chg": round(chg_map.get(k, [0.0, 0.0])[0]) if known else None,
                "put_chg": round(chg_map.get(k, [0.0, 0.0])[1]) if known else None,
            }
            for k in shown
        ],
        "flow": {
            "put": side(put_oi, prev_put, put_chg, put_bu, put_uw),
            "call": side(call_oi, prev_call, call_chg, call_bu, call_uw),
        },
        "totals": {
            "call_oi": round(call_oi),
            "put_oi": round(put_oi),
            "total_oi": round(total_oi),
            "call_pct": round(call_oi / total_oi * 100, 1) if total_oi > 0 else 0.0,
            "put_pct": round(put_oi / total_oi * 100, 1) if total_oi > 0 else 0.0,
            "pcr": pcr,
            "prev_pcr": prev_pcr,
            "pcr_change": round(pcr - prev_pcr, 2) if prev_pcr is not None else None,
            "max_pain": max_pain,
        },
        "net": {
            "total": round(net_total),
            "total_pct": _pct(net_total, prev_total),
            "put_share_pct": round(put_add / add_total * 100, 2) if add_total > 0 else 0.0,
            "call_share_pct": round(call_add / add_total * 100, 2) if add_total > 0 else 0.0,
        },
    }
