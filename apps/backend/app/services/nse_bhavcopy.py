"""Official previous-day option OI from NSE's F&O bhavcopy.

Why: every "OI change" on the Stock OI / Sectorial OI pages is
    current OI - previous trading day's closing OI, strike by strike.
Sensibull, NSE's option chain and brokers all take that previous close from
the exchange's end-of-day F&O bhavcopy. We used to take it from our own
post-close Angel snapshot, which can be read before the exchange's final OI
lands (Dec 8 2026: the closing pass started 15:31 and ran 38 min under rate
limits). TCS on Dec 9 then showed Put +7.82 L / Call +3.97 L while Sensibull
showed +9.27 L / +2.91 L, with the SAME current totals: only the base differed.

The bhavcopy is ONE file per day for every F&O contract, published by about
18:00 IST, so it costs no Angel quota.

    https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_YYYYMMDD_F_0000.csv.zip

OI in the bhavcopy is in shares (contract quantity), the same unit Angel's
quotes use. Both the UDiFF headers (TckrSymb, XpryDt, StrkPric, OptnTp,
OpnIntrst, FinInstrmTp) and the legacy ones (SYMBOL, EXPIRY_DT, STRIKE_PR,
OPTION_TYP, OPEN_INT, INSTRUMENT) are understood.
"""
from __future__ import annotations

import csv
import io
import logging
import zipfile
from datetime import date, datetime

from app.services.stock_oi_ingest import strike_key

logger = logging.getLogger(__name__)

URL = "https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_{d:%Y%m%d}_F_0000.csv.zip"
HEADERS = {
    # nsearchives serves plain files, but rejects requests without a browser-like UA.
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    ),
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}

# column -> accepted header names (UDiFF first, legacy second), compared case-insensitively
_COLS = {
    "type": ("FinInstrmTp", "INSTRUMENT"),
    "symbol": ("TckrSymb", "SYMBOL"),
    "expiry": ("XpryDt", "EXPIRY_DT"),
    "strike": ("StrkPric", "STRIKE_PR"),
    "opt": ("OptnTp", "OPTION_TYP"),
    "oi": ("OpnIntrst", "OPEN_INT"),
    "close": ("ClsPric", "CLOSE"),
}
_STOCK_OPTION_TYPES = {"STO", "OPTSTK"}


def bhavcopy_url(d: date) -> str:
    return URL.format(d=d)


def _date(v: str) -> date | None:
    v = (v or "").strip()
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d-%b-%y", "%d/%m/%Y"):
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            pass
    return None


def _num(v) -> float:
    try:
        return float(str(v).replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def parse_stock_options(text: str) -> dict[str, dict[date, dict[str, list[float]]]]:
    """Bhavcopy CSV -> {symbol: {expiry: {strike_key: [ce_oi, pe_oi, ce_close, pe_close]}}}.

    Only stock options. Raises ValueError when the needed columns are missing,
    so a format change fails loudly instead of writing zeros.
    """
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    fields = {(f or "").strip().lower(): f for f in (reader.fieldnames or [])}
    col = {}
    for key, names in _COLS.items():
        hit = next((fields[n.lower()] for n in names if n.lower() in fields), None)
        if hit is None and key != "close":
            raise ValueError(f"bhavcopy: no {key} column in {list(fields)[:12]}")
        col[key] = hit
    out: dict[str, dict[date, dict[str, list[float]]]] = {}
    for row in reader:
        if (row.get(col["type"]) or "").strip().upper() not in _STOCK_OPTION_TYPES:
            continue
        opt = (row.get(col["opt"]) or "").strip().upper()
        if opt not in ("CE", "PE"):
            continue
        exp = _date(row.get(col["expiry"]))
        sym = (row.get(col["symbol"]) or "").strip().upper()
        if not exp or not sym:
            continue
        rec = out.setdefault(sym, {}).setdefault(exp, {}).setdefault(
            strike_key(_num(row.get(col["strike"]))), [0.0, 0.0, 0.0, 0.0]
        )
        i = 0 if opt == "CE" else 1
        rec[i] += _num(row.get(col["oi"]))
        if col["close"]:
            rec[i + 2] = _num(row.get(col["close"]))
    return out


def baselines_for(
    parsed: dict[str, dict[date, dict[str, list[float]]]], trade_date: date
) -> dict[str, dict]:
    """Per-symbol baseline rows for the session AFTER `trade_date`.

    The next session's rows carry the nearest expiry that is still alive then,
    i.e. the earliest expiry strictly after `trade_date` (an expiry on
    `trade_date` itself has settled).
    """
    out = {}
    for sym, by_exp in parsed.items():
        live = sorted(e for e in by_exp if e > trade_date)
        if not live:
            continue
        exp = live[0]
        strikes = by_exp[exp]
        out[sym] = {
            "expiry": exp,
            "strikes": strikes,
            "call_oi": sum(v[0] for v in strikes.values()),
            "put_oi": sum(v[1] for v in strikes.values()),
            "source": "nse_bhavcopy",
        }
    return out


def unzip_csv(blob: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        name = next((n for n in z.namelist() if n.lower().endswith(".csv")), None)
        if name is None:
            raise ValueError("bhavcopy zip has no CSV")
        return z.read(name).decode("utf-8", errors="replace")


async def fetch_bhavcopy(d: date, timeout: float = 30.0) -> str | None:
    """The day's F&O bhavcopy CSV text, or None when it is not published (yet)."""
    import httpx

    async with httpx.AsyncClient(headers=HEADERS, timeout=timeout, follow_redirects=True) as client:
        res = await client.get(bhavcopy_url(d))
    if res.status_code in (403, 404):
        return None
    res.raise_for_status()
    import asyncio

    return await asyncio.to_thread(unzip_csv, res.content)


# --- applying it -------------------------------------------------------------

PUBLISH_AFTER = (18, 0)  # IST; the day's file is normally up by 18:00
_done: set[date] = set()


def latest_closed_session(now: datetime) -> date:
    """The newest session whose bhavcopy should exist at `now` (IST)."""
    from app.engine.stock_oi_calc import previous_session

    today = now.date()
    if (now.hour, now.minute) >= PUBLISH_AFTER and previous_session(today + _one_day()) == today:
        return today  # a trading day, after publication time
    return previous_session(today)


def _one_day():
    from datetime import timedelta

    return timedelta(days=1)


def filter_against_captured(
    rows: dict[str, dict], captured: dict[str, tuple]
) -> tuple[dict[str, dict], list[str]]:
    """Drop symbols whose official total is wildly off our own close (unit / parse guard).

    Our snapshot can be a few % off the final OI, never 2x. A 2x gap means the
    file was read wrong (e.g. contracts instead of shares), so that symbol keeps
    its captured close. Only totals of the same expiry are compared: on an expiry
    day our close is the expired series', the file's row is the next one's.
    """
    keep, skipped = {}, []
    for sym, r in rows.items():
        tot = r["call_oi"] + r["put_oi"]
        if tot <= 0:
            continue
        own = captured.get(sym, (None, 0.0))
        same_expiry = len(own) < 3 or own[2] == r.get("expiry")
        cap = own[1] if same_expiry else 0.0
        if cap > 0 and not (0.5 <= tot / cap <= 2.0):
            skipped.append(sym)
            continue
        keep[sym] = r
    return keep, skipped


async def apply_official_baselines(trade_date: date, fetch=fetch_bhavcopy) -> dict:
    """Replace `trade_date`'s stored closes with the bhavcopy's. Idempotent."""
    from app.db import repository as repo

    if trade_date in _done:
        return {"status": "done", "date": str(trade_date)}
    captured = await repo.stock_oi_baseline_sources(trade_date)
    if any(src == "nse_bhavcopy" for src, _ in captured.values()):
        _done.add(trade_date)
        return {"status": "done", "date": str(trade_date)}
    text = await fetch(trade_date)
    if text is None:
        logger.info("bhavcopy %s not published yet", trade_date)
        return {"status": "not_published", "date": str(trade_date)}
    import asyncio

    # ~3 s of CSV parsing: off the event loop so live feeds don't stall
    rows = await asyncio.to_thread(lambda: baselines_for(parse_stock_options(text), trade_date))
    keep, skipped = filter_against_captured(rows, captured)
    if skipped and len(skipped) > max(5, len(keep)):
        logger.error(
            "bhavcopy %s: %d of %d symbols disagree 2x+ with our close -- file NOT applied (format change?)",
            trade_date, len(skipped), len(rows),
        )
        return {"status": "rejected", "date": str(trade_date), "skipped": len(skipped)}
    n = await repo.save_stock_option_oi_baseline(keep, trade_date=trade_date)
    _done.add(trade_date)
    logger.info(
        "bhavcopy %s: official previous-close OI stored for %d stocks%s",
        trade_date, n, f" ({len(skipped)} kept our own close: {skipped[:8]})" if skipped else "",
    )
    return {"status": "applied", "date": str(trade_date), "stocks": n, "skipped": skipped}


async def apply_latest_official_baselines(now: datetime | None = None, sessions: int = 2) -> list[dict]:
    """Scheduler / startup entry: apply the newest `sessions` published sessions, never raise.

    Two by default: the newest is tomorrow's base; the one before it is the base
    of the session being viewed right now (e.g. after an evening deploy).
    """
    from app.engine.stock_oi_calc import IST, previous_session

    now = now or datetime.now(IST)
    days = [latest_closed_session(now)]
    while len(days) < sessions:
        days.append(previous_session(days[-1]))
    out = []
    for d in reversed(days):
        try:
            out.append(await apply_official_baselines(d))
        except Exception as e:  # network / NSE down: keep the captured close, retry next run
            logger.warning("bhavcopy %s: not applied (%r); keeping our own close", d, e)
            out.append({"status": "error", "date": str(d), "error": repr(e)})
    return out
