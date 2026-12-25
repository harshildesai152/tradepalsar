"""The three calendars of the News page: stock events, NSE holidays, economic releases.

Everything is read from public sources; nothing is typed in here.

  Stock Results Calendar  NSE /api/event-calendar (board meetings, incl. results) and
                          /api/corporates-corporateActions (dividend, split, bonus ...).
  Holiday Calendar        NSE /api/holiday-master; Upstox's public holiday API when NSE
                          does not answer and no list is kept.
  Economic Calendar       Official release schedules: US BLS (iCalendar), US BEA (JSON),
                          Federal Reserve FOMC calendar, RBI policy meetings and RBI
                          policy press releases. A paid provider can replace them, see
                          ``_provider_economic_calendar``.

Every source is a ``SavedFeed``: asked on a timer (``keep_fresh``), read by all users from
one copy, and still shown with its own time while the source does not answer. All dates and
times are IST. Prices come from the live engine, so no price is ever invented.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
import zlib
from datetime import date, datetime, timedelta
from html import unescape
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from app.core.timeframes import IST, set_holidays
from app.services import nse_client
from app.services.saved_feed import SavedFeed, SourceDown
from app.services.saved_feed import keep_fresh as _keep_fresh

logger = logging.getLogger(__name__)

US_EASTERN = ZoneInfo("America/New_York")


def _today() -> date:
    return datetime.now(IST).date()


# ── sector map ─────────────────────────────────────────────────────────────
_SECTOR_MAP: dict[str, dict] | None = None

# Sector keys in sector_map.json -> the labels the News page shows.
_SECTOR_LABEL = {
    "BANK": "Banking", "BANKING": "Banking", "FINANCE": "Finance", "NBFC": "Finance",
    "INSURANCE": "Finance", "IT": "Tech", "TECH": "Tech", "AUTO": "Auto",
    "PHARMA": "Pharma", "HEALTHCARE": "Pharma", "METAL": "Metal",
    "OILGAS": "Energy", "OIL & GAS": "Energy", "ENERGY": "Energy", "POWER": "Energy",
    "FMCG": "Consumer", "CONSUMER": "Consumer", "CONSUMPTION": "Consumer",
    "REALTY": "Realty", "INFRA": "Infra", "CAPGOODS": "Industrial",
    "CEMENT": "Industrial", "CHEMICAL": "Industrial", "TELECOM": "Telecom",
    "MEDIA": "Media", "TEXTILE": "Industrial", "DIVERSIFIED": "Others",
}


def _sector_map() -> dict[str, dict]:
    global _SECTOR_MAP
    if _SECTOR_MAP is not None:
        return _SECTOR_MAP
    here = Path(__file__).resolve()
    for base in (Path.cwd(), here.parents[2], here.parents[3]):
        candidate = base / "data" / "sector_map.json"
        if candidate.exists():
            try:
                _SECTOR_MAP = json.loads(candidate.read_text(encoding="utf-8"))
                logger.info("market_calendar: sector map loaded (%d symbols) from %s",
                            len(_SECTOR_MAP), candidate)
                return _SECTOR_MAP
            except Exception as exc:
                logger.warning("market_calendar: sector map unreadable at %s: %s",
                               candidate, exc)
    logger.warning("market_calendar: sector_map.json not found; sector/liquid will be null")
    _SECTOR_MAP = {}
    return _SECTOR_MAP


def sector_label(key: str | None) -> str | None:
    """'OILGAS' -> 'Energy': one name per sector on the whole page."""
    raw = (key or "").upper()
    return _SECTOR_LABEL.get(raw, raw.title() or None)


def _enrich_symbol(symbol: str) -> tuple[str | None, bool, bool]:
    """-> (display sector, is_liquid, is_nifty) for an NSE symbol."""
    row = _sector_map().get((symbol or "").upper())
    if not row:
        return None, False, False
    return sector_label(row.get("sector")), bool(row.get("is_liquid")), bool(row.get("is_nifty"))


# ── date helpers ───────────────────────────────────────────────────────────
_ORDINAL = {1: "st", 2: "nd", 3: "rd", 21: "st", 22: "nd", 23: "rd", 31: "st"}


def _pretty(d: date) -> str:
    """date(2026,12,22) -> '22nd Dec, Tuesday' (matches the UI's format)."""
    return f"{d.day}{_ORDINAL.get(d.day, 'th')} {d:%b}, {d:%A}"


def _parse_iso(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


_DATE_FORMATS = ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d", "%d %b %Y", "%b %d, %Y", "%d-%B-%Y")


def _parse_any(value: Any) -> date | None:
    """NSE mixes '13-Jan-2027', '13-01-2027' and ISO; accept all of them."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if not text or text in {"-", "NA", "N/A"}:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text[:11].strip(), fmt).date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _first(row: dict, *keys: str) -> Any:
    """NSE renames fields between endpoints; take the first key that has a value."""
    for key in keys:
        if key in row and row[key] not in (None, "", "-"):
            return row[key]
    return None


def _row_id(kind: str, *parts: object) -> str:
    """The same row gets the same id after a refresh and after a restart."""
    return f"{kind}-{zlib.crc32('|'.join(map(str, parts)).encode()):08x}"


def _in_range(rows: list[dict], frm: date, to: date) -> list[dict]:
    lo, hi = frm.isoformat(), to.isoformat()
    return [r for r in rows if lo <= r["date_iso"] <= hi]


# ── reading web pages ──────────────────────────────────────────────────────
BROWSER_UA = "Mozilla/5.0"
# BLS blocks robots that do not say whose they are (bls.gov/bls/blsterms.htm).
OUR_UA = "TradePulsar/1.0 (+https://tradepalsar-theta.vercel.app)"


async def _get(url: str, agent: str = BROWSER_UA):
    """GET a page; SourceDown on anything but HTTP 200."""
    import httpx

    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            resp = await client.get(url, headers={"User-Agent": agent})
    except httpx.HTTPError as exc:
        raise SourceDown(f"no answer ({type(exc).__name__})") from exc
    if resp.status_code != 200:
        raise SourceDown(f"HTTP {resp.status_code}")
    return resp


def _plain(html: str) -> str:
    """HTML -> its text on one line."""
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()


# ── Stock Results Calendar ─────────────────────────────────────────────────

_RESULT_WORDS = ("financial result", "quarterly result", "audited result",
                 "unaudited result", "results")


def _classify_purpose(purpose: str) -> str:
    """Board-meeting purpose text -> the chip the UI shows."""
    low = (purpose or "").lower()
    if any(word in low for word in _RESULT_WORDS):
        return "Stock Results"
    if "dividend" in low:
        return "Dividend"
    if "bonus" in low:
        return "Bonus"
    if "split" in low or "sub-division" in low or "subdivision" in low:
        return "Split"
    if "buyback" in low or "buy back" in low:
        return "Buyback"
    if "rights" in low:
        return "Rights"
    return "Board Meeting"


def _classify_subject(subject: str) -> str:
    """Corporate-action subject text -> the chip the UI shows."""
    low = (subject or "").lower()
    if "bonus" in low:
        return "Bonus"
    if "split" in low or "sub-division" in low or "subdivision" in low:
        return "Split"
    if "rights" in low:
        return "Rights"
    if "buyback" in low or "buy back" in low:
        return "Buyback"
    if "dividend" in low:
        return "Dividend"
    if "demerger" in low:
        return "Demerger"
    if "amalgamation" in low or "merger" in low or "scheme of arrangement" in low:
        return "Merger"
    return "Corporate Action"


def _quarter_label(period_end: date) -> str:
    """The Indian FY quarter that ends on this day: 31 Dec 2026 -> 'Q3 FY 26-27'."""
    fy = period_end.year if period_end.month >= 4 else period_end.year - 1
    return f"Q{(period_end.month - 4) % 12 // 3 + 1} FY {fy % 100:02d}-{(fy + 1) % 100:02d}"


def _fy_quarter(meeting: date) -> str:
    """The quarter normally reported at a results meeting held on ``meeting``.

    Q1 (Apr-Jun) is reported in Jul-Aug, Q2 in Oct-Nov, Q3 in Jan-Feb, Q4 and the
    year in Apr-May: always the last quarter that had ended by then.
    """
    ended = date(meeting.year, (meeting.month - 1) // 3 * 3 + 1, 1) - timedelta(days=1)
    return _quarter_label(ended)


_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_QUARTER_ENDS = {(3, 31), (6, 30), (9, 30), (12, 31)}
_DAY_IN_TEXT = re.compile(
    r"(?P<m1>[a-z]{3,9})\.?\s+(?P<d1>\d{1,2})(?:st|nd|rd|th)?\s*,?\s*(?P<y1>20\d\d)"
    r"|(?P<d2>\d{1,2})(?:st|nd|rd|th)?\s+(?:day\s+of\s+)?(?P<m2>[a-z]{3,9})\.?\s*,?\s*(?P<y2>20\d\d)"
    r"|(?P<d3>\d{1,2})[./-](?P<m3>\d{1,2})[./-](?P<y3>20\d\d)", re.I)


def _reported_quarter(text: str, meeting: date) -> str:
    """The quarter the company says it will report; a late filer's is not the usual one."""
    ends = []
    for hit in _DAY_IN_TEXT.finditer(text or ""):
        g = hit.groupdict()
        month = int(g["m3"]) if g["m3"] else _MONTHS.get((g["m1"] or g["m2"])[:3].lower())
        day, year = int(g["d1"] or g["d2"] or g["d3"]), int(g["y1"] or g["y2"] or g["y3"])
        if (month, day) in _QUARTER_ENDS:
            end = date(year, month, day)
            if timedelta(0) <= meeting - end <= timedelta(days=400):
                ends.append(end)
    return _quarter_label(max(ends)) if ends else _fy_quarter(meeting)


def _event_rows(events: list[dict]) -> list[dict]:
    """NSE board meetings -> one row per company, day and kind of event."""
    rows: dict[tuple, dict] = {}
    for raw in events:
        symbol = str(_first(raw, "symbol", "Symbol") or "").strip().upper()
        when = _parse_any(_first(raw, "date", "meetingdate", "bm_date", "Date"))
        if not symbol or not when:
            continue
        purpose = str(_first(raw, "purpose", "bm_purpose", "Purpose") or "").strip()
        desc = str(_first(raw, "bm_desc", "description", "attachmentText") or "").strip()
        event = _classify_purpose(purpose or desc)
        key = (symbol, when, event)
        row = rows.get(key)
        if row is None:
            rows[key] = row = {
                "id": _row_id("ev", symbol, when, event),
                "date_iso": when.isoformat(),
                "symbol": symbol,
                "company": str(_first(raw, "company", "comp", "companyName") or symbol).strip(),
                "event": event,
                "purpose": purpose or None,
                "source": "NSE Event Calendar",
                "_quarter": _reported_quarter(desc, when),
                "_also": [],
                "_text": desc or purpose,
            }
        elif len(desc) > len(row["_text"]):
            row["_text"] = desc         # NSE lists some meetings twice, once with less text
        for item in purpose.split("/"):
            item = item.strip()
            if (item and _classify_purpose(item) != event and "other business" not in item.lower()
                    and item not in row["_also"]):
                row["_also"].append(item)

    for row in rows.values():
        quarter, also, text = row.pop("_quarter"), row.pop("_also"), row.pop("_text")
        if row["event"] == "Stock Results":
            row["details"] = " · ".join([quarter, *also])
        else:
            row["details"] = (text or row["event"])[:200]
    return list(rows.values())


# Shares and units people trade; NSE's list also has the interest dates of bonds.
_SHARE_SERIES = re.compile(r"EQ|BE|BZ|SM|ST|SZ|IV|RR|E\d")
_DEBT_SUBJECT = re.compile(r"interest payment|redemption|repayment", re.I)


def _action_rows(actions: list[dict]) -> list[dict]:
    """NSE corporate actions -> rows on their ex-date."""
    rows: dict[tuple, dict] = {}
    for raw in actions:
        symbol = str(_first(raw, "symbol", "Symbol") or "").strip().upper()
        when = _parse_any(_first(raw, "exDate", "ex_date", "exdate", "recDate"))
        subject = str(_first(raw, "subject", "purpose", "Subject") or "").strip()
        series = str(_first(raw, "series") or "EQ").strip().upper()
        if not symbol or not when or not _SHARE_SERIES.fullmatch(series) or _DEBT_SUBJECT.match(subject):
            continue
        event = _classify_subject(subject)
        rows.setdefault((symbol, when, subject.lower()), {
            "id": _row_id("ca", symbol, when, subject.lower()),
            "date_iso": when.isoformat(),
            "symbol": symbol,
            "company": str(_first(raw, "comp", "company", "companyName") or symbol).strip(),
            "event": event,
            "details": subject[:200] or event,
            "ex_date": when.isoformat(),
            "record_date": (_parse_any(_first(raw, "recDate", "rec_date")) or when).isoformat(),
            "source": "NSE Corporate Actions",
        })
    return list(rows.values())


def _build_stock_rows(events: list[dict], actions: list[dict], frm: date, to: date) -> list[dict]:
    rows = _in_range(_event_rows(events) + _action_rows(actions), frm, to)
    return [_with_company_facts(r) for r in sorted(rows, key=lambda r: (r["date_iso"], r["symbol"]))]


def _with_company_facts(row: dict, fno: frozenset[str] | None = None) -> dict:
    """Date label, sector and F&O flag, worked out when the row is served so that a list
    kept for days follows today's F&O list."""
    sector, liquid, is_nifty = _enrich_symbol(row["symbol"])
    return {
        **row,
        "date": _pretty(date.fromisoformat(row["date_iso"])),
        "stock_name": f"{row['company']} ({row['symbol']})",
        "sector": sector,
        "liquid": row["symbol"] in fno if fno else liquid,
        "is_nifty": is_nifty,
    }


# Days around today that are always kept ready, so any usual range is one copy for
# everybody instead of a call to NSE per range.
KEEP_PAST, KEEP_AHEAD = 35, 120


async def _nse(path: str, page: str) -> Any:
    data = await nse_client.fetch_json(path, referer=f"{nse_client.NSE_BASE}/{page}")
    if data is None:
        raise SourceDown("NSE is not answering our server", wait=nse_client.retry_in())
    return data


async def _nse_list(path: str, page: str, frm: date, to: date) -> list[dict]:
    raw = await _nse(f"{path}?index=equities&from_date={frm:%d-%m-%Y}&to_date={to:%d-%m-%Y}", page)
    rows = raw if isinstance(raw, list) else raw.get("data") if isinstance(raw, dict) else None
    if not isinstance(rows, list):
        raise SourceDown("NSE sent an answer we cannot read")
    return rows


async def _fetch_event_calendar(frm: date, to: date) -> list[dict]:
    """NSE board-meeting / event calendar."""
    return _event_rows(await _nse_list(
        "/api/event-calendar", "companies-listing/corporate-filings-event-calendar", frm, to))


async def _fetch_corporate_actions(frm: date, to: date) -> list[dict]:
    """NSE corporate actions — dividend, split, bonus, rights, buyback."""
    return _action_rows(await _nse_list(
        "/api/corporates-corporateActions", "companies-listing/corporate-filings-actions", frm, to))


def _kept_days() -> tuple[date, date]:
    today = _today()
    return today - timedelta(days=KEEP_PAST), today + timedelta(days=KEEP_AHEAD)


async def _kept(fetch) -> list[dict]:
    rows = await fetch(*_kept_days())
    if not rows:        # four months without one event does not happen
        raise SourceDown("NSE sent an empty list")
    return rows


EVENTS = SavedFeed("nse_events", "NSE board meetings", lambda: _kept(_fetch_event_calendar), 3600, 300)
ACTIONS = SavedFeed("nse_actions", "NSE corporate actions", lambda: _kept(_fetch_corporate_actions), 3 * 3600, 300)

# Older ranges a reader picks by hand: (from, to) -> (expires, rows)
_older: dict[tuple[date, date], tuple[float, list[dict]]] = {}


async def _older_rows(frm: date, to: date) -> list[dict]:
    hit = _older.get((frm, to))
    if hit and hit[0] > time.monotonic():
        return hit[1]
    rows = await _fetch_event_calendar(frm, to) + await _fetch_corporate_actions(frm, to)
    while len(_older) >= 8:
        _older.pop(next(iter(_older)))
    _older[(frm, to)] = (time.monotonic() + 6 * 3600, rows)
    return rows


def _asked_range(from_date: str, to_date: str) -> tuple[date, date]:
    frm = _parse_iso(from_date) or _today()
    to = _parse_iso(to_date) or frm + timedelta(days=45)
    return (frm, to) if frm <= to else (to, frm)


async def get_stock_calendar(from_date: str, to_date: str, event_type: str | None = None,
                             fno: frozenset[str] | None = None) -> tuple[list[dict], list[dict]]:
    """-> (rows sorted by day and symbol, the state of each source)."""
    frm, to = _asked_range(from_date, to_date)
    for feed in (EVENTS, ACTIONS):
        await feed.ready()
    rows = _in_range(EVENTS.rows + ACTIONS.rows, frm, to)
    sources = [EVENTS.status(), ACTIONS.status()]

    first_kept = _kept_days()[0]
    if frm < first_kept:
        last = min(to, first_kept - timedelta(days=1))
        try:
            rows += await _older_rows(max(frm, last - timedelta(days=180)), last)
        except SourceDown as exc:
            sources.append({"name": f"NSE events before {_pretty(first_kept)}", "state": "down",
                            "as_of": None, "reason": str(exc), "retry_in": round(exc.wait) or None})

    wanted = (event_type or "all").lower()
    unique = {r["id"]: r for r in rows if wanted in ("all", "", r["event"].lower())}
    out = [_with_company_facts(r, fno) for r in unique.values()]
    out.sort(key=lambda r: (r["date_iso"], not r["liquid"], r["symbol"]))
    return out, sources


# ── Holiday Calendar ───────────────────────────────────────────────────────

# NSE segment code / Upstox exchange code -> the segment a trader knows
_NSE_SEGMENT = {"CM": "Equity", "FO": "F&O", "CD": "Currency", "COM": "Commodity"}
_UPSTOX_SEGMENT = {"NSE": "Equity", "NFO": "F&O", "CDS": "Currency", "MCX": "Commodity", "NSCOM": "Commodity"}


def _holiday_row(when: date, name: str, segments: set[str], source: str, note: str | None = None) -> dict:
    closed = [s for s in ("Equity", "F&O", "Currency", "Commodity") if s in segments]
    both = {"Equity", "F&O"} <= segments
    return {
        "id": f"hol-{when.isoformat()}",
        "date": _pretty(when),
        "date_iso": when.isoformat(),
        "name": name,
        "details": note or name,
        "note": note,
        "segments": closed,
        "exchange": "BOTH" if both else ", ".join(closed),
        "equity_closed": "Equity" in segments,
        "weekend": when.weekday() >= 5,
        "sector": "Holiday",
        "event": "Holiday",
        "liquid": True,
        "source": source,
    }


def _nse_holiday_rows(raw: dict) -> list[dict]:
    names: dict[date, str] = {}
    notes: dict[date, str] = {}
    segments: dict[date, set[str]] = {}
    # NSE also lists its debt, lending and gold-receipt desks; this page is not about them
    for code, segment in _NSE_SEGMENT.items():
        for row in raw.get(code) or []:
            when = _parse_any(_first(row, "tradingDate", "trading_date", "date"))
            if not when:
                continue
            if segment == "Commodity":
                morning = str(row.get("morning_session") or "").lower()
                if morning == "open":
                    continue    # shut in the evening only
                if str(row.get("evening_session") or "").lower() == "open":
                    notes.setdefault(when, "Commodity opens for the evening session")
            name = str(_first(row, "description", "name", "Description") or "").strip()
            if name.endswith("*"):      # NSE's own footnote mark
                notes[when] = "Muhurat trading is held; the exchange announces the time"
            names.setdefault(when, name.strip(" *"))
            segments.setdefault(when, set()).add(segment)
    return [_holiday_row(d, names[d], segments[d], "NSE Holiday Master", notes.get(d)) for d in sorted(segments)]


def _upstox_holiday_rows(raw: dict) -> list[dict]:
    out = []
    for row in raw.get("data") or []:
        when = _parse_any(row.get("date"))
        shut = {_UPSTOX_SEGMENT[x] for x in row.get("closed_exchanges") or [] if x in _UPSTOX_SEGMENT}
        note = None
        hours = {x.get("exchange"): x for x in row.get("open_exchanges") or []}
        if row.get("holiday_type") == "SPECIAL_TIMING" and "NSE" in hours:
            start, end = (datetime.fromtimestamp(hours["NSE"][k] / 1000, IST) for k in ("start_time", "end_time"))
            note = f"Special session {start:%H:%M} – {end:%H:%M}"
        elif hours.get("MCX") and "Equity" in shut:
            note = "Commodity opens for the evening session"
        if when and (shut or note):
            out.append(_holiday_row(when, str(row.get("description") or "").strip(), shut, "Upstox", note))
    return sorted(out, key=lambda r: r["date_iso"])


async def _fetch_holidays() -> list[dict]:
    """NSE's own list; while it refuses us the broker's public copy (asked again every day,
    a holiday can be moved), unless we still have NSE's own for the days ahead."""
    try:
        raw = await _nse("/api/holiday-master?type=trading", "resources/exchange-communication-holidays")
        rows = _nse_holiday_rows(raw) if isinstance(raw, dict) else []
        if rows:
            return rows
        raise SourceDown("NSE sent an empty list")
    except SourceDown as nse:
        if any(r["date_iso"] >= _today().isoformat() and r["source"] != "Upstox" for r in HOLIDAYS.rows):
            raise
        try:
            rows = _upstox_holiday_rows((await _get("https://api.upstox.com/v2/market/holidays", OUR_UA)).json())
        except (SourceDown, ValueError) as exc:
            raise SourceDown(f"{nse}; the broker's list: {exc}", wait=nse.wait) from exc
        if not rows:
            raise
        logger.info("holidays: %s, using the list published by Upstox (%d rows)", nse, len(rows))
        return rows


HOLIDAYS = SavedFeed("holidays", "Trading holidays", _fetch_holidays, 24 * 3600,
                     on_rows=lambda: set_holidays(map(date.fromisoformat, closed_days())))


async def get_holidays(year: int | None = None) -> tuple[list[dict], list[dict]]:
    """-> (trading holidays by day, the state of the source)."""
    await HOLIDAYS.ready()
    rows = [r for r in HOLIDAYS.rows if not year or r["date_iso"].startswith(f"{year}-")]
    return rows, [HOLIDAYS.status()]


def closed_days() -> dict[str, str]:
    """Days the stock market is shut -> the holiday's name, from the kept list.

    A Muhurat day counts: Upstox lists it by its one special hour, not as closed.
    """
    return {r["date_iso"]: r["name"] for r in HOLIDAYS.rows
            if r.get("equity_closed") or (r.get("note") or "").startswith("Special session")}


async def not_a_holiday(day: date) -> None:
    """Stocks trade on `day` although it is listed: the exchange moved the holiday."""
    logger.warning("holidays: %s is listed, but stocks are trading: taken off the list", day)
    await HOLIDAYS.correct([r for r in HOLIDAYS.rows if r["date_iso"] != day.isoformat()])


# ── Economic Calendar ──────────────────────────────────────────────────────
# Official release schedules. Each source is independent: if one is down the others
# still fill the tab.

_IMPACT_LOW = re.compile(
    r"by (state|county|metropolitan)|puerto rico|satellite|experimental|prototype|veterans|"
    r"state employment|state job|county employment|foreign-born|characteristics", re.I)
_IMPACT_HIGH = re.compile(
    r"consumer price index|employment situation|\bfomc\b.*decision|gross domestic product|"
    r"personal income and outlays|monetary policy|repo rate|producer price index|nonfarm|interest rate", re.I)
_IMPACT_MED = re.compile(
    r"retail|\btrade\b|industrial production|housing|jobless|job openings|durable goods|\bpmi\b|"
    r"employment cost|import and export price|corporate profits|international transactions|fomc", re.I)


def _econ_impact(title: str) -> str:
    if _IMPACT_LOW.search(title):
        return "Low"
    if _IMPACT_HIGH.search(title):
        return "High"
    return "Medium" if _IMPACT_MED.search(title) else "Low"


def _econ_row(when: date, title: str, country: str, source: str,
              time_str: str | None = None, details: str | None = None) -> dict:
    return {
        "id": _row_id("ec", country, when, title),
        "date": _pretty(when),
        "date_iso": when.isoformat(),
        "time": time_str,
        "event": title[:160],
        "country": country,
        "category": "Macro",
        "sector": "Macro",
        "impact": _econ_impact(title),
        "details": details or title[:200],
        "forecast": None,
        "previous": None,
        "actual": None,
        "liquid": True,
        "source": source,
    }


def _us_row(moment: datetime, title: str, source: str, note: str = "") -> dict:
    """A US release at ``moment``, on its IST day and time: 2 pm in Washington is 00:30 the next day."""
    ist, us = moment.astimezone(IST), moment.astimezone(US_EASTERN)
    there = f"{us:%I:%M %p} US Eastern, {us.day} {us:%b}".lstrip("0")
    return _econ_row(ist.date(), title, "US", source, f"{ist:%H:%M}", " · ".join(filter(None, [note, there])))


async def _fetch_bls() -> list[dict]:
    """US Bureau of Labor Statistics release schedule (iCalendar): CPI, jobs, PPI ..."""
    text = (await _get("https://www.bls.gov/schedule/news_release/bls.ics", OUR_UA)).text
    text = re.sub(r"\r?\n[ \t]", "", text)       # long lines are folded
    rows = []
    for block in text.split("BEGIN:VEVENT")[1:]:
        start = re.search(r"DTSTART[^:\r\n]*:(\d{8})(?:T(\d{6})(Z?))?", block)
        summary = re.search(r"SUMMARY[^:\r\n]*:(.+)", block)
        if not start or not summary:
            continue
        title = re.sub(r"\\([,;\\])", r"\1", summary.group(1)).strip()
        day, clock, utc = start.groups()
        try:
            if clock:
                moment = datetime.strptime(day + clock, "%Y%m%d%H%M%S")
                moment = moment.replace(tzinfo=ZoneInfo("UTC") if utc else US_EASTERN)
                rows.append(_us_row(moment, title, "US BLS"))
            else:
                rows.append(_econ_row(datetime.strptime(day, "%Y%m%d").date(), title, "US", "US BLS"))
        except ValueError:
            continue
    if not rows:
        raise SourceDown("the calendar file has no events")
    return rows


async def _fetch_bea() -> list[dict]:
    """US Bureau of Economic Analysis release dates (JSON): GDP, PCE inflation, trade ..."""
    raw = (await _get("https://apps.bea.gov/API/signup/release_dates.json", OUR_UA)).json()
    rows = {}
    for title, entry in raw.items():
        for stamp in (entry.get("release_dates") or []) if isinstance(entry, dict) else []:
            note = "PCE inflation" if title == "Personal Income and Outlays" else ""
            row = _us_row(datetime.fromisoformat(stamp), title, "US BEA", note)
            rows[row["id"]] = row
    if not rows:
        raise SourceDown("the release list is empty")
    return list(rows.values())


_FOMC_ROW = re.compile(
    r'fomc-meeting__month[^>]*>(.*?)</div>.*?fomc-meeting__date[^>]*>(.*?)</div>(.*?)'
    r'(?=fomc-meeting__month|\Z)', re.S)


def _fomc_rows(html: str) -> list[dict]:
    """The decision of every scheduled FOMC meeting on the Fed's calendar page."""
    years = list(re.finditer(r"(\d{4})\s+FOMC\s+Meetings", html))
    rows = []
    for i, head in enumerate(years):
        panel = html[head.end(): years[i + 1].start() if i + 1 < len(years) else len(html)]
        for month_html, date_html, rest in _FOMC_ROW.findall(panel):
            label = _plain(date_html)
            month = _MONTHS.get(_plain(month_html).split("/")[-1].strip()[:3].lower())
            days = re.match(r"(?:\d{1,2}\s*[-–]\s*)?(\d{1,2})", label)
            if not month or not days or re.search(r"notation|cancel|unscheduled", label, re.I):
                continue
            try:    # the decision comes at 2 pm on the last day of the meeting
                moment = datetime(int(head.group(1)), month, int(days.group(1)), 14, tzinfo=US_EASTERN)
            except ValueError:
                continue
            if "strategy meeting" in _plain(rest).lower():
                rows.append(_us_row(moment, "FOMC Strategy Meeting", "US Federal Reserve", "No rate decision"))
            else:
                rows.append(_us_row(moment, "FOMC Interest Rate Decision", "US Federal Reserve",
                                    "Statement with new projections" if "*" in label else "Policy statement"))
    return rows


async def _fetch_fomc() -> list[dict]:
    rows = _fomc_rows((await _get("https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm")).text)
    if not rows:
        raise SourceDown("no meeting found on the page")
    return rows


_MONTH = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
_AND = r"\s*(?:,|and|to|&|-|–)\s*"
_DAYS = rf"\d{{1,2}}(?:{_AND}\d{{1,2}})*"
_MPC_DAYS = re.compile(rf"(?P<before>{_MONTH}\s+{_DAYS}{_AND})?(?P<month>{_MONTH})\s+(?P<days>{_DAYS})"
                       r"\s*,?\s*(?P<year>20\d\d)", re.I)


def _mpc_rows(html: str) -> list[dict]:
    """RBI's own list of policy meetings: 'February 3, 4 and 5, 2027' -> a row on the last day."""
    text = _plain(html)
    rows = {}
    for head in re.finditer(r"Meeting Schedule of the Monetary Policy Committee", text, re.I):
        for hit in _MPC_DAYS.finditer(text[head.end(): head.end() + 900]):
            days = re.findall(r"\d+", hit["days"])
            if len(days) < 2 and not hit["before"]:
                continue        # one day: the date of the press release, not a meeting
            when = date(int(hit["year"]), _MONTHS[hit["month"][:3].lower()], int(days[-1]))
            row = _econ_row(when, "RBI Monetary Policy Decision", "IN", "RBI", None,
                            f"Meeting on {hit[0]}; the decision comes on the last day")
            rows[row["id"]] = row
    return list(rows.values())


async def _fetch_mpc() -> list[dict]:
    rows = _mpc_rows((await _get("https://www.rbi.org.in/Scripts/Annualpolicy.aspx")).text)
    if not rows:
        raise SourceDown("no meeting schedule on the page")
    return rows


async def _fetch_rbi_releases() -> list[dict]:
    """RBI press releases on policy; the daily auction and penalty notices are left out."""
    import xml.etree.ElementTree as ET
    from email.utils import parsedate_to_datetime

    try:
        channel = ET.fromstring((await _get("https://www.rbi.org.in/pressreleases_rss.xml")).text).find("channel")
    except ET.ParseError as exc:
        raise SourceDown("the feed is not readable") from exc
    rows = []
    for entry in channel.findall("item") if channel is not None else []:
        title = _plain(entry.findtext("title") or "")
        try:
            moment = parsedate_to_datetime(entry.findtext("pubDate") or "")
        except (TypeError, ValueError):
            continue
        if title and _econ_impact(title) == "High":
            day = moment.astimezone(IST).date() if moment.tzinfo else moment.date()
            rows.append(_econ_row(day, title, "IN", "RBI", None, "RBI press release"))
    return rows


HALF_DAY = 12 * 3600
ECONOMIC = [
    SavedFeed("econ_mpc", "RBI policy meetings", _fetch_mpc, HALF_DAY),
    SavedFeed("econ_rbi", "RBI press releases", _fetch_rbi_releases, 2 * 3600),
    SavedFeed("econ_fomc", "US Federal Reserve", _fetch_fomc, HALF_DAY),
    SavedFeed("econ_bls", "US BLS (CPI, jobs)", _fetch_bls, HALF_DAY, 3600),
    SavedFeed("econ_bea", "US BEA (GDP, PCE)", _fetch_bea, HALF_DAY),
]
_provider_rows: dict[tuple[date, date], tuple[float, list[dict]]] = {}


async def _provider_economic_calendar(frm: date, to: date) -> list[dict] | None:
    """Hook for a keyed provider, used instead of the schedules when configured.

    Set ECON_CALENDAR_PROVIDER=fmp and FMP_API_KEY=... (or
    ECON_CALENDAR_PROVIDER=tradingeconomics and TRADING_ECONOMICS_KEY=...)
    on the service and this takes over; no code change needed.
    """
    provider = (os.getenv("ECON_CALENDAR_PROVIDER") or "").strip().lower()
    if not provider:
        return None
    hit = _provider_rows.get((frm, to))
    if hit and hit[0] > time.monotonic():
        return hit[1]

    import httpx

    if provider == "fmp":
        key = os.getenv("FMP_API_KEY")
        if not key:
            logger.warning("ECON_CALENDAR_PROVIDER=fmp but FMP_API_KEY is unset")
            return None
        url = ("https://financialmodelingprep.com/api/v3/economic_calendar"
               f"?from={frm}&to={to}&apikey={key}")
    elif provider in ("tradingeconomics", "te"):
        key = os.getenv("TRADING_ECONOMICS_KEY")
        if not key:
            logger.warning("ECON_CALENDAR_PROVIDER=te but TRADING_ECONOMICS_KEY is unset")
            return None
        url = f"https://api.tradingeconomics.com/calendar/country/all/{frm}/{to}?c={key}&f=json"
    else:
        logger.warning("Unknown ECON_CALENDAR_PROVIDER=%r", provider)
        return None

    try:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(url)
        if resp.status_code != 200:
            logger.warning("Econ provider %s HTTP %s", provider, resp.status_code)
            return None
        payload = resp.json()
    except Exception as exc:
        logger.warning("Econ provider %s failed: %s", provider, type(exc).__name__)
        return None

    rows: list[dict] = []
    for item in payload if isinstance(payload, list) else []:
        when = _parse_any(_first(item, "date", "Date"))
        title = str(_first(item, "event", "Event", "Category") or "").strip()
        if not when or not title or not (frm <= when <= to):
            continue
        country = str(_first(item, "country", "Country") or "").strip()[:20] or "—"
        row = _econ_row(when, title, country, f"provider:{provider}")
        row["forecast"] = _first(item, "estimate", "Forecast", "forecast")
        row["previous"] = _first(item, "previous", "Previous")
        row["actual"] = _first(item, "actual", "Actual")
        row["impact"] = str(_first(item, "impact", "Importance") or row["impact"]).title()
        rows.append(row)
    logger.info("Econ provider %s: %d events", provider, len(rows))
    _provider_rows.clear()
    _provider_rows[(frm, to)] = (time.monotonic() + 6 * 3600, rows)
    return rows


async def get_economic_calendar(from_date: str, to_date: str) -> tuple[list[dict], list[dict]]:
    """-> (rows by day and time, the state of each source)."""
    frm, to = _asked_range(from_date, to_date)
    rows = await _provider_economic_calendar(frm, to)
    if rows is None:
        await asyncio.gather(*(feed.ready(8.0) for feed in ECONOMIC))
        rows = _in_range([r for feed in ECONOMIC for r in feed.rows], frm, to)
        sources = [feed.status() for feed in ECONOMIC]
    else:
        sources = [{"name": "Data provider", "state": "ok", "as_of": None, "reason": None, "retry_in": None}]

    unique = {(r["date_iso"], r["event"].lower()[:80]): r for r in reversed(rows)}
    return sorted(unique.values(), key=lambda r: (r["date_iso"], r["time"] or "", r["event"])), sources


# ── all of them ────────────────────────────────────────────────────────────

FEEDS = {"stocks": [EVENTS, ACTIONS], "holidays": [HOLIDAYS], "economic": ECONOMIC}


def _all_feeds() -> list[SavedFeed]:
    return [feed for feeds in FEEDS.values() for feed in feeds]


async def refresh(calendar: str | None = None) -> list[dict]:
    """The Refresh button: ask the sources of one calendar (or all) again. The rows on
    screen stay until a newer answer is there."""
    feeds = FEEDS.get(calendar or "") or _all_feeds()
    for feed in feeds:
        await feed.refresh_for_reader()
    return [feed.status() for feed in feeds]


async def keep_fresh() -> None:
    await _keep_fresh(_all_feeds())


def forget() -> None:
    """Drop everything kept in memory (tests)."""
    for feed in _all_feeds():
        feed.reset()
    set_holidays(())
    _older.clear()
    _provider_rows.clear()
