"""Stock-level option-OI math (per strike), shared by the Stock OI and Sectorial OI APIs.

Definitions (all OI in SHARES)
------------------------------
For one side (CE or PE) and a range [from, to]:

    start   = per-strike OI at the range start
              - from == 09:15: the PREVIOUS DAY's closing OI per strike (baseline)
              - later `from`:  the last snapshot strictly before `from`
    end     = per-strike OI of the last snapshot inside [from, to]
    change_k = end_k - start_k                     for every strike k in either set
    build-up  = sum(change_k for change_k > 0)
    unwinding = sum(change_k for change_k < 0)     (negative)
    net       = build-up + unwinding = end_total - start_total
    change %  = net / previous-day total x 100

Changes are taken strike by strike against ONE reference, never summed bucket by
bucket: summing 3-min deltas adds up intraday noise (an OI that goes 100 -> 120
-> 100 would show +20 build-up and -20 unwinding with no real change), which is
what made build-up / unwinding ~30 % of total OI before.

Baseline validity: the previous close only counts when it is
  * for the SAME expiry (the day after an expiry the stored close belongs to the
    expired series), and
  * from the PREVIOUS trading session. When a day's close was never captured
    (Dec 4 2026: the collector was throttled and stopped at ~11:22), the newest
    stored baseline is two or more sessions old; measuring today against it makes
    every change silently wrong while the totals still look right.
Otherwise the first snapshot of the day is used and the response says so
(baseline_source = "first_snapshot"; the page shows "prev close n/a").
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, time, timedelta, timezone

from app.services.stock_oi_ingest import CLOSE_MINUTE, parse_strikes

IST = timezone(timedelta(hours=5, minutes=30))  # stdlib only: keeps this module dependency-free

SESSION_OPEN = time(9, 15)
SESSION_CLOSE = time(*divmod(CLOSE_MINUTE, 60))
_IDX = {"call": 0, "put": 1}


def side_total(strikes: dict, side: str) -> float:
    i = _IDX[side]
    return float(sum(float(v[i] or 0) for v in strikes.values()))


def side_value(strikes: dict, side: str) -> float | None:
    """₹ premium value of one side: sum(oi * ltp).

    None when the snapshot carries no LTP at all (a row rebuilt from Angel's
    OI history knows the OI per strike but not the premium).
    """
    i = _IDX[side]
    vals = [v for v in strikes.values() if len(v) >= 4]
    if vals and all(v[i + 2] is None for v in vals):
        return None
    return float(sum(float(v[i] or 0) * float(v[i + 2] or 0) for v in vals))


def strike_changes(end: dict, start: dict, side: str) -> tuple[float, float]:
    """(build-up, unwinding) of one side from `start` to `end`, strike by strike."""
    i = _IDX[side]
    build = unwind = 0.0
    for k in set(end) | set(start):
        e = float((end.get(k) or [0, 0])[i] or 0)
        s = float((start.get(k) or [0, 0])[i] or 0)
        d = e - s
        if d > 0:
            build += d
        elif d < 0:
            unwind += d
    return build, unwind


def _holidays() -> frozenset[date]:
    """NSE trading holidays: the published list and those of the settings (NSE_HOLIDAYS=2026-12-25,...)."""
    try:
        from app.core.config import get_settings
        from app.core.timeframes import holidays

        out = set(holidays())
        raw = getattr(get_settings(), "nse_holidays", "") or ""
    except Exception:  # engine stays usable without the app config (tests, scripts)
        return frozenset()
    for part in raw.split(","):
        part = part.strip()
        if part:
            try:
                out.add(date.fromisoformat(part))
            except ValueError:
                pass
    return frozenset(out)


def previous_session(d: date, holidays: frozenset[date] | None = None) -> date:
    """The trading day before `d`: skips Saturdays, Sundays and listed NSE holidays."""
    hol = _holidays() if holidays is None else holidays
    p = d - timedelta(days=1)
    while p.weekday() >= 5 or p in hol:
        p -= timedelta(days=1)
    return p


def _as_date(v) -> date | None:
    if isinstance(v, datetime):
        return v.astimezone(IST).date() if v.tzinfo else v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, str):
        try:
            return date.fromisoformat(v[:10])
        except ValueError:
            return None
    return None


def baseline_is_current(baseline: dict, rows: list[dict], holidays: frozenset[date] | None = None) -> bool:
    """True when the baseline was captured on the session right before the rows' day.

    A baseline without a trade_date (older callers / tests) is accepted as before.
    """
    b_day = _as_date(baseline.get("trade_date"))
    if b_day is None or not rows:
        return True
    r_day = _as_date(rows[-1].get("bucket"))
    if r_day is None:
        return True
    return b_day >= previous_session(r_day, holidays)


def resolve_baseline(baseline: dict | None, rows: list[dict]) -> tuple[dict, str]:
    """(per-strike previous-close OI, source) for a day's rows.

    source: "prev_close" | "first_snapshot" | "none"
    """
    if not rows:
        return {}, "none"
    if baseline and baseline.get("strikes") and baseline_is_current(baseline, rows):
        b_exp, r_exp = baseline.get("expiry"), rows[-1].get("expiry")
        if b_exp is None or r_exp is None or b_exp == r_exp:
            strikes = parse_strikes(baseline["strikes"])
            if strikes:
                return strikes, "prev_close"
    return parse_strikes(rows[0].get("strikes")), "first_snapshot"


def _t(row: dict) -> time:
    return row["bucket"].astimezone(IST).time()


# The day opens with the open interest of the previous close; only trades change it. The first
# pass over all stocks is done a few minutes after the open, so a day whose first reading comes
# by this time starts with that point at 09:15. A later first reading is a gap and stays one.
FIRST_READING_BY = time(9, 30)


PRICE_HOLD = timedelta(minutes=20)


def last_price(rows: list[dict], key: str) -> float:
    """The price ("spot" or "fut") at the last of `rows`; 0.0 when it is unknown.

    A minute rebuilt from the exchange's OI history has no price when nothing traded in
    it: the shares stop at 15:30, their options go on until 15:45. The last price still
    stands then, so the newest one of the 20 minutes before is taken."""
    for r in reversed(rows):
        if rows[-1]["bucket"] - r["bucket"] > PRICE_HOLD:
            break
        if (r.get(key) or 0) > 0:
            return float(r[key])
    return 0.0


def previous_close(rows: list[dict], key: str) -> float | None:
    """Previous-session close of the stock ("spot_prev") or its future ("fut_prev").

    It is one constant for the whole day, sent with every quote as `close`. The
    last row (15:45) is written by the closing pass, after the session, when a
    broker feed may already have moved that field on to TODAY's close; today's
    price would then be compared with itself (0.00 %). This is a safeguard: a
    rollover has not been observed in our stored rows.

    So only rows from before the close are trusted, and the value most of them
    carry wins (one odd quote cannot change it). Rows rebuilt from OI history
    (no premium value) only hold a copy, so they count only when nothing else
    does. None when there is no such row: "unavailable" is right, today's close
    is not.
    """
    pre = [r for r in rows if r.get(key) and _t(r) < SESSION_CLOSE]
    live = [r for r in pre if r.get("call_val", 1) or r.get("put_val", 1)]
    vals = [r[key] for r in (live or pre)]
    return Counter(vals).most_common(1)[0][0] if vals else None


# A range that holds no snapshot of its own is answered from the last one before it,
# as long as that one is at most this old. The all-stocks sweep reads a stock every
# ~5 minutes, so "10:01 -> 10:04" can fall between two readings: the OI is known and
# simply has no newer reading. A longer gap means the feed stopped (the charts break
# their line there too), and the range is then reported as empty.
FILL_MAX_MINUTES = 35


def range_rows(rows: list[dict], t_from: time, t_to: time) -> list[dict]:
    """The snapshots of [t_from, t_to], or the last recent one before it (see above)."""
    t_to = min(t_to, SESSION_CLOSE)
    window = [r for r in rows if t_from <= _t(r) <= t_to]
    if window:
        return window
    before = [r for r in rows if _t(r) < t_from]
    if not before:
        return []
    last = _t(before[-1])
    gap = (t_from.hour * 60 + t_from.minute) - (last.hour * 60 + last.minute)
    return before[-1:] if gap <= FILL_MAX_MINUTES else []


def buckets_needing_strikes(rows: list[dict], t_from: time, t_to: time) -> list:
    """Buckets whose per-strike blob range_summary() will actually read.

    range_summary() compares ONE end snapshot against ONE start snapshot, and
    resolve_baseline() may fall back to the day's first snapshot, so at most
    three of the day's rows are ever parsed. Callers load only these blobs
    instead of the whole day's. Keep this in step with range_summary() below.
    """
    if not rows:
        return []
    need = [rows[0]["bucket"]]  # resolve_baseline's "first_snapshot" fallback
    window = range_rows(rows, t_from, t_to)
    if window:
        need.append(window[-1]["bucket"])
        if t_from > SESSION_OPEN:
            before = [r for r in rows if _t(r) < t_from]
            if before:
                need.append(before[-1]["bucket"])
    out = []
    for b in need:
        if b not in out:
            out.append(b)
    return out


def range_summary(rows: list[dict], baseline: dict | None, t_from: time, t_to: time) -> dict | None:
    """Per-side totals, build-up, unwinding and net for [t_from, t_to].

    Returns None when no snapshot answers the range (see range_rows).
    """
    if not rows:
        return None
    t_to = min(t_to, SESSION_CLOSE)
    window = range_rows(rows, t_from, t_to)
    if not window:
        return None
    end_row = window[-1]
    end = parse_strikes(end_row.get("strikes"))
    prev, source = resolve_baseline(baseline, rows)

    if t_from <= SESSION_OPEN:
        start, start_label = prev, ("prev_close" if source == "prev_close" else "first_snapshot")
    else:
        before = [r for r in rows if _t(r) < t_from]
        if before:
            start, start_label = parse_strikes(before[-1].get("strikes")), before[-1]["bucket"]
        else:
            start, start_label = prev, ("prev_close" if source == "prev_close" else "first_snapshot")

    out = {
        "as_of": end_row["bucket"],
        "baseline_source": source,
        "range_start": start_label,
        "expiry": end_row.get("expiry"),
    }
    for side in ("call", "put"):
        build, unwind = strike_changes(end, start, side)
        prev_total = side_total(prev, side)
        net = build + unwind
        out[side] = {
            "totalOI": side_total(end, side),
            "buildUp": build,
            "unwinding": unwind,
            "net": net,
            "prevTotalOI": prev_total,
            "changePct": (net / prev_total * 100) if prev_total > 0 else None,
            "valueINR": side_value(end, side),
        }
    c, p = out["call"]["totalOI"], out["put"]["totalOI"]
    out["pcr"] = (p / c) if c > 0 else None
    return out
