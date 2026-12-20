"""Corporate-event, holiday and macro-economic calendars.

Everything here is fetched live from public sources; nothing is hardcoded.

  Stock Results Calendar  NSE /api/event-calendar (board meetings, incl.
                          financial results) merged with
                          /api/corporates-corporateActions (dividend,
                          split, bonus, rights, buyback…).
  Holiday Calendar        NSE /api/holiday-master?type=trading.
  Economic Calendar       Free public release schedules — US BLS iCalendar,
                          Federal Reserve FOMC calendar, RBI press releases.
                          A paid provider can be dropped in later by setting
                          ECON_CALENDAR_PROVIDER + its API key; see
                          ``_provider_economic_calendar``.

Rows are enriched from data/sector_map.json (sector + F&O liquidity) and
from the live orchestrator price map, so no price is ever invented.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.services import nse_client

logger = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))

# ── cache ──────────────────────────────────────────────────────────────────
_cache: dict[str, tuple[float, Any]] = {}
_CAL_TTL = 3600 * 3      # corporate events move slowly — 3 h
_HOLIDAY_TTL = 3600 * 24  # holidays change once a year
_ECON_TTL = 3600 * 6


def _cache_get(key: str) -> Any | None:
    hit = _cache.get(key)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    return None


def _cache_set(key: str, value: Any, ttl: int) -> None:
    _cache[key] = (time.monotonic() + ttl, value)


def invalidate() -> None:
    _cache.clear()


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


def _enrich_symbol(symbol: str) -> tuple[str | None, bool, bool]:
    """-> (display sector, is_liquid, is_nifty) for an NSE symbol."""
    row = _sector_map().get((symbol or "").upper())
    if not row:
        return None, False, False
    raw = (row.get("sector") or "").upper()
    return _SECTOR_LABEL.get(raw, raw.title() or None), bool(row.get("is_liquid")), bool(row.get("is_nifty"))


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
    if "amalgamation" in low or "merger" in low or "scheme of arrangement" in low:
        return "Merger"
    return "Corporate Action"


def _fy_quarter(meeting: date) -> str:
    """Indian FY quarter being reported at a results meeting held on `meeting`.

    Q1 (Apr-Jun) is reported in Jul-Aug, Q2 in Oct-Nov, Q3 in Jan-Feb,
    Q4/annual in Apr-May. Labelled the way Sensibull does: 'Q3 FY 26-27'.
    """
    m, y = meeting.month, meeting.year
    if m in (7, 8, 9):
        quarter, fy_start = "Q1", y
    elif m in (10, 11, 12):
        quarter, fy_start = "Q2", y
    elif m in (1, 2, 3):
        quarter, fy_start = "Q3", y - 1
    else:
        quarter, fy_start = "Q4", y - 1
    return f"{quarter} FY {fy_start % 100:02d}-{(fy_start + 1) % 100:02d}"


async def _fetch_event_calendar(frm: date, to: date) -> list[dict]:
    """NSE board-meeting / event calendar."""
    raw = await nse_client.fetch_json(
        f"/api/event-calendar?index=equities&from_date={frm:%d-%m-%Y}&to_date={to:%d-%m-%Y}",
        referer="https://www.nseindia.com/companies-listing/corporate-filings-event-calendar",
    )
    rows = raw if isinstance(raw, list) else (raw or {}).get("data") or []
    if rows:
        logger.info("NSE event-calendar: %d rows, keys=%s", len(rows), sorted(rows[0].keys()))
    else:
        logger.warning("NSE event-calendar returned no rows for %s..%s", frm, to)
    return rows if isinstance(rows, list) else []


async def _fetch_corporate_actions(frm: date, to: date) -> list[dict]:
    """NSE corporate actions — dividend, split, bonus, rights, buyback."""
    raw = await nse_client.fetch_json(
        f"/api/corporates-corporateActions?index=equities"
        f"&from_date={frm:%d-%m-%Y}&to_date={to:%d-%m-%Y}",
        referer="https://www.nseindia.com/companies-listing/corporate-filings-actions",
    )
    rows = raw if isinstance(raw, list) else (raw or {}).get("data") or []
    if rows:
        logger.info("NSE corporate-actions: %d rows, keys=%s", len(rows), sorted(rows[0].keys()))
    else:
        logger.warning("NSE corporate-actions returned no rows for %s..%s", frm, to)
    return rows if isinstance(rows, list) else []


def _price_fields(symbol: str, last_prices: dict | None, pct_changes: dict | None) -> dict:
    """Live price + change for a symbol, or nulls when we have no tick."""
    price = (last_prices or {}).get(symbol)
    pct = (pct_changes or {}).get(symbol)
    return {
        "price": round(float(price), 2) if isinstance(price, (int, float)) else None,
        "change_pct": round(float(pct), 2) if isinstance(pct, (int, float)) else None,
    }


async def get_stock_calendar(
    from_date: str,
    to_date: str,
    event_type: str | None = None,
    last_prices: dict | None = None,
    pct_changes: dict | None = None,
) -> list[dict]:
    frm = _parse_iso(from_date) or date.today()
    to = _parse_iso(to_date) or (frm + timedelta(days=45))

    cache_key = f"stock:{frm}:{to}"
    rows = _cache_get(cache_key)
    if rows is None:
        events = await _fetch_event_calendar(frm, to)
        actions = await _fetch_corporate_actions(frm, to)
        rows = _build_stock_rows(events, actions, frm, to)
        # Only cache a real answer; an empty result should be retried soon.
        if rows:
            _cache_set(cache_key, rows, _CAL_TTL)

    out = []
    for row in rows:
        enriched = dict(row)
        enriched.update(_price_fields(row["symbol"], last_prices, pct_changes))
        out.append(enriched)

    if event_type and event_type.lower() not in ("all", ""):
        wanted = event_type.lower()
        out = [r for r in out if r["event"].lower() == wanted]
    return out


def _build_stock_rows(events: list[dict], actions: list[dict],
                      frm: date, to: date) -> list[dict]:
    rows: list[dict] = []
    seen: set[tuple] = set()

    for row in events:
        symbol = (_first(row, "symbol", "Symbol") or "").strip().upper()
        when = _parse_any(_first(row, "date", "meetingdate", "bm_date", "Date"))
        if not symbol or not when or not (frm <= when <= to):
            continue
        purpose = str(_first(row, "purpose", "bm_purpose", "Purpose") or "").strip()
        desc = str(_first(row, "bm_desc", "description", "attachmentText") or "").strip()
        event = _classify_purpose(purpose or desc)
        company = str(_first(row, "company", "comp", "companyName") or symbol).strip()
        sector, liquid, is_nifty = _enrich_symbol(symbol)

        if event == "Stock Results":
            details = _fy_quarter(when)
        else:
            details = (desc or purpose or event)[:160]

        key = (symbol, when, event, details)
        if key in seen:
            continue
        seen.add(key)

        rows.append({
            "id": f"ev-{symbol}-{when:%Y%m%d}-{event.replace(' ', '').lower()}",
            "date": _pretty(when),
            "date_iso": when.isoformat(),
            "symbol": symbol,
            "stock_name": f"{company} ({symbol})",
            "event": event,
            "details": details,
            "purpose": purpose or None,
            "sector": sector,
            "liquid": liquid,
            "is_nifty": is_nifty,
            "source": "NSE Event Calendar",
        })

    for row in actions:
        symbol = (_first(row, "symbol", "Symbol") or "").strip().upper()
        when = _parse_any(_first(row, "exDate", "ex_date", "exdate", "recDate"))
        if not symbol or not when or not (frm <= when <= to):
            continue
        subject = str(_first(row, "subject", "purpose", "Subject") or "").strip()
        event = _classify_subject(subject)
        company = str(_first(row, "comp", "company", "companyName") or symbol).strip()
        sector, liquid, is_nifty = _enrich_symbol(symbol)

        key = (symbol, when, event, subject[:160])
        if key in seen:
            continue
        seen.add(key)

        rows.append({
            "id": f"ca-{symbol}-{when:%Y%m%d}-{event.replace(' ', '').lower()}",
            "date": _pretty(when),
            "date_iso": when.isoformat(),
            "symbol": symbol,
            "stock_name": f"{company} ({symbol})",
            "event": event,
            "details": subject[:160] or event,
            "ex_date": when.isoformat(),
            "record_date": (_parse_any(_first(row, "recDate", "rec_date")) or when).isoformat(),
            "sector": sector,
            "liquid": liquid,
            "is_nifty": is_nifty,
            "source": "NSE Corporate Actions",
        })

    rows.sort(key=lambda r: (r["date_iso"], r["symbol"]))
    return rows


# ── Holiday Calendar ───────────────────────────────────────────────────────

async def get_holidays(year: int | None = None) -> list[dict]:
    cache_key = f"holidays:{year or 'all'}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    raw = await nse_client.fetch_json(
        "/api/holiday-master?type=trading",
        referer="https://www.nseindia.com/resources/exchange-communication-holidays",
    )
    if not isinstance(raw, dict):
        logger.warning("NSE holiday-master unavailable")
        return []

    # Segment -> rows. CM = capital market (equity), FO = derivatives.
    by_date: dict[str, dict] = {}
    for segment, rows in raw.items():
        if not isinstance(rows, list):
            continue
        for row in rows:
            when = _parse_any(_first(row, "tradingDate", "trading_date", "date"))
            if not when:
                continue
            if year and when.year != year:
                continue
            key = when.isoformat()
            entry = by_date.setdefault(key, {
                "id": f"hol-{key}",
                "date": _pretty(when),
                "date_iso": key,
                "name": str(_first(row, "description", "name", "Description") or "").strip(),
                "segments": set(),
                "sector": "Holiday",
                "event": "Holiday",
                "liquid": True,
                "source": "NSE Holiday Master",
            })
            entry["segments"].add(segment.upper())
            if not entry["name"]:
                entry["name"] = str(_first(row, "description", "name") or "").strip()

    out = []
    for entry in sorted(by_date.values(), key=lambda e: e["date_iso"]):
        segments = entry.pop("segments")
        both = {"CM", "FO"} <= segments
        entry["exchange"] = "BOTH" if both else ", ".join(sorted(segments))
        entry["details"] = entry["name"]
        out.append(entry)

    if out:
        _cache_set(cache_key, out, _HOLIDAY_TTL)
        logger.info("NSE holiday-master: %d holidays (year=%s)", len(out), year or "all")
    return out


# ── Economic Calendar ──────────────────────────────────────────────────────
# Free public release schedules. Each source is independent: if one is down
# the others still populate the tab.

_IMPACT_HIGH = ("consumer price index", "employment situation", "fomc",
                "gross domestic product", "monetary policy", "repo rate",
                "producer price index", "nonfarm", "interest rate")
_IMPACT_MED = ("retail", "trade", "industrial production", "housing",
               "jobless", "durable goods", "pmi")


def _econ_impact(title: str) -> str:
    low = title.lower()
    if any(word in low for word in _IMPACT_HIGH):
        return "High"
    if any(word in low for word in _IMPACT_MED):
        return "Medium"
    return "Low"


def _econ_row(when: date, title: str, country: str, source: str,
              time_str: str | None = None, details: str | None = None) -> dict:
    return {
        "id": f"ec-{country.lower()}-{when:%Y%m%d}-{abs(hash(title)) % 100000}",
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


async def _fetch_bls_calendar(frm: date, to: date) -> list[dict]:
    """US Bureau of Labor Statistics release schedule (iCalendar feed)."""
    import httpx

    url = "https://www.bls.gov/schedule/news_release/bls.ics"
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            resp = await client.get(url, headers={"User-Agent": "Mozilla/5.0"})
            if resp.status_code != 200:
                logger.warning("BLS calendar HTTP %s", resp.status_code)
                return []
            text = resp.text
    except Exception as exc:
        logger.warning("BLS calendar failed: %s", exc)
        return []

    rows: list[dict] = []
    for block in text.split("BEGIN:VEVENT")[1:]:
        start = re.search(r"DTSTART[^:]*:(\d{8})(T(\d{6}))?", block)
        summary = re.search(r"SUMMARY:(.+)", block)
        if not start or not summary:
            continue
        try:
            when = datetime.strptime(start.group(1), "%Y%m%d").date()
        except ValueError:
            continue
        if not (frm <= when <= to):
            continue
        title = summary.group(1).strip().replace("\\,", ",").replace("\\;", ";")
        hhmm = start.group(3)
        time_str = f"{hhmm[:2]}:{hhmm[2:4]}" if hhmm else None
        rows.append(_econ_row(when, title, "US", "US BLS", time_str))
    logger.info("BLS calendar: %d events in window", len(rows))
    return rows


async def _fetch_fomc_calendar(frm: date, to: date) -> list[dict]:
    """Federal Reserve FOMC meeting dates (public HTML calendar)."""
    import httpx

    url = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            resp = await client.get(url, headers={"User-Agent": "Mozilla/5.0"})
            if resp.status_code != 200:
                logger.warning("FOMC calendar HTTP %s", resp.status_code)
                return []
            html = resp.text
    except Exception as exc:
        logger.warning("FOMC calendar failed: %s", exc)
        return []

    rows: list[dict] = []
    # Each year block: <div class="panel panel-default"> ... "2027 FOMC Meetings"
    for year_match in re.finditer(r"(\d{4})\s+FOMC\s+Meetings", html):
        year = int(year_match.group(1))
        chunk = html[year_match.end(): year_match.end() + 20000]
        # Rows look like: <div class="fomc-meeting__month">January</div>
        #                 <div class="fomc-meeting__date">27-28</div>
        for month_name, day_text in re.findall(
            r'fomc-meeting__month[^>]*>\s*(?:<strong>)?([A-Za-z/]+)'
            r'.*?fomc-meeting__date[^>]*>\s*(?:<strong>)?([0-9\-–*\s]+)',
            chunk, re.S,
        ):
            month_label = month_name.split("/")[-1].strip()
            try:
                month = datetime.strptime(month_label[:3], "%b").month
            except ValueError:
                continue
            days = re.findall(r"\d{1,2}", day_text)
            if not days:
                continue
            try:  # the decision lands on the final day of the meeting
                when = date(year, month, int(days[-1]))
            except ValueError:
                continue
            if not (frm <= when <= to):
                continue
            rows.append(_econ_row(
                when, "FOMC Interest Rate Decision", "US", "US Federal Reserve",
                details="Federal Open Market Committee policy statement",
            ))
    logger.info("FOMC calendar: %d events in window", len(rows))
    return rows


async def _fetch_rbi_releases(frm: date, to: date) -> list[dict]:
    """RBI press releases (public RSS) — policy, inflation and sector notices."""
    import xml.etree.ElementTree as ET
    from email.utils import parsedate_to_datetime

    import httpx

    rows: list[dict] = []
    for url in ("https://website.rbi.org.in/web/rbi/press-releases/rss",
                "https://www.rbi.org.in/pressreleases_rss.xml"):
        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
                resp = await client.get(url, headers={"User-Agent": "Mozilla/5.0"})
            if resp.status_code != 200:
                continue
            channel = ET.fromstring(resp.text).find("channel")
            if channel is None:
                continue
            for entry in channel.findall("item")[:40]:
                title = (entry.findtext("title") or "").strip()
                pub = entry.findtext("pubDate") or ""
                if not title:
                    continue
                try:
                    when = parsedate_to_datetime(pub).astimezone(IST).date()
                except Exception:
                    continue
                if not (frm <= when <= to):
                    continue
                rows.append(_econ_row(when, title, "IN", "RBI"))
            if rows:
                break  # first feed that worked is enough
        except Exception as exc:
            logger.warning("RBI feed %s failed: %s", url, exc)
    logger.info("RBI releases: %d events in window", len(rows))
    return rows


async def _provider_economic_calendar(frm: date, to: date) -> list[dict] | None:
    """Hook for a keyed provider, used instead of scraping when configured.

    Set ECON_CALENDAR_PROVIDER=fmp and FMP_API_KEY=... (or
    ECON_CALENDAR_PROVIDER=tradingeconomics and TRADING_ECONOMICS_KEY=...)
    on the service and this takes over; no code change needed.
    """
    provider = (os.getenv("ECON_CALENDAR_PROVIDER") or "").strip().lower()
    if not provider:
        return None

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
        logger.warning("Econ provider %s failed: %s", provider, exc)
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
    return rows


async def get_economic_calendar(from_date: str, to_date: str) -> list[dict]:
    frm = _parse_iso(from_date) or date.today()
    to = _parse_iso(to_date) or (frm + timedelta(days=45))

    cache_key = f"econ:{frm}:{to}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    provided = await _provider_economic_calendar(frm, to)
    if provided is not None:
        rows = provided
    else:
        rows = []
        for fetch in (_fetch_bls_calendar, _fetch_fomc_calendar, _fetch_rbi_releases):
            try:
                rows += await fetch(frm, to)
            except Exception as exc:
                logger.warning("Econ source %s failed: %s", fetch.__name__, exc)

    # De-duplicate on (date, title) and sort chronologically.
    seen: set[tuple] = set()
    out: list[dict] = []
    for row in sorted(rows, key=lambda r: (r["date_iso"], r["event"])):
        key = (row["date_iso"], row["event"].lower()[:80])
        if key in seen:
            continue
        seen.add(key)
        out.append(row)

    if out:
        _cache_set(cache_key, out, _ECON_TTL)
    return out
