"""Shared response builders for the dashboard's read endpoints.

The REST routes and the WebSocket full-state broadcast both build the stocks /
CZ / OI / SP payloads from the engine state. Keeping the builders here means the
two transports can never drift out of shape: whatever a WS ``*_update`` frame
carries is exactly what ``GET /api/*`` would return for the same state.
"""

from __future__ import annotations

import logging
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.core.timeframes import SP_PANEL_WINDOW_END, SP_PANEL_WINDOW_START, is_trading_day, session_day, to_ist
from app.db.models import BreakoutEvent
from app.db.session import get_sessionmaker
from app.services import scz_groups

_IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)

# Maps the uppercase sector strings stored in instruments to the short sector_id
# keys expected by the frontend.
_SECTOR_ID: dict[str, str] = {
    "IT": "it",
    "PHARMA": "pharma",
    "BANKING": "banking",
    "BANK": "banking",
    "POWER": "power",
    "AUTO": "auto",
    "FMCG": "fmcg",
    "METAL": "metal",
    "OIL & GAS": "oilgas",
    "OIL AND GAS": "oilgas",
    "INFRA": "infra",
    "FINANCE": "finance",
    "FINANCIAL SERVICES": "finance",
}


def event_belongs_to_day(event_time_ist: datetime | None, day) -> bool:
    """Does this BreakoutEvent row really describe `day`?

    A row carries both a trade_date label and the breakout_time of the candle
    that produced it. Only the candle is evidence: a scan that ran against a
    book still holding yesterday's minutes -- which happens while ~200 symbols
    rehydrate through a rate-limited broker API after a restart -- used to be
    filed under today, and the board then showed an 11:15 AM break at 10:54.
    Rows whose candle is from another day are not today's data.
    """
    if event_time_ist is None:
        return False
    return event_time_ist.astimezone(_IST).date() == day


def breakout_panel_fields(
    high: float | None, low: float | None, event_time_ist: datetime | None, sp: float | None = None
) -> dict:
    """1H SP Breakout Panel fields for one BreakoutEvent row.

    - ``one_hour_sp``: 1H SP in the direction of the break -- LONG for a breakout,
      SHORT for a breakdown. (``sp["1H"]`` of the row is the SP Structure value: it
      follows the stock's first 5M candle, so a stock that opened red and then broke
      out read 5 there when its breakout SP is 95.)
    - ``one_hour_range_pct``: size of the 09:15-10:15 zone as a % of its low,
      ``(high - low) / low * 100`` rounded to 2 dp. ``None`` if unusable.
    - ``sp_panel_eligible``: the event's candle closed after 10:15 and no later
      than 11:15 IST, i.e. it belongs on the Sector Scope panel.

      The engine itself has no upper cutoff (Part 3 counts a break at any time
      after 10:15), but THIS PAGE shows only the 10:15-11:15 window. Later
      events stay detected and stored; they just do not belong here.
    """
    range_pct = None
    if (
        isinstance(high, (int, float))
        and isinstance(low, (int, float))
        and low > 0
        and high >= low
    ):
        range_pct = round((high - low) / low * 100, 2)
    eligible = False
    if event_time_ist is not None:
        t = event_time_ist.time()
        eligible = SP_PANEL_WINDOW_START < t <= SP_PANEL_WINDOW_END
    return {
        "one_hour_high": high,
        "one_hour_low": low,
        "one_hour_range_pct": range_pct,
        "one_hour_sp": sp,
        "sp_panel_eligible": eligible,
    }


def sector_id(sector: str) -> str:
    return _SECTOR_ID.get(
        sector.upper(), sector.lower().replace(" ", "_").replace("&", "").replace("__", "_")
    )


def _fmt_event_time(t_ist: datetime) -> str:
    """"10:16 AM" from an IST datetime (no %-I: not portable to Windows)."""
    return t_ist.strftime("%I:%M %p").lstrip("0")


async def _breakout_maps(orch, today) -> tuple[dict, dict, dict]:
    """(breakout_by_symbol, breakdown_by_symbol, panel_by_symbol) for `today`.

    The Sector Scope board renders from these three maps, so what they contain
    is exactly what a trader sees.

    The LIVE scan (``orch.state.breakout_filter``, refreshed every 15s) is the
    source of truth whenever the engine has judged today. The BreakoutEvent
    table is an append/upsert-only log -- nothing ever deletes a row -- so it
    cannot be the display's source: when the 09:15-10:15 zone is later repaired
    (a tick-sampled minute replaced by the broker's exact OHLC widens the zone's
    high/low), a break detected against the narrower zone stops qualifying and
    the engine correctly drops it, but its DB row stays forever. That is how
    stocks that never actually broke out kept sitting on the board. Reading the
    live scan also takes the DB round-trip out of the display path, so a break
    reaches the screen on the scan that found it instead of a write later.

    The DB is still the fallback, per symbol, for the one case the live scan
    cannot answer: a restart. A symbol whose book does not hold today's candles
    yet, or whose 09:15-10:15 zone is not exact yet, is SKIPPED by the scan --
    it has not been judged at all, and dropping its row would blank real events
    off the board (23 Dec 2026: "0 breakouts" for up to two minutes after every
    restart, with 83 on file). So a DB row survives until the engine has judged
    that symbol (``Orchestrator.breakout_judged``); from then on the engine's
    verdict wins, including a verdict of "no break".
    """
    breakout_by_sym: dict[str, str] = {}
    breakdown_by_sym: dict[str, str] = {}
    panel_by_sym: dict[str, dict] = {}

    live_symbols: set[str] = set()
    scanned_today = getattr(orch.state, "breakout_scan_date", None) == today
    if scanned_today:
        for e in orch.state.breakout_filter:
            t = getattr(e, "breakout_time", None)
            if not event_belongs_to_day(t, today):
                continue
            t_ist = t.astimezone(_IST)
            live_symbols.add(e.symbol)
            if e.direction == "BREAKOUT":
                breakout_by_sym[e.symbol] = _fmt_event_time(t_ist)
            else:
                breakdown_by_sym[e.symbol] = _fmt_event_time(t_ist)
            panel_by_sym[e.symbol] = breakout_panel_fields(
                e.one_hour_high, e.one_hour_low, t_ist, e.one_hour_sp
            )

    # Once the engine has judged every tracked stock, each stored row would be
    # ignored below. Skip the read, so a new break does not wait on a database
    # round-trip to reach the screen.
    insts = getattr(orch, "instruments", None) or []
    if scanned_today and insts and all(orch.breakout_judged(i.symbol, today) for i in insts):
        return breakout_by_sym, breakdown_by_sym, panel_by_sym

    try:
        sm = get_sessionmaker()
        async with sm() as db:
            rows = (
                (await db.execute(select(BreakoutEvent).where(BreakoutEvent.trade_date == today)))
                .scalars()
                .all()
            )
        for ev in rows:
            if ev.symbol in live_symbols:
                continue  # live scan already answered for this stock
            if not event_belongs_to_day(ev.breakout_time, today):
                continue
            if scanned_today and orch.breakout_judged(ev.symbol, today):
                # The engine looked at today's candles for this stock and
                # reported no break: the row is a retraction, not news.
                continue
            t_ist = ev.breakout_time.astimezone(_IST)
            if ev.direction == "BREAKOUT":
                breakout_by_sym[ev.symbol] = _fmt_event_time(t_ist)
            else:
                breakdown_by_sym[ev.symbol] = _fmt_event_time(t_ist)
            panel_by_sym[ev.symbol] = breakout_panel_fields(
                ev.one_hour_high, ev.one_hour_low, t_ist, ev.one_hour_sp
            )
    except Exception:
        # Non-fatal: a DB blip must not blank the board. The live scan's own
        # rows (already collected above) still go out.
        logger.warning("breakout board: stored breaks unreadable, showing the live scan only", exc_info=True)

    return breakout_by_sym, breakdown_by_sym, panel_by_sym


# --- Sector Scope board: how fresh, how complete, and its prices --------------


def _board_price(orch, symbol: str, today) -> tuple[float | None, float | None]:
    """(newest price, day % against the previous close); None where unknown."""
    price, _at = orch.newest_price(symbol)
    if not price:
        return None, None
    return round(price, 2), orch.prev_closes.change_pct(symbol, price, orch.day_open(symbol, today), today)


def board_status(orch, now: datetime) -> dict:
    """What the page needs to say honestly how live it is.

    - ``trade_date`` the session on the board: today's from the open on, until then the last one
    - ``phase``    pre | open | auction | closed (exchange session, IST)
    - ``as_of``    time of that session's newest price in the engine; None before the first
    - ``delay_s``  how far that is behind the clock; only while trading runs
    - ``judged``   stocks the scan has really looked at, of ``tracked``
    """
    from app.engine.sector_flux import session_phase

    now = now.astimezone(_IST)
    today = session_day(now)
    phase = session_phase(now) if is_trading_day(now.date()) else "closed"
    as_of = orch.last_candle_at if orch.feed_source == "rest_fallback" else orch.sp_tracker.feed_last
    if as_of is None or as_of.astimezone(_IST).date() != today:
        # nothing live yet (just restarted): the newest stored minute
        ends = [b.latest_minute_end() for b in list(orch.books.values()) if b.trading_date == today]
        as_of = datetime.combine(today, max(ends), tzinfo=_IST) if ends else None
    return {
        "trade_date": today.isoformat(),
        "phase": phase,
        "as_of": as_of.astimezone(_IST).isoformat(timespec="seconds") if as_of else None,
        "delay_s": max(0, int((now - as_of).total_seconds())) if as_of and phase == "open" else None,
        "judged": sum(1 for i in orch.instruments if orch.breakout_judged(i.symbol, today)),
        "tracked": len(orch.instruments),
    }


def build_board_prices(orch, now: datetime) -> dict:
    """The small frame between two full pushes: newest price and day % of the
    stocks on the board, as {symbol: [price, day %]}."""
    now = now.astimezone(_IST)
    today = now.date()
    prices = {}
    for e in list(orch.state.breakout_filter):
        t = e.breakout_time.astimezone(_IST)
        if t.date() == today and SP_PANEL_WINDOW_START < t.time() <= SP_PANEL_WINDOW_END:
            price, pct = _board_price(orch, e.symbol, today)
            if price is not None:
                prices[e.symbol] = [price, pct]
    status = board_status(orch, now)
    return {"event": "board_prices", "as_of": status["as_of"], "delay_s": status["delay_s"],
            "phase": status["phase"], "prices": prices}


async def build_stocks_payload(orch, sector: str | None = None) -> dict:
    """The ``/api/stocks`` body: one row per tracked F&O stock.

    ``sector`` is the raw query value (case-insensitive); ``None`` returns the
    full universe. Never raises -- an empty ``stocks`` list means "none match".
    Plain JSON types only (times are IST ISO strings), so callers can send it
    without the generic datetime walk, which cost four times the build itself.
    """
    # Per-stock SP values from the latest SP snapshot, keyed by symbol.
    sp_by_symbol: dict[str, dict] = {}
    rank_by_symbol: dict[str, int] = {}
    for ranked in orch.state.sp_view.get("sectors", {}).values():
        for s in ranked:
            sp_by_symbol[s.symbol] = s.sp
            if s.rank is not None:
                rank_by_symbol[s.symbol] = s.rank

    # Today's breakout / breakdown events, live engine first (see
    # _breakout_maps for why the DB alone is not enough).
    now = datetime.now(_IST)
    today = session_day(now)
    breakout_by_sym, breakdown_by_sym, panel_by_sym = await _breakout_maps(orch, today)

    wanted = sector.upper() if sector else None
    stock_rows = []
    for inst in orch.instruments:
        if wanted and inst.sector.upper() != wanted:
            continue
        if inst.is_nifty:
            category = "NIFTY"
        elif inst.is_liquid:
            category = "NON_NIFTY_LIQUID"
        else:
            category = "NON_NIFTY"

        sp = sp_by_symbol.get(inst.symbol, {})
        ltp = orch.last_prices.get(inst.symbol, 0.0)
        chg = round(orch.pct_changes.get(inst.symbol, 0.0), 2)
        live_price, day_change = _board_price(orch, inst.symbol, today)

        stock_rows.append(
            {
                "symbol": inst.symbol,
                "name": inst.name,
                "sector": inst.sector,
                "sector_id": sector_id(inst.sector),
                "is_nifty": inst.is_nifty,
                "is_liquid": inst.is_liquid,
                "category": category,
                "last_price": ltp,
                "pct_change": chg,
                # aliases consumed by Watchlist / Sector Scope / SP Breakout Panel
                "ltp": ltp,
                "chg": chg,
                # Sector Scope board: the newest trade and its change against the
                # previous close. (pct_change above runs from the 09:15 open and
                # feeds the engine; it is not the day % a broker shows.)
                "live_price": live_price,
                "day_change_pct": day_change,
                "sp": sp,
                "sector_rank": rank_by_symbol.get(inst.symbol),
                "breakout_time": breakout_by_sym.get(inst.symbol),
                "breakdown_time": breakdown_by_sym.get(inst.symbol),
                # 1H SP Breakout Panel (Sector Scope): zone range + 10:15-11:15 window
                **panel_by_sym.get(inst.symbol, breakout_panel_fields(None, None, None)),
                # momentum scores: 0-100 int from SP values
                "m5": min(100, max(0, int(sp.get("5M", 0) or 0))),
                "m10": min(100, max(0, int(sp.get("10M", 0) or 0))),
                "m15": min(100, max(0, int(sp.get("15M", 0) or 0))),
                "m30": min(100, max(0, int(sp.get("30M", 0) or 0))),
                "m60": min(100, max(0, int(sp.get("1H", 0) or 0))),
            }
        )

    return {
        "count": len(stock_rows),
        "sector": wanted,
        "sp_finalized": orch.state.sp_finalized,
        "active_timeframe": orch.state.sp_view.get("active_timeframe"),
        "updated_at": to_ist(orch.state.updated_at).isoformat() if orch.state.updated_at else None,
        "board": board_status(orch, now),
        "stocks": stock_rows,
    }


def cz_status(orch, now: datetime) -> dict:
    """How live the CZ page is: ``board_status`` plus

    - ``ready``         False while the server is starting: the zones are incomplete
    - ``session_date``  the day the zones are from (the last session's stay up before
                        11:00, on weekends and on holidays); None without zones
    """
    days = [e.formation_time for evts in list(orch.state.cz_events.values()) for e in evts[:1]]
    status = board_status(orch, now)
    status.pop("judged")
    today = now.astimezone(_IST).date().isoformat()
    if status["trade_date"] != today:       # the page then names the day of the zones, not a time
        status.update(trade_date=today, as_of=None)
    return {
        **status,
        "ready": not orch.restoring and bool(orch.instruments),
        "session_date": to_ist(max(days)).date().isoformat() if days else None,
    }


async def build_cz_payload(orch) -> list[dict]:
    """Every CZ event as a dict with the frontend ``category`` attached,
    broken zones first, each group oldest first."""
    category = scz_groups.categories(orch)
    out = []
    for events in list(orch.state.cz_events.values()):
        for e in events:
            row = e.model_dump()
            row["category"] = category.get(e.symbol, "NON_NIFTY")
            out.append(row)
    # Coerce any naive datetime to IST before comparing: a single offset-naive
    # value (e.g. a DB-rehydrated event) would otherwise raise TypeError and
    # 500 the whole endpoint + kill the WS broadcast loop.
    def _key(e: dict):
        dt = e.get("breakout_time") or e["formation_time"]
        if isinstance(dt, datetime) and dt.tzinfo is None:
            dt = to_ist(dt)
        return (e["breakout_time"] is None, dt)

    out.sort(key=_key)
    return out


def build_oi_payload(orch, sector: str | None = None) -> dict:
    """The ``/api/oi`` body: per-stock futures OI buildup. Never raises."""
    wanted = sector.upper() if sector else None
    rows = [s.model_dump() for s in orch.state.stock_oi if not wanted or s.sector.upper() == wanted]
    return {
        "count": len(rows),
        "sector": wanted,
        "updated_at": orch.state.oi_updated_at,
        "stocks": rows,
    }


def build_sp_meta(orch) -> dict:
    """Lightweight SP headline (finalization + active timeframe)."""
    return {
        "finalized": orch.state.sp_finalized,
        "active_timeframe": orch.state.sp_view.get("active_timeframe"),
        "updated_at": orch.state.updated_at,
    }


# --- SP Structure board -------------------------------------------------------

# The first hour as twelve 5-minute candles, labelled by their CLOSE time.
SP_STRUCTURE_SLOTS = [f"{(555 + 5 * i) // 60:02d}:{(555 + 5 * i) % 60:02d}" for i in range(1, 13)]


def build_sp_structure_payload(orch) -> dict:
    """Everything the SP Structure board needs, for every F&O stock, in one body.

    Every value is the SP of ONE candle from 09:15 to a 5M close (09:20 ...
    10:15): open of 09:15, highest high, lowest low, close at that time. The
    candle per close is the official one, locked for the day about a minute after
    the close (``app/engine/sp_official.py``); until then the exchange's own day
    open/high/low with the LTP at that close (``app/engine/sp_live.py``). Per stock:

      slot_long / slot_short  LONG and SHORT SP at each finished close
      slot_sp                 the SP in the stock's bias (LONG if its first 5M
                              candle closed up, SHORT if down; doji shifts on)
      slot_ohlc               the cumulative candle behind each value
      slot_src                official | broker | exchange | ticks
      sp / long / short       the same at 5M/10M/15M/30M/1H (= slots 0/1/2/5/11)
      stale                   indexes of closed slots whose value is an earlier
                              one: no price reached that close yet
      live                    the forming value right now (until 10:15)

    ``pct_change`` / ``last_price`` are None when unknown, never 0: a made-up
    0.00% drags the sector average and the advance / decline count.
    ``sectors`` is the average % change of each sector's known stocks, the same
    rule as Sector Scope. ``feed_delay_s`` (first hour only) is how far the
    newest price received is behind the clock. ``confirmed`` counts the stocks
    whose every finished value is official: those can not change any more.

    Pure in-memory read (no DB). Called in a worker thread by the route.
    """
    from app.engine.sp_live import TF_SLOT
    from app.engine.sp_math import BULLISH, BEARISH, long_short_sp, resolve_bias

    now = datetime.now(_IST)
    rank_by_symbol = {}
    for ranked in orch.state.sp_view.get("sectors", {}).values():
        for s in ranked:
            rank_by_symbol[s.symbol] = s.rank

    trade_date = None
    rows = []
    sector_pct: dict[str, list[float]] = {}
    for inst in orch.instruments:
        chg = orch.pct_changes.get(inst.symbol)
        in_sector = sector_pct.setdefault(inst.sector, [])
        if chg is not None:
            in_sector.append(chg)
        r = orch.resolved_slots(inst.symbol, now)
        if r["date"] is not None:
            trade_date = max(trade_date, r["date"]) if trade_date else r["date"]
        done = r["done"]
        slots = r["slots"][:done]
        locked = r.get("official") or [False] * done

        oc = {tf: (slots[i][0], slots[i][3]) for tf, i in TF_SLOT.items() if i < done and slots[i]}
        live = r["live"]
        if not oc and live is not None:
            oc = {"5M": (live[0], live[3])}  # first 5M still forming: provisional bias
        bias = resolve_bias(oc) if oc else BULLISH

        slot_long, slot_short, slot_sp, slot_ohlc = [], [], [], []
        for c in slots:
            if c is None:
                slot_long.append(None); slot_short.append(None); slot_sp.append(None); slot_ohlc.append(None)
                continue
            lo, sh = long_short_sp(c[1], c[2], c[3])
            slot_long.append(lo)
            slot_short.append(sh)
            slot_sp.append(sh if bias == BEARISH else lo)
            slot_ohlc.append([round(x, 2) for x in c])

        def _tf(arr):
            return {tf: arr[i] for tf, i in TF_SLOT.items() if i < done and arr[i] is not None}

        live_body = None
        if live is not None:
            lo, sh = long_short_sp(live[1], live[2], live[3])
            live_body = {
                "slot": r["live_slot"],
                "long": lo,
                "short": sh,
                "sp": sh if bias == BEARISH else lo,
                "ohlc": [round(x, 2) for x in live],
            }

        if inst.is_nifty:
            category = "NIFTY"
        elif inst.is_liquid:
            category = "NON_NIFTY_LIQUID"
        else:
            category = "NON_NIFTY"

        rows.append(
            {
                "symbol": inst.symbol,
                "sector": inst.sector,
                "category": category,
                "is_nifty": inst.is_nifty,
                "is_liquid": inst.is_liquid,
                "bias": bias,
                "sp": _tf(slot_sp),
                "long": _tf(slot_long),
                "short": _tf(slot_short),
                "rank": rank_by_symbol.get(inst.symbol),
                "pct_change": round(chg, 2) if chg is not None else None,
                "last_price": orch.last_prices.get(inst.symbol) or None,
                "slot_sp": slot_sp,
                "slot_long": slot_long,
                "slot_short": slot_short,
                "slot_ohlc": slot_ohlc,
                "slot_src": ["official" if locked[i] else r["src"][i] for i in range(done)],
                "stale": [i for i in range(done) if r["stale"][i]],
                "live": live_body,
            }
        )

    # How much of the universe the board can actually show. A stock with no
    # 09:15-10:15 candles has no SP at all, so without this the page cannot
    # tell "this stock has no SP" from "this stock's first hour is still being
    # recovered" -- the scheduler's sp_first_hour_repair job fills the rest in.
    # A row whose newest finished value is still an old one is not ready either.
    covered = sum(
        1 for r in rows if r["sp"] and len(r["slot_sp"]) - 1 not in r["stale"]
    )

    confirmed = sum(1 for r in rows if r["slot_src"] and set(r["slot_src"]) == {"official"})

    is_today = trade_date == now.date() if trade_date else False
    feed_delay = None
    feed_last = orch.sp_tracker.feed_last
    if is_today and feed_last is not None and time(9, 15) <= now.time() < time(10, 15):
        feed_delay = max(0, int((now - feed_last).total_seconds()))

    return {
        "trade_date": trade_date.isoformat() if trade_date else None,
        "is_today": is_today,
        "slots": SP_STRUCTURE_SLOTS,
        "covered": covered,
        "confirmed": confirmed,
        "feed_delay_s": feed_delay,
        "sectors": [
            {"sector": s, "pct_change": round(sum(v) / len(v), 2) if v else None}
            for s, v in sector_pct.items()
        ],
        "sp_finalized": orch.state.sp_finalized,
        "active_timeframe": orch.state.sp_view.get("active_timeframe"),
        "updated_at": orch.state.updated_at,
        "count": len(rows),
        "stocks": rows,
    }
