"""OI Build-Up · Intraday page: one session of one option chain, computed once for every reader.

    DB (a day is read once) ---+
    collector (every bucket) --+--> ChainDay in RAM --> JSON --> gzip, shared by all readers
    live chain + futures ------+        app/engine/oi_buildup.py

The page used to download the whole day as rows (5.5 MB of JSON, rebuilt every 3 minutes: 8-50 s
on the server) and to calculate in the browser. A refresh here is a few milliseconds of CPU off
the event loop, and no reader ever waits for Angel.
"""
from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import logging
import time as _mono
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from app.core.timeframes import IST, MARKET_OPEN, is_trading_day, session_day, to_ist
from app.db import repository
from app.engine.oi_buildup import SLOTS, ChainDay, fingerprint, label, slot_of, to_parts
from app.services import oi_expiries

logger = logging.getLogger(__name__)

_LIVE_END = time(15, 41)      # the last live reading of the closing bucket
_FINAL_END = time(16, 45)     # the exchange's final chain is stored from 15:45 to about 16:30
_CLOSE_FIELD_END = time(15, 15)  # after the close a quote's "close" turns into TODAY's close
_DELAYED_S = 240              # a bucket plus the collector's delay
_TTL_LIVE_S = 4.0
_MAX_CHAINS = 8               # ~1.5 MB each
_CARDS = ("NIFTY 50", "BANK NIFTY", "SENSEX", "FIN NIFTY")   # the index cards on top of the page
_MAX_REVS = 40                # answers a page can catch up from: the last ~7 minutes of live refreshes


@dataclass(slots=True)
class _Chain:
    index: str
    expiry: str
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    used: float = 0.0
    # the session in memory
    day: date | None = None
    data: ChainDay = field(default_factory=ChainDay)
    pending: list = field(default_factory=list)      # (day, slot, spot, rows) from the collector, not merged yet
    read_to: int = 0                                 # slots below this were looked up in the DB
    read_at: float = 0.0
    frozen: dict = field(default_factory=dict)       # market holidays: day -> its one reading
    # futures and previous closes
    quote: dict | None = None
    quote_due: float = 0.0
    quote_final: bool = False                        # read after the session ended: it cannot change any more
    quote_task: asyncio.Task | None = None
    quote_tries: int = 0                             # reads since the session ended
    prev: dict = field(default_factory=dict)         # {"spot", "futures"}: the previous session's close
    # the finished answer
    body: bytes = b""
    etag: str = ""
    built: float = 0.0
    expires: float = 0.0
    # the same answer in parts, for `patch`
    rev: str = ""                                    # names its two tables
    light: str = ""                                  # all but the tables
    tables: tuple = ((), ())                         # call and put OI, one JSON text per slot
    revs: dict = field(default_factory=dict)         # recent rev -> a hash per slot
    patches: dict = field(default_factory=dict)      # rev a page has -> its answer

    def patch(self, have: str) -> bytes | None:
        """The answer (gzipped) for a page that holds the tables named `have`: only the slots that
        changed since, as `oi_patch`. None = send the whole answer: that version is no longer
        remembered, or most of it changed.

        The tables are 95% of the answer and a poll changes one slot of up to 126: a page left
        open downloaded the whole day again every 10-15 s, 25-40 MB an hour."""
        if have not in self.revs or not self.rev:
            return None
        if have not in self.patches:
            then, now = self.revs[have], self.revs[self.rev]
            slots = [i for i, mark in enumerate(now) if i >= len(then) or mark != then[i]]
            if len(slots) > len(now) // 2:
                return None
            calls, puts = (",".join([table[i] for i in slots]) for table in self.tables)
            text = (
                f'{self.light[:-1]},"oi_rev":"{self.rev}","oi_patch":{{"from":"{have}","slots":{json.dumps(slots)},'
                f'"call_oi":[{calls}],"put_oi":[{puts}]}}}}'
            )
            self.patches[have] = gzip.compress(text.encode(), 5)
        return self.patches[have]


_chains: dict[tuple[str, str], _Chain] = {}
_last_spots: dict[tuple[str, date], tuple] = {}   # (index, day) -> (good until, last spot, the close before)
_closes: dict[date, dict] = {}   # day -> {index: {"spot", "fut": {EXPIRY: close}}}, kept in system_settings


async def nearest_expiry(source, index: str) -> str | None:
    """The nearest expiry: from Angel's contract file or, while Angel refuses it (for hours on 25
    and 26 Dec 2026, and every restart asks again), from the readings we have stored ourselves."""
    try:
        found = await oi_expiries.resolve_target_expiries(source, index)
        if found:
            return found[0]
    except Exception as e:  # noqa: BLE001
        logger.warning("OI build-up: no contract file for %s (%r), using the stored expiries", index, e)
    stored = sorted((datetime.strptime(e, "%d%b%Y").date(), e) for e in await repository.stored_index_expiries(index))
    today = datetime.now(IST).date()
    return next((e for day, e in stored if day >= today), stored[-1][1] if stored else None)


async def load(app, orch, index: str, expiry: str) -> _Chain:
    """The page's answer for one chain (`body` is gzipped JSON), refreshed when it is due."""
    now = _mono.monotonic()
    c = _chains.get((index, expiry))
    if c is None:
        for key in sorted(_chains, key=lambda k: _chains[k].used)[:max(0, len(_chains) - _MAX_CHAINS + 1)]:
            del _chains[key]
        c = _chains[(index, expiry)] = _Chain(index, expiry)
    c.used = now
    if c.expires <= now:
        async with c.lock:
            if c.expires <= _mono.monotonic():      # else: another reader has just refreshed it
                try:
                    await _refresh(app.state.data_source, orch, c)
                except Exception:
                    if not c.body or _mono.monotonic() - c.built > 60:
                        raise
                    logger.exception("OI build-up: refresh failed for %s %s, keeping the last answer", index, expiry)
                    c.expires = _mono.monotonic() + 5
    return c


def feed(bucket: datetime, analytics_by_key: dict) -> None:
    """A bucket the collector has just stored: handed over in memory, so nobody reads it back."""
    bucket = to_ist(bucket)
    slot, idle = slot_of(bucket), _mono.monotonic() - 900
    seen: set[int] = set()
    for key, a in analytics_by_key.items():
        if not isinstance(a, dict) or id(a) in seen:
            continue
        seen.add(id(a))
        c = _chains.get((key.split(":", 1)[0], str(a.get("expiry") or "").upper()))
        if c is None or slot is None:
            continue
        if c.used < idle:                            # nobody is looking: reload on the next visit
            _chains.pop((c.index, c.expiry), None)
            continue
        day = bucket.date()
        rows = [(r["strike"], r.get("call_oi"), r.get("put_oi")) for r in a.get("strikes") or []]
        if day in c.frozen:
            if c.frozen[day] == fingerprint(rows):
                continue
            del c.frozen[day]                        # it moves after all: not a holiday
        c.pending.append((day, slot, float(a.get("spot") or 0), rows))
        c.expires = 0.0


async def record_prev_closes(source, indices) -> None:
    """Keep each index's previous close (spot and futures) while quotes still carry it.

    After the close the exchange's "close" field holds TODAY's close, so "pts today" read
    -5.6 on a day the index had moved far more (23 Dec 2026). Called with every stored
    bucket; writes about once a day."""
    now = datetime.now(IST)
    if not (hasattr(source, "index_day_closes") and MARKET_OPEN <= now.time() < _CLOSE_FIELD_END):
        return
    saved = await saved_closes(now.date())
    changed = False
    for index in indices:
        got = source.index_day_closes(index)
        mine = saved.setdefault(index, {"spot": 0.0, "fut": {}})
        if got["spot"] > 0 and not mine["spot"]:
            mine["spot"], changed = round(got["spot"], 2), True
        for contract, close in got["fut"].items():
            if contract not in mine["fut"]:
                mine["fut"][contract], changed = round(close, 2), True
    if changed:
        await repository.set_system_setting(f"oibprev:{now.date().isoformat()}", json.dumps(saved))
        await repository.prune_system_settings("oibprev:", days=8)


# --- one refresh ---------------------------------------------------------------


async def _refresh(source, orch, c: _Chain) -> None:
    now = datetime.now(IST)
    for _ in range(4):
        await _load_day(c, now)
        if c.day is None or c.data.traded(5 if c.day == now.date() else 2):
            break
        # A market holiday: the collector stored the last session's frozen chain all day.
        c.frozen[c.day] = c.data.fingerprint()
        c.day = None
    live = _live_reading(source, orch, c, now)
    # The index board at the same moment, so the page's spot and its card agree.
    board = dict(orch.indices) if c.day == session_day(now) else {}
    base = await _opening_oi(orch, c) if c.day else None
    waiting = await _futures(source, c, now) if c.day else False
    state, as_of = _state(c, now, live)
    meta = {
        "index": c.index,
        "expiry": c.expiry,
        "trade_date": c.day.isoformat() if c.day else None,
        "state": state,
        "as_of": as_of.isoformat() if as_of else None,
        # After hours a futures read that failed gets a few more chances, a minute apart.
        "poll_s": min(_next_poll(now, waiting),
                      60 if c.day and _is_over(c.day, now) and not c.quote_final and c.quote_tries < 5 else 900),
        "prev_close": {k: c.prev.get(k) for k in ("spot", "futures")},
        "opening_from": base["day"].isoformat() if base and base.get("day") else None,
        "futures_contract": (c.quote or {}).get("expiry"),
        "quotes": await _quotes(c, board, now, live) if c.day else {},
    }

    def build() -> tuple:
        c.data.set_base(base["strikes"] if base else None)
        light, calls, puts = to_parts(c.data, live and live[:3], c.quote, meta)
        digest = hashlib.sha256()
        for text in (json.dumps(c.data.strikes), *calls, *puts):
            digest.update(text.encode())
        rev, axis = digest.hexdigest()[:16], hash(tuple(c.data.strikes))
        text = f'{light[:-1]},"oi_rev":"{rev}","call_oi":[{",".join(calls)}],"put_oi":[{",".join(puts)}]}}'
        marks = [hash((axis, call, put)) for call, put in zip(calls, puts)]
        return gzip.compress(text.encode(), 5), rev, light, (calls, puts), marks

    c.body, c.rev, c.light, c.tables, marks = await asyncio.to_thread(build)
    c.patches = {}
    c.revs.pop(c.rev, None)
    c.revs[c.rev] = marks                            # the newest last
    for old in list(c.revs)[:-_MAX_REVS]:
        del c.revs[old]
    # The response cache in front of the API hashes the body the same way: one ETag for both.
    c.etag = f'"{hashlib.sha256(c.body).hexdigest()[:16]}"'
    c.built = _mono.monotonic()
    if not c.pending:                                # else a bucket arrived meanwhile: refresh again
        # Never past the moment the page is told to come back (09:15 above all).
        c.expires = c.built + (_TTL_LIVE_S if meta["poll_s"] <= 15 else min(30.0, meta["poll_s"] - 1))


async def _load_day(c: _Chain, now: datetime) -> None:
    """Bring `c.data` up to the newest stored bucket of the session to show."""
    today = now.date()
    day = c.day
    if day != today:
        day = await repository.latest_index_oi_session(c.index, c.expiry, today, skip=c.frozen)
    pending, c.pending = c.pending, []
    if day is None:
        c.day, c.data = None, ChainDay()
        return
    first = day != c.day
    if first:
        c.data, c.read_to, c.read_at = ChainDay(), 0, 0.0
        c.quote, c.quote_due, c.quote_final, c.quote_tries, c.prev = None, 0.0, False, 0, {}
    else:
        await asyncio.to_thread(_merge, c.data, [p[1:] for p in pending if p[0] == day])
    # Slots that are over. The collector hands every bucket over, so after the first read
    # only what another instance stored (a deploy, a restart) is still to be looked up.
    over = (slot_of(now) or 0) if day == today and now.time() < _LIVE_END else SLOTS
    if not first:
        missing = any(not c.data.has(s) for s in range(c.read_to, over))
        if not missing or _mono.monotonic() - c.read_at < 20:
            return
    since = None if first else _slot_time(day, c.read_to)
    c.read_at = _mono.monotonic()
    try:
        async for part in repository.iter_index_oi_readings(c.index, c.expiry, day, since):
            # The final chain used to be stored as 15:39: it goes over the 15:40 reading.
            part.sort(key=lambda r: (slot_of(r[0]) or 0, r[0].minute == 39))
            await asyncio.to_thread(_merge, c.data, [(slot_of(b), spot, rows) for b, spot, rows in part])
    except Exception:
        if first:
            raise
        logger.exception("OI build-up: missing buckets of %s %s could not be read", c.index, c.expiry)
        return
    c.day, c.read_to = day, max(0, over - 1)


def _slot_time(day: date, slot: int) -> datetime:
    return to_ist(datetime.combine(day, time.fromisoformat(label(slot))))


def _merge(data: ChainDay, readings: list) -> None:
    for slot, spot, rows in readings:
        if slot is not None:
            data.put(slot, spot, rows)


def _live_reading(source, orch, c: _Chain, now: datetime) -> tuple | None:
    """(slot, spot, rows, read at) from the stream: the bucket still forming."""
    if c.day != now.date() or now.time() >= _LIVE_END or not hasattr(source, "get_live_option_chain"):
        return None
    chain = source.get_live_option_chain(c.index)
    if not chain or str(chain.get("expiry") or "").upper() != c.expiry:
        return None
    at = to_ist(datetime.fromisoformat(chain["as_of"]))
    slot = slot_of(at)
    if slot is None:
        return None
    spot = (orch.indices.get(c.index) or {}).get("ltp") or chain.get("spot") or 0.0
    return slot, float(spot), [(r["strike"], r["call_oi"], r["put_oi"]) for r in chain["strikes"]], at


async def _opening_oi(orch, c: _Chain) -> dict | None:
    """Previous session's closing OI per strike: {"day", "strikes"}, None when not on file."""
    base = await repository.load_index_prev_close_oi(c.index, c.expiry, c.day)
    if base:
        return base
    key = f"{c.index}:{c.expiry}"
    if c.day == datetime.now(IST).date() and orch.prev_close_oi.get(key):
        return {"day": orch.prev_close_date.get(key), "strikes": orch.prev_close_oi[key]}
    return None


def _state(c: _Chain, now: datetime, live: tuple | None) -> tuple[str, datetime | None]:
    if c.day is None:
        return "no_data", None
    at = live[3] if live else min(now, _slot_time(c.day, max(0, c.data.last)))
    if c.day != now.date():
        due = session_day(now)                       # the session the page should be showing by now
        since = now - to_ist(datetime.combine(due, MARKET_OPEN))
        if c.day < due and due not in c.frozen and since.total_seconds() > _DELAYED_S:
            return "outdated", at                    # nothing was collected in it: never pass this off as today's
        return ("pre_open" if is_trading_day(now.date()) and now.time() < MARKET_OPEN else "previous"), at
    if now.time() >= _LIVE_END:
        return "closed", at
    return ("live" if (now - at).total_seconds() <= _DELAYED_S else "delayed"), at


def _next_poll(now: datetime, waiting: bool) -> int:
    """Seconds until the page should ask again."""
    if waiting:
        return 6                                     # just past the API's 5 s response cache
    if is_trading_day(now.date()):
        if MARKET_OPEN <= now.time() < _LIVE_END:
            return 10
        if _LIVE_END <= now.time() < _FINAL_END:
            return 60
        to_open = (datetime.combine(now.date(), MARKET_OPEN) - now.replace(tzinfo=None)).total_seconds()
        if 0 < to_open < 900:
            return int(to_open) + 10
    return 900


# --- futures and previous closes -------------------------------------------------


async def _futures(source, c: _Chain, now: datetime) -> bool:
    """Start a futures read when one is due and give it a moment. True while the price or its
    previous close is still on its way: the page must never wait for a slow or throttled read."""
    if c.prev.get("spot") is None:
        await _spot_prev_close(source, c)
    if not hasattr(source, "fetch_index_futures"):
        return False
    over = _is_over(c.day, now)
    idle = c.quote_task is None or c.quote_task.done()
    if idle and c.quote_due <= _mono.monotonic() and not (over and c.quote_final):
        c.quote_due = _mono.monotonic() + (60.0 if over else 3.0)
        c.quote_tries += over
        c.quote_task = asyncio.create_task(_read_futures(source, c, c.day))
    if not c.quote_task.done():
        await asyncio.wait({c.quote_task}, timeout=0.3 if c.quote else 0.8)
    return not c.quote_task.done() and (c.quote is None or c.prev.get("futures") is None)


def _is_over(day: date, now: datetime) -> bool:
    return day != now.date() or now.time() >= _LIVE_END


async def _read_futures(source, c: _Chain, day: date) -> None:
    now = datetime.now(IST)
    try:
        q = await source.fetch_index_futures(c.index, c.expiry, day)
        if c.day != day or not (float(q.get("ltp") or 0) > 0 or q.get("series")):
            return                                   # throttled: the last good answer stays
        last = c.quote or {}
        c.quote = {
            "ltp": q.get("ltp") or last.get("ltp"),
            "series": q.get("series") or last.get("series") or [],
            "expiry": q.get("expiry"),
        }
        if c.prev.get("futures") is None:
            saved = (await saved_closes(day)).get(c.index) or {}
            close = (saved.get("fut") or {}).get(str(q.get("expiry") or "").upper())
            if not close and day == now.date() and now.time() < _CLOSE_FIELD_END:
                close = q.get("prev_close")
            if not close and hasattr(source, "futures_prev_close"):
                close = await source.futures_prev_close(c.index, c.expiry, day)
            if close and c.day == day:
                c.prev["futures"] = round(float(close), 2)
        c.quote_final = _is_over(day, now) and bool(q.get("series")) and c.prev.get("futures") is not None
    except Exception as e:  # noqa: BLE001 -- throttled or offline: tried again on a later refresh
        logger.warning("OI build-up: futures of %s %s unavailable: %r", c.index, c.expiry, e)


async def _spot_prev_close(source, c: _Chain) -> None:
    """The index's previous close: kept from the day's quotes, else our own last stored spot."""
    try:
        now = datetime.now(IST)
        close = ((await saved_closes(c.day)).get(c.index) or {}).get("spot")
        if not close and c.day == now.date() and now.time() < _CLOSE_FIELD_END and hasattr(source, "index_day_closes"):
            close = source.index_day_closes(c.index)["spot"]
        close = close or await repository.last_index_spot(c.index, c.day)
        if close:
            c.prev["spot"] = round(float(close), 2)
    except Exception:
        logger.exception("OI build-up: previous close of %s unavailable", c.index)


async def _quotes(c: _Chain, board: dict, now: datetime, live: tuple | None) -> dict:
    """The index cards: price, change since the previous close, high and low of the day shown.

    While the market trades they are the live index board. Afterwards the price is the index's
    last stored reading, the one its own page shows: after a restart on a weekend the board is
    empty for as long as Angel does not answer (27 Dec 2026). None = not known."""
    trading, out = not _is_over(c.day, now), {}
    for name in _CARDS:
        q = board.get(name) or {}
        price = float((live[1] if live and name == c.index else q.get("ltp")) or 0) if trading else 0.0
        # open 0 = Angel does not keep this index up to date: its change means nothing.
        change, pct = (q.get("change"), q.get("pct_change")) if price and q.get("open") else (None, None)
        if change is None:
            spot, prev = await _last_spot(name, c.day)
            price = price or spot
            if price and prev:
                change, pct = price - prev, (price / prev - 1) * 100
        out[name] = {
            "price": round(price, 2) or None,
            "change": None if change is None else round(change, 2),
            "change_pct": None if pct is None else round(pct, 2),
            "high": q.get("high") or None,
            "low": q.get("low") or None,
        }
    return out


async def _last_spot(index: str, day: date) -> tuple[float, float]:
    """(the index's last stored spot of `day`, its close before that day), looked up once a minute."""
    until, spot, prev = _last_spots.get((index, day), (0.0, 0.0, 0.0))
    if until <= _mono.monotonic():
        try:
            spot = await repository.last_index_spot(index, day + timedelta(days=1), since=day)
            prev = ((await saved_closes(day)).get(index) or {}).get("spot") or await repository.last_index_spot(index, day)
        except Exception:                            # the cards must never cost the page
            logger.exception("OI build-up: last spot of %s unavailable", index)
        for old in [k for k in _last_spots if k[1] != day]:
            del _last_spots[old]
        _last_spots[(index, day)] = (_mono.monotonic() + 60, spot, prev)
    return spot, prev


async def saved_closes(day: date) -> dict:
    saved = _closes.get(day)
    if saved is None:
        stored = await repository.get_system_setting(f"oibprev:{day.isoformat()}", "")
        saved = _closes.setdefault(day, json.loads(stored or "{}"))
        for old in sorted(_closes)[:-4]:
            del _closes[old]
    return saved
