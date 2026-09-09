"""News and calendar services — RSS-based, no external API key required.

News fetches from multiple free Indian financial RSS feeds (ET, Mint, BS,
MoneyControl, CNBCTV18, Zeebiz). Calendar endpoints return empty lists;
replace with a paid data provider if needed.

Cache TTLs:
  news:     30 min  (matches the frontend's poll interval)
  calendar: 4 hours
"""
from __future__ import annotations

import json
import logging
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)

# ── in-memory TTL cache ────────────────────────────────────────────────────
_cache: dict[str, tuple[float, Any]] = {}   # key -> (expires_at, data)

_NEWS_TTL = 1800   # 30 min
_CAL_TTL  = 14400  # 4 hours


def _get(key: str) -> Any | None:
    entry = _cache.get(key)
    if entry and entry[0] > time.monotonic():
        return entry[1]
    return None


def _set(key: str, data: Any, ttl: int = _NEWS_TTL) -> None:
    _cache[key] = (time.monotonic() + ttl, data)


# ── RSS feeds (free, no API key) ───────────────────────────────────────────

_RSS_FEEDS = [
    ("Mint",                  "https://www.livemint.com/rss/markets",                          "market"),
    ("Business Standard",     "https://www.business-standard.com/rss/markets-106.rss",        "market"),
    ("MoneyControl",          "https://www.moneycontrol.com/rss/marketreports.xml",           "market"),
    ("Hindu Business Line",   "https://www.thehindubusinessline.com/markets/?service=rss",    "market"),
    ("BS Finance",            "https://www.business-standard.com/rss/finance-106.rss",        "corporate"),
]

_RSS_POS = {"gain", "gains", "rise", "rises", "surge", "surges", "rally", "rallies",
            "up", "high", "record", "beat", "profit", "strong", "bullish", "inflows", "buy"}
_RSS_NEG = {"fall", "falls", "drop", "drops", "down", "decline", "declines", "loss",
            "weak", "bearish", "sell", "outflow", "miss", "crash", "plunge", "slump"}

_SECTOR_KW = {
    "BANKING":   ["bank", "hdfc", "icici", "kotak", "sbi", "axis", "rbl"],
    "IT":        ["infosys", "tcs", "wipro", "hcl tech", "tech mahindra", " it "],
    "AUTO":      ["auto", "maruti", "tata motors", "mahindra", "bajaj", "hero"],
    "PHARMA":    ["pharma", "drug", "sunpharma", "cipla", "drreddy", "biocon"],
    "METAL":     ["metal", "steel", "tata steel", "jsw", "hindalco", "vedanta"],
    "OIL & GAS": ["oil", "crude", "ongc", "reliance", "gas", "petroleum"],
    "FMCG":      ["fmcg", "hul", "itc", "nestle", "dabur", "britannia"],
    "REALTY":    ["realty", "real estate", "dlf", "godrej properties"],
    "POWER":     ["power", "ntpc", "adani power", "tata power"],
}

_NSE_SYMBOLS = {
    "NIFTY", "SENSEX", "HDFCBANK", "RELIANCE", "INFY", "TCS", "WIPRO",
    "ICICIBANK", "SBIN", "TATAMOTORS", "BAJFINANCE", "KOTAKBANK", "AXISBANK",
    "SUNPHARMA", "TATASTEEL", "ONGC", "NTPC", "HINDUNILVR", "ITC", "LT",
    "MARUTI", "BAJAJFINSV", "ULTRACEMCO", "TITAN", "ASIANPAINT",
}


def _rss_sentiment(text: str) -> str:
    words = set(re.findall(r"\w+", text.lower()))
    pos = len(words & _RSS_POS)
    neg = len(words & _RSS_NEG)
    return "positive" if pos > neg else "negative" if neg > pos else "neutral"


def _rss_impact(text: str) -> str:
    lower = text.lower()
    if any(w in lower for w in ["nifty", "sensex", "rbi", "fed", "fii", "dii", "budget"]):
        return "high"
    if any(w in lower for w in ["results", "earnings", "merger", "acquisition", "ipo"]):
        return "medium"
    return "low"


def _rss_category(text: str, default: str) -> str:
    lower = text.lower()
    if any(w in lower for w in ["fii", "dii", "foreign institutional"]):
        return "fii_dii"
    if any(w in lower for w in ["rbi", "inflation", "gdp", "fiscal", "budget", "cpi", "repo rate"]):
        return "macro"
    if any(w in lower for w in ["global", "us market", "dow", "nasdaq", "crude", "dollar index"]):
        return "global"
    if any(w in lower for w in ["results", "earnings", "profit", "revenue", "merger", "dividend", "ipo"]):
        return "corporate"
    return default


def _rss_sector(text: str) -> str | None:
    lower = text.lower()
    for sector, kws in _SECTOR_KW.items():
        if any(k in lower for k in kws):
            return sector
    return None


async def _fetch_rss_news() -> list[dict]:
    """Fetch multiple Indian financial RSS feeds; return deduplicated items."""
    import xml.etree.ElementTree as ET
    from email.utils import parsedate_to_datetime
    import httpx

    _cutoff = datetime.now(timezone.utc) - __import__('datetime').timedelta(days=7)

    items: list[dict] = []
    async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
        for source, url, default_cat in _RSS_FEEDS:
            try:
                resp = await client.get(url, headers={"User-Agent": "Mozilla/5.0"})
                root = ET.fromstring(resp.text)
                channel = root.find("channel")
                if channel is None:
                    continue
                for entry in channel.findall("item")[:8]:
                    title = (entry.findtext("title") or "").strip()
                    desc  = re.sub(r"<[^>]+>", "", entry.findtext("description") or "").strip()
                    link  = (entry.findtext("link") or "").strip()
                    pub   = entry.findtext("pubDate") or ""
                    if not title:
                        continue
                    try:
                        pub_aware = parsedate_to_datetime(pub).astimezone(timezone.utc)
                        if pub_aware < _cutoff:
                            continue  # skip stale feed items
                        pub_dt = pub_aware.isoformat()
                    except Exception:
                        pub_dt = datetime.now(timezone.utc).isoformat()
                    full = title + " " + desc
                    symbols = [s for s in re.findall(r'\b([A-Z]{2,10})\b', full) if s in _NSE_SYMBOLS][:3]
                    items.append({
                        "id":           str(uuid.uuid4()),
                        "headline":     title[:200],
                        "summary":      desc[:500] or title,
                        "source":       source,
                        "category":     _rss_category(full, default_cat),
                        "sector":       _rss_sector(full),
                        "symbols":      symbols,
                        "sentiment":    _rss_sentiment(full),
                        "impact":       _rss_impact(full),
                        "tags":         [],
                        "published_at": pub_dt,
                        "url":          link or None,
                    })
            except Exception as e:
                logger.warning("RSS feed %s failed: %s", source, e)

    seen: set[str] = set()
    out: list[dict] = []
    for item in sorted(items, key=lambda x: x["published_at"], reverse=True):
        key = re.sub(r"\s+", " ", item["headline"].lower())[:80]
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out[:25]


# ── News ───────────────────────────────────────────────────────────────────

async def get_news() -> dict:
    cached = _get("news")
    if cached is not None:
        return cached

    now = datetime.now(timezone.utc).isoformat()
    items = await _fetch_rss_news()

    data = {
        "items": items,
        "count": len(items),
        "grounded": bool(items),
        "source": "rss",
        "warning": None if items else "All RSS feeds temporarily unavailable",
        "updated_at": now,
        "next_refresh_minutes": 30,
    }
    _set("news", data, ttl=_NEWS_TTL)
    return data


def invalidate_news_cache() -> None:
    _cache.pop("news", None)


# ── Calendar stubs (no free API available without a key) ──────────────────
# ponytail: returning [] rather than adding a paid/scraped dependency

async def get_economic_calendar(from_date: str, to_date: str) -> list[dict]:
    return []


async def get_stock_calendar(
    from_date: str,
    to_date: str,
    event_type: str | None,
    last_prices: dict | None = None,
    pct_changes: dict | None = None,
) -> list[dict]:
    return []
