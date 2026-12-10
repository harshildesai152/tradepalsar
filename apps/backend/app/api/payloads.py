"""Shared response builders for the dashboard's read endpoints.

The REST routes and the WebSocket full-state broadcast both build the stocks /
CZ / OI / SP payloads from the engine state. Keeping the builders here means the
two transports can never drift out of shape: whatever a WS ``*_update`` frame
carries is exactly what ``GET /api/*`` would return for the same state.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.core.timeframes import SP_PANEL_WINDOW_END, SP_PANEL_WINDOW_START, to_ist
from app.db.models import BreakoutEvent
from app.db.session import get_sessionmaker

_IST = ZoneInfo("Asia/Kolkata")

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


def breakout_panel_fields(
    high: float | None, low: float | None, event_time_ist: datetime | None
) -> dict:
    """1H SP Breakout Panel fields for one BreakoutEvent row.

    - ``one_hour_range_pct``: size of the 09:15-10:15 zone as a % of its low,
      ``(high - low) / low * 100`` rounded to 2 dp. ``None`` if unusable.
    - ``sp_panel_eligible``: the event's candle closed after 10:15 and no later
      than 11:15 IST, i.e. it belongs on the Sector Scope panel.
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
        "sp_panel_eligible": eligible,
    }


def sector_id(sector: str) -> str:
    return _SECTOR_ID.get(
        sector.upper(), sector.lower().replace(" ", "_").replace("&", "").replace("__", "_")
    )


async def build_stocks_payload(orch, sector: str | None = None) -> dict:
    """The ``/api/stocks`` body: one row per tracked F&O stock.

    ``sector`` is the raw query value (case-insensitive); ``None`` returns the
    full universe. Never raises -- an empty ``stocks`` list means "none match".
    """
    # Per-stock SP values from the latest SP snapshot, keyed by symbol.
    sp_by_symbol: dict[str, dict] = {}
    rank_by_symbol: dict[str, int] = {}
    for ranked in orch.state.sp_view.get("sectors", {}).values():
        for s in ranked:
            sp_by_symbol[s.symbol] = s.sp
            if s.rank is not None:
                rank_by_symbol[s.symbol] = s.rank

    # Today's breakout / breakdown times from DB (one query, two dicts).
    today = datetime.now(_IST).date()
    breakout_by_sym: dict[str, str] = {}
    breakdown_by_sym: dict[str, str] = {}
    panel_by_sym: dict[str, dict] = {}
    try:
        sm = get_sessionmaker()
        async with sm() as db:
            rows = (
                (await db.execute(select(BreakoutEvent).where(BreakoutEvent.trade_date == today)))
                .scalars()
                .all()
            )
        for ev in rows:
            t_ist = ev.breakout_time.astimezone(_IST)
            t_str = t_ist.strftime("%I:%M %p").lstrip("0")  # "9:15 AM" (cross-platform)
            if ev.direction == "BREAKOUT":
                breakout_by_sym[ev.symbol] = t_str
            else:
                breakdown_by_sym[ev.symbol] = t_str
            panel_by_sym[ev.symbol] = breakout_panel_fields(
                ev.one_hour_high, ev.one_hour_low, t_ist
            )
    except Exception:
        pass  # non-fatal; breakout_time / breakdown_time will be null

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
        "updated_at": orch.state.updated_at,
        "stocks": stock_rows,
    }


def _symbol_category(orch, symbol: str) -> str:
    inst = next((i for i in orch.instruments if i.symbol == symbol), None)
    if inst is None:
        return "NON_NIFTY"
    if inst.is_nifty:
        return "NIFTY"
    if inst.is_liquid:
        return "NON_NIFTY_LIQUID"
    return "NON_NIFTY"


async def build_cz_payload(orch) -> list[dict]:
    """Every CZ event as a dict with the frontend ``category`` attached,
    sorted most-recent first (breakouts/breakdowns before formations)."""
    out = []
    for events in orch.state.cz_events.values():
        for e in events:
            row = e.model_dump()
            row["category"] = _symbol_category(orch, e.symbol)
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

    Per stock: the engine's cumulative SP per timeframe (5M..1H) and fixed bias
    -- exactly what ``/api/stocks`` reports -- plus the first hour's twelve 5M
    candles and a CUMULATIVE SP at every 5M close (Regular view).

    ``slot_sp[i]`` is the SP of ONE candle running from 09:15 to that slot's
    close: open of 09:15, highest high, lowest low, close of the slot -- the
    same construction the engine uses for its timeframes (``fold`` / ``merge``),
    with the same ``directional_sp`` and bias. So 09:20 == 5M, 09:25 == 10M,
    09:30 == 15M, 09:45 == 30M and 10:15 == 1H, and the two views agree.
    It is NOT the SP of the single 5-minute candle.

    Only FINISHED 5M candles are returned for today; before the open / on a
    weekend the candle books hold the last session (rehydrated on startup), so
    the board shows that session's complete first hour instead of nothing.
    Pure in-memory read (no DB), so it is cheap enough to poll.
    """
    from app.engine.sp_math import bias_from_candle, directional_sp

    now = datetime.now(_IST)
    sp_by_symbol = {}
    for ranked in orch.state.sp_view.get("sectors", {}).values():
        for s in ranked:
            sp_by_symbol[s.symbol] = s

    trade_date = None
    rows = []
    for inst in orch.instruments:
        book = orch.books.get(inst.symbol)
        candles = book.first_hour_candles(5) if book is not None else []
        if candles:
            day = candles[0].start.astimezone(_IST).date()
            trade_date = max(trade_date, day) if trade_date else day
            if day == now.date():
                # drop the bucket that is still forming
                candles = [c for c in candles if c.start.astimezone(_IST) + timedelta(minutes=5) <= now]

        stock_sp = sp_by_symbol.get(inst.symbol)
        bias = stock_sp.bias if stock_sp is not None else None
        if bias is None and candles:
            bias = bias_from_candle(candles[0].open, candles[0].close)
        bias = bias or "bullish"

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
                "sp": dict(stock_sp.sp) if stock_sp is not None else {},
                "rank": stock_sp.rank if stock_sp is not None else None,
                "pct_change": round(orch.pct_changes.get(inst.symbol, 0.0), 2),
                "last_price": orch.last_prices.get(inst.symbol, 0.0),
                "candles": [
                    {"o": round(c.open, 2), "h": round(c.high, 2), "l": round(c.low, 2), "c": round(c.close, 2)}
                    for c in candles
                ],
                "slot_sp": _cumulative_slot_sp(candles, bias, directional_sp),
            }
        )

    return {
        "trade_date": trade_date.isoformat() if trade_date else None,
        "is_today": trade_date == now.date() if trade_date else False,
        "slots": SP_STRUCTURE_SLOTS,
        "sp_finalized": orch.state.sp_finalized,
        "active_timeframe": orch.state.sp_view.get("active_timeframe"),
        "updated_at": orch.state.updated_at,
        "count": len(rows),
        "stocks": rows,
    }


def _cumulative_slot_sp(candles: list, bias: str, directional_sp) -> list:
    """SP from 09:15 up to each 5M close, placed by the candle's slot.

    A missing 5M bucket (no ticks) leaves None in its slot instead of shifting
    later values left; the running 09:15 candle simply carries on.
    """
    open_minute = 9 * 60 + 15
    out: list = [None] * len(SP_STRUCTURE_SLOTS)
    last = -1
    running = None
    for c in candles:
        t = c.start.astimezone(_IST)
        idx = (t.hour * 60 + t.minute - open_minute) // 5
        if not 0 <= idx < len(out):
            continue
        running = c if running is None else running.merge(c)
        out[idx] = directional_sp(running.high, running.low, running.close, bias)
        last = max(last, idx)
    return out[: last + 1]
