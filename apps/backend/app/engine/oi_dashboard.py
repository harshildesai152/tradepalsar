"""OI Analytics page: every number the dashboard shows, computed in one place (pure, no I/O).

Why this exists (Dec 2026)
--------------------------
The OI Analytics page used to download a whole day of strike rows from
`/api/oi/index/{index}/history` and run the maths in the browser
(`lib/oiAnalyticsTransform.js`): window totals, build-up / unwinding, PCR,
max pain, the strike distribution. Strategy maths belongs in the backend, so
that logic now lives here and the page only renders the result.

  * Input: one `ExpiryDay` per selected expiry (`app.engine.oi_day`), plus the
    live chain when the market is open. Incomplete readings are skipped.
  * Window: with no start (or a start at the open) every change is measured from
    the day's 09:15 reading (`open_baseline`), or from the previous trading
    day's close when the day has no such reading. With a later start (e.g.
    10:00 -> 11:00, like Sensibull) the change is OI at the end minus OI at the
    start, per strike.
  * Previous-day PCR always comes from the previous close, whatever the window.
    It is None when that close is not known.
  * Multi-expiry: each expiry's change is measured inside that expiry, then
    summed. An expiry whose newest reading is older than the others' is left out
    (and reported) instead of being mixed in with OI from another time.
  * A reading stored while no prev-close baseline was known carries all-zero
    changes. The baseline is constant for the day, so it is recovered from the
    latest earlier reading that has one (prev = oi - change). When no reading of
    the day has a baseline, prev is reported as 0 (unknown), never as today's OI.
  * Build up = sum of positive per-strike changes, unwinding = sum of negative
    ones, each as a % of the window's starting total for that side.
  * The strike-count filter (N strikes each side of ATM, or all) applies to the
    chart AND to every total.

Expiry choices (`expiry_options`) follow the exchange calendar, read from the
real contract list: an index with more than one expiry in a month is weekly and
shows its next 3 expiries; a monthly-only index shows its next 2.
"""
from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
from datetime import date, datetime, time

from app.engine.oi_day import ExpiryDay, Reading
from app.engine.oi_prev_close import _strike_change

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

OPEN_MIN = 9 * 60 + 15
# The day's first reading counts as "the open" up to this minute.
OPEN_READING_MAX_MIN = 9 * 60 + 18
# An expiry whose window-end reading is older than the freshest one by more than
# this many minutes is left out of a multi-expiry total.
MAX_EXPIRY_LAG_MIN = 2 * BUCKET_MINUTES


def _close_change(day: ExpiryDay, reading: Reading) -> tuple[dict, bool]:
    """Per-strike change vs the previous close: ({strike: [call, put]}, known)."""
    oi = reading.oi()
    if day.base:
        base = day.base
        lo, hi = min(base), max(base)
        return {
            k: [_strike_change(base, lo, hi, k, "call", c), _strike_change(base, lo, hi, k, "put", p)]
            for k, (c, p) in oi.items()
        }, True
    if reading.has_change():
        return {k: [c, p] for k, c, p in zip(reading.strikes, reading.call_chg, reading.put_chg)}, True
    for label in reversed(day.labels[:bisect_left(day.labels, reading.label)]):
        r = day.readings[label]
        if not r.has_change():
            continue
        prev = {k: (c - cc, p - pc) for k, c, p, cc, pc in
                zip(r.strikes, r.call, r.put, r.call_chg, r.put_chg)}
        # A strike missing from the baseline reading has no known prev: change 0.
        return {k: [c - prev[k][0], p - prev[k][1]] if k in prev else [0.0, 0.0]
                for k, (c, p) in oi.items()}, True
    return {k: [0.0, 0.0] for k in oi}, False


def _change_between(start: Reading, end: Reading) -> dict:
    """Per-strike change between two readings.

    A strike missing from the start reading (it entered the chain later) has no
    known start OI: its change is 0, never its whole OI.
    """
    first = start.oi()
    return {k: [c - first[k][0], p - first[k][1]] if k in first else [0.0, 0.0]
            for k, (c, p) in end.oi().items()}


def _expiry_window(
    day: ExpiryDay, live: Reading | None, *,
    to_min: int | None, from_min: int | None, open_baseline: bool, candle_end: bool,
) -> dict | None:
    """The chosen window for one expiry: its end chain and the change into it.

    None when the expiry has no complete reading at or before the window end.
    """
    readings = day.usable()
    mins = [_mins(r.label) for r in readings]

    # Candle end (Dec 2026): Sensibull's "OI at 11:30" is the OI at the close of
    # the 11:30-11:33 candle. Our bucket T is read at its START, so the matching
    # reading is the next bucket (NIFTY 25850: Sensibull 11:30 = 39.72 L put /
    # 26.73 L call = our 11:33 row exactly; our 11:30 row was 38.1 L / 26.5 L).
    # At the live edge (no next bucket yet) the bucket itself is used.
    def end_of(i: int) -> int:
        nxt = i + 1
        return nxt if candle_end and nxt < len(readings) and mins[nxt] - mins[i] == BUCKET_MINUTES else i

    # ---- window end: the live chain when the window reaches "now", else the
    # latest complete reading at or before `to`.
    if live is not None and (mins and _mins(live.label) < mins[-1]):
        live = None  # a newer reading is already stored
    if live is not None and (to_min is None or to_min >= _mins(live.label)):
        end, end_label, end_min, end_ts = live, live.label, _mins(live.label), live.ts
        last = len(readings) - 1
        is_live = True
    else:
        upto = [i for i, m in enumerate(mins) if to_min is None or m <= to_min]
        if not upto:
            return None
        e = upto[-1]
        last = end_of(e)
        end, end_label, end_min, end_ts = readings[last], readings[e].label, mins[e], readings[e].ts
        is_live = False

    # ---- window start
    start = None
    start_label = None
    baseline = "prev_close"
    before = [i for i, m in enumerate(mins) if m < end_min or (is_live and m == end_min)]
    if from_min is not None and from_min > OPEN_MIN:
        # Picked start: the latest reading at or before it, else the day's first.
        picked = [i for i in before if mins[i] <= from_min] or before[:1]
        if picked:
            s = picked[-1]
            start, start_label, baseline = readings[min(end_of(s), last)], readings[s].label, "window"
    elif open_baseline and before and mins[before[0]] <= OPEN_READING_MAX_MIN:
        # Open baseline (Dec 2026, matches Sensibull's "OI at 9:15 AM"): the
        # exchange settles the closing OI overnight, so the reading taken right
        # at the open is what the day starts from (NIFTY 25850 put: 17.10 L
        # stored after yesterday's close, 16.69 L at 09:15 on Angel / Sensibull).
        start = readings[before[0]]
        start_label, baseline = start.label, "open"

    # Spot at the window end. A reading stored right after a restart can carry
    # spot 0 (index feed not back yet), which used to make the LOWEST strike the
    # ATM and empty the 5 / 10 / 15 strike views: use the last known spot then.
    spot = end.spot or next((r.spot for r in reversed(readings[:last + 1]) if r.spot > 0), 0.0)

    close_chg, close_known = _close_change(day, end)
    if start is not None:
        chg, known = _change_between(start, end), True
    else:
        chg, known = close_chg, close_known
    return {
        "expiry": day.expiry, "end": end, "end_label": end_label, "end_min": end_min, "end_ts": end_ts,
        "live": is_live, "spot": spot, "start_label": start_label, "baseline": baseline,
        "chg": chg, "known": known, "close_chg": close_chg, "close_known": close_known,
    }


def _empty(index: str) -> dict:
    return {"index": index, "has_data": False}


def _max_pain(strikes: list[float], oi: dict) -> float:
    """Strike where option writers lose least. `strikes` ascending; O(n)."""
    # pain(E) = sum_{K<E} (E-K)*call_oi + sum_{K>E} (K-E)*put_oi, moved strike by strike.
    pain = sum((k - strikes[0]) * oi[k][1] for k in strikes)
    calls_below, puts_above = 0.0, sum(oi[k][1] for k in strikes) - oi[strikes[0]][1]
    best, best_pain = strikes[0], pain
    for prev, k in zip(strikes, strikes[1:]):
        gap = k - prev
        calls_below += oi[prev][0]
        pain += gap * calls_below - gap * puts_above
        puts_above -= oi[k][1]
        if pain < best_pain:
            best, best_pain = k, pain
    return best


def prepare_rows(summary: list[dict], strikes: list[dict]) -> list[ExpiryDay]:
    """History rows (`load_index_oi_history` shape) -> one `ExpiryDay` per expiry."""
    info = {(str(s.get("expiry") or "").upper(), _clock(s.get("bucket"))): s for s in summary or []}
    grouped: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in strikes or []:
        t = _clock(r.get("bucket"))
        if t and r.get("strike") is not None:
            grouped[(str(r.get("expiry") or "").upper(), t)].append(r)
    by_expiry: dict[str, list[Reading]] = defaultdict(list)
    for (expiry, t), rows in sorted(grouped.items(), key=lambda kv: kv[0]):
        rows.sort(key=lambda r: _num(r["strike"]))
        s = info.get((expiry, t)) or {}
        by_expiry[expiry].append(Reading(
            t, s.get("bucket") or rows[0].get("bucket"), _num(s.get("spot")), _num(s.get("atm_strike")),
            [_num(r["strike"]) for r in rows],
            [_num(r.get("call_oi")) for r in rows], [_num(r.get("put_oi")) for r in rows],
            [_num(r.get("call_oi_change")) for r in rows], [_num(r.get("put_oi_change")) for r in rows],
        ))
    days = []
    for expiry in sorted(by_expiry, key=lambda e: parse_expiry(e) or date.max):
        day = ExpiryDay(expiry)
        day.add(by_expiry[expiry])
        days.append(day)
    return days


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
    ATM, or None for all strikes. OI values are quantities (lots x lot size).
    """
    return build_from_prepared(index, prepare_rows(summary, strikes),
                               to_time=to_time, from_time=from_time, strike_count=strike_count)


def build_from_prepared(
    index: str,
    days: list[ExpiryDay],
    *,
    to_time: time | None = None,
    from_time: time | None = None,
    strike_count: int | None = None,
    open_baseline: bool = False,
    candle_end: bool = False,
    live: dict[str, Reading] | None = None,
) -> dict:
    """The page payload from loaded days (read-only).

    `open_baseline`: a window starting at the open is measured from the day's
    09:15 reading instead of the stored previous close.
    `candle_end`: OI "at T" is the reading at the END of the 3-min candle that
    starts at T (the next bucket), as Sensibull shows it.
    `live`: expiry -> the chain as it is right now; used when the window reaches
    the current time.
    """
    def mins_of(t: time | None) -> int | None:
        return t.hour * 60 + t.minute if t is not None else None

    windows = []
    for day in days:
        w = _expiry_window(
            day, (live or {}).get(day.expiry),
            to_min=mins_of(to_time), from_min=mins_of(from_time),
            open_baseline=open_baseline, candle_end=candle_end,
        )
        if w is not None:
            windows.append(w)
    if not windows:
        return _empty(index)
    newest = max(w["end_min"] for w in windows)
    windows = [w for w in windows if newest - w["end_min"] <= MAX_EXPIRY_LAG_MIN]
    lead = next((w for w in windows if w["live"]), windows[0])

    # ---- sum the expiries
    def merge(name: str) -> dict:
        if len(windows) == 1:
            return windows[0][name]
        out: dict[float, list[float]] = {}
        for w in windows:
            for k, (c, p) in w[name].items():
                cur = out.setdefault(k, [0.0, 0.0])
                cur[0] += c
                cur[1] += p
        return out

    for w in windows:
        w["oi"] = w["end"].oi()
    end_map, chg_map, close_map = merge("oi"), merge("chg"), merge("close_chg")
    known = any(w["known"] for w in windows)
    close_known = all(w["close_known"] for w in windows)

    # ---- ATM and the strike range
    all_strikes = sorted(end_map)
    step = strike_step_for(index, all_strikes)
    spot = lead["spot"] or None
    if spot:
        atm = min(all_strikes, key=lambda k: (abs(k - spot), -k))  # an exact tie rounds up
    else:
        atm = lead["end"].atm if lead["end"].atm in end_map else all_strikes[len(all_strikes) // 2]

    shown = all_strikes
    if strike_count:
        lo, hi = atm - strike_count * step, atm + strike_count * step
        shown = [k for k in all_strikes if lo <= k <= hi]

    # ---- totals over the shown strikes
    call_oi = put_oi = call_chg = put_chg = 0.0
    call_bu = call_uw = put_bu = put_uw = 0.0
    close_call = close_put = 0.0
    zero = (0.0, 0.0)
    for k in shown:
        c, p = end_map[k]
        cc, pc = chg_map.get(k, zero)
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
        vc, vp = close_map.get(k, zero)
        close_call += c - vc
        close_put += p - vp

    prev_call = max(0.0, call_oi - call_chg) if known else 0.0
    prev_put = max(0.0, put_oi - put_chg) if known else 0.0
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

    as_of = lead["end_ts"]
    return {
        "index": index,
        "has_data": True,
        "live": lead["live"],                 # True: the chain as it is right now
        "baseline_known": known,
        "baseline": lead["baseline"],         # "open" | "window" | "prev_close"
        "start_time": lead["start_label"],    # window start (None = previous close)
        "end_time": lead["end_label"],
        "as_of": as_of.isoformat() if isinstance(as_of, datetime) else as_of,
        "expiries_used": [w["expiry"] for w in windows],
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
                "call_chg": round(chg_map.get(k, zero)[0]) if known else None,
                "put_chg": round(chg_map.get(k, zero)[1]) if known else None,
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
            "max_pain": _max_pain(shown, end_map) if shown else None,
        },
        "net": {
            "total": round(net_total),
            "total_pct": _pct(net_total, prev_total),
            "put_share_pct": round(put_add / add_total * 100, 2) if add_total > 0 else 0.0,
            "call_share_pct": round(call_add / add_total * 100, 2) if add_total > 0 else 0.0,
        },
    }
