"""Market news from Indian publishers' RSS feeds; no API key needed.

Every feed keeps its own last stories, so a publisher that does not answer never empties
the page. Readers are answered from memory; a copy older than a few minutes is renewed in
the background. A story without a readable time has none: it is never dated "now".

The calendars of the News page live in market_calendar.py.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from html import unescape

from app.core.timeframes import IST
from app.services.market_calendar import _sector_map, sector_label

logger = logging.getLogger(__name__)

# name, address, category of a story that says nothing more specific
_FEEDS = [
    ("Mint",                "https://www.livemint.com/rss/markets",                       "market"),
    ("Business Standard",   "https://www.business-standard.com/rss/markets-106.rss",      "market"),
    ("MoneyControl",        "https://www.moneycontrol.com/rss/marketreports.xml",         "market"),
    ("Hindu Business Line", "https://www.thehindubusinessline.com/markets/?service=rss",  "market"),
    ("BS Finance",          "https://www.business-standard.com/rss/finance-106.rss",      "corporate"),
]
FRESH_SECONDS, FRESH_SECONDS_NIGHT = 180, 900
ASK_AGAIN_SECONDS = 60
PER_FEED, SHOWN = 20, 60
MAX_AGE = timedelta(days=4)         # a long weekend's stories are still there on Monday


# ── what a story is about ──────────────────────────────────────────────────

def _any(*words: str) -> re.Pattern:
    return re.compile(r"\b(?:" + "|".join(words) + r")\b", re.I)


_GOOD = _any(
    r"gain(?:s|ed|ing|ers?)?", r"ris(?:e|es|ing)", "rose", r"surg(?:e|es|ed|ing)", r"rall(?:y|ies|ied|ying)",
    r"jump(?:s|ed|ing)?", r"soar(?:s|ed|ing)?", r"climb(?:s|ed|ing)?", r"advanc(?:e|es|ed)", r"zoom(?:s|ed)?",
    r"rebound(?:s|ed)?", r"recover(?:s|ed|y)?", r"outperform(?:s|ed)?", r"beats?", r"upgrad(?:e|es|ed)", "higher",
    r"strong(?:er)?", "bullish", r"inflows?", r"optimis(?:m|tic)", "upper circuit",
    r"(?:record|all-time|lifetime|fresh|52-week|multi-year|\d+-(?:month|week|year)) highs?",
    r"up (?:by |over |nearly |about |around )?(?:rs\.? ?)?\d+", r"(?:pares?|pared|trims?|recoups?|erases?) (?:early )?loss(?:es)?")
_BAD = _any(
    r"fall(?:s|en|ing)?", "fell", r"drop(?:s|ped|ping)?", r"declin(?:e|es|ed|ing)", r"slip(?:s|ped|ping)?",
    r"slid(?:e|es|ing)?", r"tumbl(?:e|es|ed|ing)", r"plung(?:e|es|ed|ing)", r"crash(?:es|ed)?", r"slump(?:s|ed)?",
    r"s(?:i|a)nks?", r"sheds?", r"tank(?:s|ed)?", "lower", r"weak(?:er|ness|ens)?", "bearish", r"outflows?",
    r"loss(?:es)?", r"los(?:e|es|ers?)", "lost", r"miss(?:es|ed)?", r"downgrad(?:e|es|ed)", r"sell-?off",
    r"drags?", "lower circuit", r"(?:52-week|record|all-time|multi-year|\d+-(?:month|week|year)) lows?",
    r"down (?:by |over |nearly |about |around )?(?:rs\.? ?)?\d+", r"(?:pares?|pared|trims?|erases?|gives up) (?:early )?gains?")
_TURNED_GOOD = _any(r"(?:pares?|pared|trims?|recoups?|erases?) (?:early )?loss(?:es)?")
_TURNED_BAD = _any(r"(?:pares?|pared|trims?|erases?|gives up) (?:early )?gains?")


def _rss_sentiment(title: str, summary: str = "") -> str:
    """Do the words of the story, the headline's twice, point up or down?"""
    score = 0
    for text, weight in ((title, 2), (summary, 1)):
        good, bad = len(_GOOD.findall(text)), len(_BAD.findall(text))
        good -= len(_TURNED_BAD.findall(text))      # "pares gains" is no gain
        bad -= len(_TURNED_GOOD.findall(text))
        score += weight * (good - bad)
    return "positive" if score > 0 else "negative" if score < 0 else "neutral"


_IMPACT_HIGH = _any("nifty", "sensex", "rbi", "fed", "federal reserve", r"fiis?", r"fpis?", r"diis?", "budget")
_IMPACT_MED = _any("results", "earnings", "merger", "acquisition", r"ipos?")


def _rss_impact(text: str) -> str:
    return "high" if _IMPACT_HIGH.search(text) else "medium" if _IMPACT_MED.search(text) else "low"


_CATEGORIES = [
    ("fii_dii", _any(r"fiis?", r"fpis?", r"diis?", r"foreign (?:institutional|portfolio)(?: investors?)?")),
    ("macro", _any("rbi", "inflation", "gdp", "fiscal", "budget", "cpi", "wpi", "repo rate")),
    ("global", _any("global", r"us (?:markets?|stocks?|fed)", "wall street", "dow", "nasdaq", "crude", "dollar index")),
    ("corporate", _any("results", "earnings", "profit", "revenue", "merger", "dividend", r"ipos?")),
]


def _rss_category(text: str, default: str) -> str:
    return next((name for name, words in _CATEGORIES if words.search(text)), default)


# Same sector names as the calendar, so one filter fits the whole page.
_SECTOR_WORDS = {
    "Banking": _any(r"banks?", "banking", r"lenders?"),
    "Finance": _any(r"nbfcs?", r"insurers?", "insurance", r"mutual funds?", r"amcs?", "fintech"),
    "Tech": re.compile(r"\b(?:IT (?:stocks?|services|sector|index|companies|firms|majors?)|Nifty IT|[Ss]oftware|[Tt]ech stocks?|AI)\b"),
    "Auto": _any(r"auto (?:stocks?|sales|sector|index|makers?|components?)", "nifty auto", r"automakers?",
                 r"automobiles?", r"two-wheelers?", r"passenger vehicles?", r"electric vehicles?"),
    "Pharma": _any("pharma", r"pharmaceuticals?", r"drugmakers?", "usfda", r"hospitals?", "healthcare"),
    "Metal": _any(r"metals?", "steel", r"alumini?um", "copper", "iron ore", "zinc"),
    "Energy": _any("crude", "brent", r"oil prices?", "oil (?:and|&) gas", "oil marketing", "natural gas", "coal",
                   r"power (?:stocks?|sector|demand|producers?)", "renewables?", "solar", "electricity", r"refiner(?:y|ies|s)"),
    "Consumer": _any("fmcg", r"consumer (?:goods|durables|stocks?|companies)", r"retailers?", "quick commerce", r"jewell?ery"),
    "Realty": _any("realty", "real estate", "housing sales", r"property developers?"),
    "Infra": _any("infrastructure", "infra", r"railways?", r"highways?", r"airports?"),
    "Industrial": _any("cement", "capital goods", r"defen[cs]e", r"chemicals?"),
    "Telecom": _any("telecom", r"telcos?", "5g", "spectrum"),
}

# How the press writes the names of large companies -> NSE symbol (kept only if we track it).
_COMPANY = [(re.compile(rf"\b(?:{words})\b"), symbol) for words, symbol in [
    (r"reliance(?! (?:power|infra|capital|communications|home))(?: industries)?|RIL", "RELIANCE"),
    (r"HDFC Bank", "HDFCBANK"), (r"HDFC Life", "HDFCLIFE"), (r"ICICI Bank", "ICICIBANK"),
    (r"State Bank of India|SBI(?! (?:Life|Cards?|Mutual|Funds|MF|Securities|Research))", "SBIN"),
    (r"SBI Life", "SBILIFE"), (r"SBI Cards?", "SBICARD"), (r"Kotak Mahindra Bank|Kotak Bank", "KOTAKBANK"),
    (r"Axis Bank", "AXISBANK"), (r"IndusInd Bank", "INDUSINDBK"), (r"Yes Bank", "YESBANK"),
    (r"Bank of Baroda", "BANKBARODA"), (r"Punjab National Bank|PNB", "PNB"), (r"Canara Bank", "CANBK"),
    (r"Infosys", "INFY"), (r"TCS|Tata Consultancy Services", "TCS"), (r"Wipro", "WIPRO"),
    (r"HCL ?Tech(?:nologies)?", "HCLTECH"), (r"Tech Mahindra", "TECHM"), (r"LTI ?Mindtree", "LTM"),
    (r"Persistent Systems", "PERSISTENT"), (r"Coforge", "COFORGE"), (r"Mphasis", "MPHASIS"),
    (r"(?:Bharti )?Airtel", "BHARTIARTL"), (r"Vodafone Idea", "IDEA"), (r"ITC(?! Hotels)", "ITC"),
    (r"Hindustan Unilever|HUL", "HINDUNILVR"), (r"Nestle India", "NESTLEIND"), (r"Britannia", "BRITANNIA"),
    (r"Dabur", "DABUR"), (r"Asian Paints", "ASIANPAINT"), (r"Titan", "TITAN"), (r"Trent", "TRENT"),
    (r"Maruti(?: Suzuki)?", "MARUTI"), (r"Mahindra (?:&|and) Mahindra|M&M", "M&M"), (r"Tata Motors", "TMPV"),
    (r"Bajaj Auto", "BAJAJ-AUTO"), (r"Hero MotoCorp", "HEROMOTOCO"), (r"Eicher Motors", "EICHERMOT"),
    (r"TVS Motor", "TVSMOTOR"), (r"Tata Steel", "TATASTEEL"), (r"JSW Steel", "JSWSTEEL"),
    (r"Hindalco", "HINDALCO"), (r"Vedanta", "VEDL"), (r"Coal India", "COALINDIA"), (r"ONGC", "ONGC"),
    (r"NTPC(?! Green)", "NTPC"), (r"Power Grid", "POWERGRID"), (r"Tata Power", "TATAPOWER"),
    (r"Adani Enterprises", "ADANIENT"), (r"Adani Ports", "ADANIPORTS"), (r"Adani Green", "ADANIGREEN"),
    (r"Larsen (?:&|and) Toubro|L&T(?! (?:Finance|Technology))", "LT"), (r"UltraTech Cement", "ULTRACEMCO"),
    (r"Grasim", "GRASIM"), (r"Bajaj Finance", "BAJFINANCE"), (r"Bajaj Finserv", "BAJAJFINSV"),
    (r"Shriram Finance", "SHRIRAMFIN"), (r"Jio Financial", "JIOFIN"), (r"Paytm|One97", "PAYTM"),
    (r"Zomato|Eternal", "ETERNAL"), (r"Swiggy", "SWIGGY"), (r"Nykaa", "NYKAA"),
    (r"Sun Pharma(?:ceutical)?", "SUNPHARMA"), (r"Cipla", "CIPLA"), (r"Dr\.? Reddy['’]?s", "DRREDDY"),
    (r"Lupin", "LUPIN"), (r"Biocon", "BIOCON"), (r"Apollo Hospitals?", "APOLLOHOSP"),
    (r"IndiGo|InterGlobe Aviation", "INDIGO"), (r"DMart|Avenue Supermarts", "DMART"), (r"DLF", "DLF"),
    (r"Hindustan Aeronautics|HAL", "HAL"), (r"Bharat Electronics|BEL", "BEL"), (r"BHEL", "BHEL"),
    (r"Indian Oil|IOC", "IOC"), (r"BPCL", "BPCL"), (r"HPCL", "HINDPETRO"), (r"GAIL", "GAIL"),
    (r"IRCTC", "IRCTC"), (r"IRFC", "IRFC"), (r"RVNL", "RVNL"), (r"Suzlon", "SUZLON"),
]]


def _symbols(text: str) -> list[str]:
    known = _sector_map()
    return list(dict.fromkeys(s for words, s in _COMPANY if words.search(text) and s in known))


def _rss_sector(title: str, summary: str = "") -> str | None:
    """The sector the story is about: of the company in the headline, else by its words."""
    for symbol in _symbols(title):
        return sector_label(_sector_map()[symbol].get("sector"))
    hits = {s: 2 * len(w.findall(title)) + len(w.findall(summary)) for s, w in _SECTOR_WORDS.items()}
    best = max(hits, key=hits.get)
    return best if hits[best] else None


# ── reading the feeds ──────────────────────────────────────────────────────

def _clean(text: str | None) -> str:
    """Feed text -> plain text; some feeds encode their entities twice."""
    text = re.sub(r"<[^>]+>", " ", unescape(unescape(text or "")))
    return re.sub(r"\s+", " ", text).strip()


def _published(text: str | None, now: datetime) -> datetime | None:
    try:
        when = parsedate_to_datetime((text or "").strip())
    except (TypeError, ValueError):
        try:
            when = datetime.fromisoformat((text or "").strip())
        except ValueError:
            return None
    if when.tzinfo is None:
        when = IST.localize(when)
    when = when.astimezone(IST)
    if when > now + timedelta(minutes=5):
        when -= timedelta(hours=5, minutes=30)      # Indian time written as GMT
    return when if when <= now + timedelta(minutes=5) else None


def _stories(source: str, category: str, xml: bytes, now: datetime) -> list[dict]:
    channel = ET.fromstring(xml).find("channel")
    out = []
    for entry in channel.findall("item") if channel is not None else []:
        title, link = _clean(entry.findtext("title")), (entry.findtext("link") or "").strip()
        when = _published(entry.findtext("pubDate"), now)
        if not title or (when and now - when > MAX_AGE):
            continue
        summary = _clean(entry.findtext("description"))
        summary = "" if summary == title else summary[:500]
        text = f"{title}. {summary}"
        out.append({
            "id":           hashlib.sha1((link or title).encode()).hexdigest()[:16],
            "headline":     title[:200],
            "summary":      summary,
            "source":       source,
            "category":     _rss_category(text, category),
            "sector":       _rss_sector(title, summary),
            "symbols":      _symbols(text)[:3],
            "sentiment":    _rss_sentiment(title, summary),
            "impact":       _rss_impact(text),
            "tags":         [],
            "published_at": when.isoformat(timespec="seconds") if when else None,
            "url":          link if link.startswith(("https://", "http://")) else None,
        })
        if len(out) == PER_FEED:
            break
    return out


class _Feed:
    def __init__(self, name: str, url: str, category: str) -> None:
        self.name, self.url, self.category = name, url, category
        self.stories: list[dict] = []
        self.ok: bool | None = None         # did the last call work?
        self.answered: datetime | None = None
        self._unchanged: dict[str, str] = {}  # headers that let the server say "nothing new"

    async def read(self, client) -> None:
        now = datetime.now(IST)
        try:
            resp = await client.get(self.url, headers={"User-Agent": "Mozilla/5.0", **self._unchanged})
            if resp.status_code != 304:
                if resp.status_code != 200:
                    raise ValueError(f"HTTP {resp.status_code}")
                self.stories = _stories(self.name, self.category, resp.content, now)
                self._unchanged = {ask: resp.headers[has] for has, ask in
                                   (("etag", "If-None-Match"), ("last-modified", "If-Modified-Since"))
                                   if resp.headers.get(has)}
            self.ok, self.answered = True, now
        except Exception as exc:
            self.ok = False
            logger.warning("news feed %s failed: %s %s", self.name, type(exc).__name__, str(exc)[:120])

    def status(self) -> dict:
        times = [s["published_at"] for s in self.stories if s["published_at"]]
        return {"name": self.name, "ok": bool(self.ok), "stories": len(self.stories),
                "newest": max(times, default=None),
                "answered": self.answered.isoformat(timespec="seconds") if self.answered else None}


_feeds = [_Feed(*f) for f in _FEEDS]
_asked_at = float("-inf")           # time.monotonic() of the last pass over the feeds
_task: asyncio.Task | None = None


async def _read_all() -> None:
    import httpx

    async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
        await asyncio.gather(*(feed.read(client) for feed in _feeds))
    logger.info("news: %s", ", ".join(
        f"{s['name']} {s['stories']} ({s['newest'][5:16] if s['newest'] else 'no time'}{'' if s['ok'] else ', no answer'})"
        for s in (f.status() for f in _feeds)))


def _start() -> asyncio.Task:
    """Read the feeds in the background; readers at the same moment share one pass."""
    global _task, _asked_at
    if _task is None or _task.done():
        _asked_at = time.monotonic()
        _task = asyncio.create_task(_read_all())
    return _task


def _latest() -> list[dict]:
    """Newest first, a story that two feeds carry once. Stories without a time come last."""
    out: dict[str, dict] = {}
    oldest = (datetime.now(IST) - MAX_AGE).isoformat()
    stories = [s for f in _feeds for s in f.stories if not s["published_at"] or s["published_at"] >= oldest]
    for story in sorted(stories, key=lambda s: s["published_at"] or "", reverse=True):
        out.setdefault(re.sub(r"\W+", " ", story["headline"].lower()).strip()[:80], story)
    return list(out.values())[:SHOWN]


async def get_news(refresh: bool = False) -> dict:
    now = datetime.now(IST)
    age = time.monotonic() - _asked_at
    running = _task is not None and not _task.done()
    if running and not any(f.stories for f in _feeds) or age >= ASK_AGAIN_SECONDS and (
            refresh or not any(f.stories for f in _feeds)):
        await asyncio.shield(_start())          # nothing to show yet, or the reader asked for it
        running = False
    elif age >= (FRESH_SECONDS if 7 <= now.hour < 23 else FRESH_SECONDS_NIGHT):
        _start()
        running = True

    items = _latest()
    answered = max((f.answered for f in _feeds if f.answered), default=None)
    return {
        "items": items,
        "count": len(items),
        "grounded": bool(items),
        "source": "rss",
        "sources": [f.status() for f in _feeds],
        "warning": None if any(f.ok for f in _feeds) else "The news feeds are not answering right now",
        "updated_at": answered.isoformat(timespec="seconds") if answered else None,
        "refreshing": running,
        "next_refresh_minutes": FRESH_SECONDS // 60,
    }


def forget() -> None:
    """Drop everything kept in memory (tests)."""
    global _feeds, _asked_at, _task
    _feeds, _asked_at, _task = [_Feed(*f) for f in _FEEDS], float("-inf"), None
