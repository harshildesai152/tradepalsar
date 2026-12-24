"""Live price and running P&L of a user's open journal positions.

A journal trade stores only what the user typed ("NIFTY 26000 CE"), so it is first
matched to one exact exchange contract from the broker's own contract list. The rule
throughout: a price is shown only for a contract that is known for certain. A symbol
without an expiry is never matched by itself, not even when only one contract is listed
today: once that one expires, the next listing would silently take its place.

Prices come from the live feed held in memory; contracts the feed does not carry (stock
options, far expiries, stocks outside F&O) are asked from the broker, at most once per
REST_TTL for everybody together.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime

from app.core.timeframes import IST, is_market_open

logger = logging.getLogger(__name__)

REST_TTL = 10.0          # seconds a broker answer is reused while the market is open
REST_TTL_CLOSED = 300.0  # ... and when it is closed
REST_WAIT = 8.0          # a page poll never waits longer than this for the broker
REST_PAUSE = 15.0        # after a failed request
KEEP_LAST = 600.0        # an older answer still counts as "last price" when the broker fails
POLL_OPEN, POLL_CLOSED = 5, 120  # seconds until the page should ask again

MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
_MON = "(" + "|".join(MONTHS) + ")"
_NUM = r"(\d+(?:\.\d+)?)"
_OPT = "(CE|PE|CALL|PUT)"

# What people type -> the underlying's name in the contract list.
ALIASES = {
    "NIFTY50": "NIFTY", "NIFTYBANK": "BANKNIFTY", "NIFTYFIN": "FINNIFTY", "NIFTYFINSERVICE": "FINNIFTY",
    "MIDCAPNIFTY": "MIDCPNIFTY", "NIFTYMIDCAP": "MIDCPNIFTY", "MIDCAP": "MIDCPNIFTY",
    "NIFTYMIDCAPSELECT": "MIDCPNIFTY", "NIFTYMIDSELECT": "MIDCPNIFTY", "NIFTYNEXT50": "NIFTYNXT50",
}


def _today() -> date:
    return datetime.now(IST).date()


def norm_name(name: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", (name or "").upper())


# ── reading what the user typed ──────────────────────────────────────────────

@dataclass(frozen=True)
class Wanted:
    """One way to read a symbol. expiry is "YYYY-MM-DD", "YYYY-MM" or None."""
    kind: str                 # EQ | OPT | FUT
    name: str
    strike: float | None = None
    opt: str | None = None    # CE | PE
    expiry: str | None = None


def _year(text: str) -> int:
    return int(text) if len(text) == 4 else 2000 + int(text)


def _iso(y: int, m: int, d: int) -> str | None:
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


def _name_and_expiry(head: str, since: date) -> list[tuple[str, str | None]]:
    """"NIFTY 31 DEC" -> [("NIFTY", "2026-12-31")]; every reading that makes sense. A date
    without a year is the first one on or after `since`, the day the trade was entered."""
    out: list[tuple[str, str | None]] = []
    m = re.fullmatch(rf"(.+?)\s+(\d{{1,2}})[\s-]*{_MON}[A-Z]*(?:[\s'-]*(\d{{4}}|\d{{2}}))?", head)
    if m:
        name, day, month, year = m[1], int(m[2]), MONTHS.index(m[3]) + 1, m[4]
        years = [_year(year)] if year else [since.year, since.year + 1]
        dates = [x for x in (_iso(y, month, day) for y in years) if x]
        out += [(name, x) for x in (dates if year else [x for x in dates if x >= since.isoformat()][:1])]
        if not year and 2000 + day in (since.year, since.year + 1):
            out.append((name, f"{2000 + day}-{month:02d}"))  # "26 DEC" can also mean December 2026
        return out
    m = re.fullmatch(rf"(.+?)\s+{_MON}[A-Z]*(?:[\s'-]*(\d{{4}}|\d{{2}}))?", head)
    if m:
        month = MONTHS.index(m[2]) + 1
        year = _year(m[3]) if m[3] else since.year + (month < since.month)
        return [(m[1], f"{year}-{month:02d}")]
    return [(head, None)]


def parse_symbol(symbol: str, market: str, since: date) -> list[Wanted]:
    """Every contract a journal symbol may stand for; empty when it names none."""
    s = " ".join((symbol or "").upper().replace("_", " ").split())
    out: list[Wanted] = []

    def add(kind, name, strike=None, opt=None, expiry=None):
        name = norm_name(name)
        name = ALIASES.get(name, name)
        if name:
            w = Wanted(kind, name, float(strike) if strike else None,
                       {"CALL": "CE", "PUT": "PE"}.get(opt, opt), expiry)
            if w not in out:
                out.append(w)

    if market == "STOCK":
        add("EQ", re.sub(r"[-\s](EQ|BE|BZ|SM|ST)$", "", s))
    elif market == "OPTION":
        if m := re.fullmatch(rf"(.+?)\s+{_NUM}\s*{_OPT}(?:\s+(.+))?", s):   # NIFTY [31 DEC] 26000 CE [31 DEC]
            for name, expiry in _name_and_expiry(f"{m[1]} {m[4]}" if m[4] else m[1], since):
                add("OPT", name, m[2], m[3], expiry)
        else:                                                                # a broker's own contract name
            t = s.replace(" ", "")
            if m := re.fullmatch(rf"(.+?)(\d{{2}}){_MON}{_NUM}(CE|PE)", t):
                add("OPT", m[1], m[4], m[5], f"20{m[2]}-{MONTHS.index(m[3]) + 1:02d}")
            if m := re.fullmatch(rf"(.+?)(\d{{2}}){_MON}(\d{{2}}){_NUM}(CE|PE)", t):
                add("OPT", m[1], m[5], m[6], _iso(2000 + int(m[4]), MONTHS.index(m[3]) + 1, int(m[2])))
            if m := re.fullmatch(rf"(.+?)(\d{{2}})([1-9OND])(\d{{2}}){_NUM}(CE|PE)", t):
                month = {"O": 10, "N": 11, "D": 12}.get(m[3]) or int(m[3])
                add("OPT", m[1], m[5], m[6], _iso(2000 + int(m[2]), month, int(m[4])))
            if not out and (m := re.fullmatch(rf"([A-Z&-]+){_NUM}(CE|PE)", t)):  # HAL4500CE
                add("OPT", m[1], m[2], m[3])
    elif market == "FUTURES":
        head = re.sub(r"\s*FUT(URES?)?$", "", s)
        head = re.sub(r"\s+FUT(URES?)?\s+", " ", head)                       # NIFTY FUT DEC
        if m := re.fullmatch(rf"([A-Z&-]+?|NIFTYNXT50|SENSEX50)(\d{{2}}){_MON}(\d{{2}})?", head):
            month = MONTHS.index(m[3]) + 1
            add("FUT", m[1], expiry=_iso(2000 + int(m[4]), month, int(m[2])) if m[4] else f"20{m[2]}-{month:02d}")
        else:
            for name, expiry in _name_and_expiry(head, since):
                add("FUT", name, expiry=expiry)
    return out


# ── matching it to the exchange's contract list ──────────────────────────────

@dataclass(frozen=True)
class Contract:
    exchange: str
    token: str
    expiry: date | None = None
    lot: int | None = None

    @property
    def ref(self) -> tuple[str, str]:
        return self.exchange, self.token


@dataclass(frozen=True)
class Match:
    """status: ok | needs_expiry | expired | unknown | unsupported | unavailable"""
    status: str
    contract: Contract | None = None
    expiries: tuple[date, ...] = ()
    fixed: bool = False       # the symbol itself names the expiry


def _expiry_of(row) -> date | None:
    try:
        return datetime.strptime((row.get("expiry") or "").upper(), "%d%b%Y").date()
    except ValueError:
        return None


def _candidates(rows: list, w: Wanted) -> list[tuple[date | None, object]]:
    if w.kind == "EQ":
        cash = [r for r in rows if r.get("exch_seg") == "NSE"] or [r for r in rows if r.get("exch_seg") == "BSE"]
        cash.sort(key=lambda r: not r["symbol"].endswith("-EQ"))  # the normal series first
        return [(None, r) for r in cash[:1]]
    kinds = ("OPTIDX", "OPTSTK") if w.kind == "OPT" else ("FUTIDX", "FUTSTK")
    out = []
    for r in rows:
        if r.get("exch_seg") not in ("NFO", "BFO") or r.get("instrumenttype") not in kinds:
            continue
        if w.kind == "OPT" and not (r["symbol"].endswith(w.opt) and abs(float(r["strike"]) / 100.0 - w.strike) < 0.005):
            continue
        if (e := _expiry_of(r)) is not None:
            out.append((e, r))
    return out


def _pick_expiry(listed: list[date], want: str) -> date | None:
    if len(want) == 7:  # "2026-12": the monthly contract, the month's last expiry
        return max((e for e in listed if e.isoformat().startswith(want)), default=None)
    return next((e for e in listed if e.isoformat() == want), None)


def _gone(want: str, today: date) -> bool:
    return want < today.isoformat()[:len(want)]


_known: dict[tuple, tuple[float, Match]] = {}  # (day, source, item) -> (when, Match)
MATCH_TTL = 600.0


async def match(source, items: list[tuple[str, str, str | None, date]]) -> list[Match]:
    """(market, symbol, expiry chosen by the user, entry day) -> Match, in order. Remembered
    for a while: a page poll must not search thousands of index contracts every time."""
    today = _today()
    now = time.monotonic()
    hits = [_known.get((today, id(source), i)) for i in items]
    todo = [i for i, h in zip(items, hits) if h is None or now - h[0] > MATCH_TTL]
    if todo:
        if len(_known) > 2000:
            _known.clear()
        fresh = dict(zip(todo, await _match(source, todo, today)))
        _known.update({(today, id(source), i): (now, m) for i, m in fresh.items() if m.status != "unavailable"})
        return [fresh[i] if i in fresh else h[1] for i, h in zip(items, hits)]
    return [h[1] for h in hits]


async def _match(source, items: list[tuple[str, str, str | None, date]], today: date) -> list[Match]:
    read = [parse_symbol(symbol, market, since) for market, symbol, _, since in items]
    names = {w.name for ws in read for w in ws}
    finder = getattr(source, "contract_rows", None)
    rows = await finder(names) if finder and names else {}
    if finder is None or rows is None:
        return [Match("unavailable") for _ in items]

    out = []
    for (market, _, chosen, _), wanted in zip(items, read):
        if market not in ("STOCK", "OPTION", "FUTURES"):
            out.append(Match("unsupported"))
            continue
        found: dict[tuple, tuple[date | None, object]] = {}
        listed: set[date] = set()
        fixed = expired = False
        for w in wanted:
            cands = _candidates(rows.get(w.name, []), w)
            if w.kind == "EQ":
                found.update({(None, r["token"]): (None, r) for _, r in cands})
                continue
            live = {e: r for e, r in cands if e >= today}
            want = chosen or w.expiry
            listed |= live.keys()
            if want is None:
                continue
            if (e := _pick_expiry(sorted(live), want)) is not None:
                found[(e, live[e]["token"])] = (e, live[e])
                fixed = fixed or (chosen is None)
            elif _gone(want, today):
                expired = True
        options = tuple(sorted(listed))
        if len(found) == 1:
            e, r = next(iter(found.values()))
            lot = int(float(r.get("lotsize") or 0)) or None
            out.append(Match("ok", Contract(r["exch_seg"], str(r["token"]), e, lot), options, fixed))
        elif expired and not found:
            out.append(Match("expired", expiries=options))
        elif options:
            out.append(Match("needs_expiry", expiries=options))
        else:
            out.append(Match("unknown"))
    return out


# ── prices ───────────────────────────────────────────────────────────────────

_answers: dict[tuple[str, str], tuple[float, dict | None]] = {}  # ref -> (when asked, {ltp, at} or None)
_lock = asyncio.Lock()
_paused_until = 0.0


async def quotes(source, refs: list[tuple[str, str]]) -> dict[tuple[str, str], dict]:
    """ref -> {"ltp", "at" (IST datetime of the trade or tick, None if not told)}."""
    global _paused_until
    refs = list(dict.fromkeys(refs))
    out = dict(source.live_contract_quotes(refs))
    ttl = REST_TTL if is_market_open() else REST_TTL_CLOSED

    def missing() -> list[tuple[str, str]]:
        now = time.monotonic()
        return [r for r in refs if r not in out and now - _answers.get(r, (-1e9, None))[0] >= ttl]

    if missing() and time.monotonic() >= _paused_until:
        async with _lock:  # polls arriving together share one request
            if need := missing():
                try:
                    got = await asyncio.wait_for(source.fetch_contract_quotes(need), REST_WAIT)
                    now = time.monotonic()
                    if len(_answers) > 2000:
                        _answers.clear()
                    _answers.update({r: (now, got.get(r)) for r in need})
                except Exception as exc:  # noqa: BLE001 -- the page keeps its last price
                    _paused_until = time.monotonic() + REST_PAUSE
                    logger.warning("journal live: %d prices not received: %r", len(need), exc)
    now = time.monotonic()
    for r in refs:
        asked, q = _answers.get(r, (-1e9, None))
        if r not in out and q and now - asked < max(KEEP_LAST, ttl):
            out[r] = q
    return out


# ── the page's answer ────────────────────────────────────────────────────────

@dataclass
class Position:
    """The part of a journal trade that is still open."""
    id: int
    market: str
    symbol: str
    side: str                 # BUY | SELL
    qty: int                  # still open
    entry: float              # average entry price
    entered: date             # IST day of the first entry
    stop: float | None = None
    target: float | None = None
    expiry: str | None = None  # chosen by the user


def running(p: Position, price: float) -> dict:
    """Running P&L of the open quantity at `price`, before charges."""
    sign = 1 if p.side == "BUY" else -1
    pnl = (price - p.entry) * p.qty * sign
    zone = None
    if p.stop is not None and (price - p.stop) * sign <= 0:
        zone = "stop"
    elif p.target is not None and (price - p.target) * sign >= 0:
        zone = "target"
    return {"pnl": round(pnl, 2), "pct": round((price - p.entry) / p.entry * 100 * sign, 2), "zone": zone}


_noted: str = ""


def _note(statuses: Counter) -> None:
    """Log how positions were matched, once per change (counts only, no user data)."""
    global _noted
    text = ", ".join(f"{k} {n}" for k, n in sorted(statuses.items()))
    if text and text != _noted:
        _noted = text
        logger.info("journal live: open positions: %s", text)


async def live_positions(source, positions: list[Position]) -> dict:
    today = _today()
    matches = await match(source, [(p.market, p.symbol, p.expiry, p.entered) for p in positions])
    refs = [m.contract.ref for m in matches if m.contract]
    prices = await quotes(source, refs) if refs else {}

    trades, total, priced, days = {}, 0.0, 0, set()
    for p, m in zip(positions, matches):
        row = {"status": m.status, "qty": p.qty, "entry": round(p.entry, 4), "price": None, "at": None,
               "pnl": None, "pct": None, "zone": None,
               "expiry": m.contract.expiry.isoformat() if m.contract and m.contract.expiry else None}
        if m.status in ("needs_expiry", "expired"):
            row["expiries"] = [e.isoformat() for e in m.expiries]
        if m.contract:
            q = prices.get(m.contract.ref)
            if q and q["ltp"] > 0:
                row.update(running(p, q["ltp"]), price=q["ltp"], at=q["at"].isoformat() if q["at"] else None)
                total += row["pnl"]
                priced += 1
                if q["at"]:
                    days.add(q["at"].date())
            else:
                row["status"] = "no_price"
        trades[str(p.id)] = row
    _note(Counter(row["status"] for row in trades.values()))
    # On a market holiday the clock says open, but nothing has traded today.
    is_open = is_market_open() and (not days or today in days)
    return {"marketOpen": is_open, "asOf": datetime.now(IST).isoformat(), "nextPoll": POLL_OPEN if is_open else POLL_CLOSED,
            "trades": trades, "total": round(total, 2) if priced else None, "priced": priced, "open": len(positions)}
