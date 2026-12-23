"""GET /api/sp/structure body: LONG and SHORT SP of the 09:15-to-close candle
at every 5M close of the first hour, from the exact sources (sp_live)."""

from datetime import datetime, timedelta
from types import SimpleNamespace

from app.api import payloads
from app.api.payloads import SP_STRUCTURE_SLOTS, build_sp_structure_payload
from app.core.timeframes import IST
from app.engine.sp_live import SpTracker, resolve_slots
from app.engine.sp_math import long_short_sp
from app.models.domain import Instrument, StockSP
from tests.conftest import DAY, book_from_minutes, minute_candle


def _first_hour(symbol: str, up: bool) -> list:
    """60 one-minute candles 09:15-10:14 drifting up (or down) by 1 per minute."""
    out = []
    for i in range(60):
        h, m = divmod(9 * 60 + 15 + i, 60)
        o = 1000 + (i if up else -i)
        c = o + (1 if up else -1)
        out.append(minute_candle(symbol, h, m, o, max(o, c) + 0.5, min(o, c) - 0.5, c))
    return out


def _orch(stocks: dict[str, bool], ranks: dict[str, int] | None = None, tracker=None):
    instruments = [Instrument(symbol=s, token=str(i), sector="IT", is_nifty=(i == 0)) for i, s in enumerate(stocks)]
    books = {s: book_from_minutes(s, _first_hour(s, up)) for s, up in stocks.items()}
    ranked = [StockSP(symbol=s, sector="IT", sp={}, bias="bullish", rank=r) for s, r in (ranks or {}).items()]
    state = SimpleNamespace(sp_view={"sectors": {"IT": ranked}, "active_timeframe": "1H"}, sp_finalized=True, updated_at=None)
    tracker = tracker or SpTracker()
    orch = SimpleNamespace(instruments=instruments, books=books, state=state, pct_changes={}, last_prices={}, sp_tracker=tracker)
    orch.resolved_slots = lambda sym, now=None: resolve_slots(books.get(sym), tracker, sym, now or datetime.now(IST))
    return orch


def _cum(minutes, upto):
    part = [c for c in minutes if c.start < upto]
    return part[0].open, max(c.high for c in part), min(c.low for c in part), part[-1].close


def test_slots_are_the_twelve_5m_closes_of_the_first_hour():
    assert SP_STRUCTURE_SLOTS[0] == "09:20" and SP_STRUCTURE_SLOTS[-1] == "10:15" and len(SP_STRUCTURE_SLOTS) == 12


def test_every_slot_has_long_and_short_of_the_0915_cumulative_candle():
    body = build_sp_structure_payload(_orch({"INFY": True}, {"INFY": 1}))
    assert body["trade_date"] == DAY.date().isoformat() and body["is_today"] is False
    row = body["stocks"][0]
    assert row["category"] == "NIFTY" and row["rank"] == 1 and row["bias"] == "bullish"
    mins = _first_hour("INFY", True)
    for i in range(12):
        o, h, l, c = _cum(mins, IST.localize(DAY.replace(hour=9, minute=20)) + timedelta(seconds=300 * i))
        lo, sh = long_short_sp(h, l, c)
        assert row["slot_long"][i] == lo and row["slot_short"][i] == sh
        assert row["slot_ohlc"][i] == [o, h, l, c]
        assert row["slot_sp"][i] == lo  # bullish bias -> LONG
    assert row["slot_src"] == ["broker"] * 12
    for tf, i in [("5M", 0), ("10M", 1), ("15M", 2), ("30M", 5), ("1H", 11)]:
        assert row["sp"][tf] == row["slot_sp"][i]
        assert row["long"][tf] == row["slot_long"][i] and row["short"][tf] == row["slot_short"][i]


def test_bearish_bias_shows_short_sp():
    row = build_sp_structure_payload(_orch({"TCS": False}))["stocks"][0]
    assert row["bias"] == "bearish"
    assert row["slot_sp"] == row["slot_short"] and row["rank"] is None


def test_today_only_closed_slots_plus_live_value(monkeypatch):
    class _Now(datetime):
        @classmethod
        def now(cls, tz=None):
            return IST.localize(DAY.replace(hour=9, minute=42))

    monkeypatch.setattr(payloads, "datetime", _Now)
    t = SpTracker()
    t.on_quote("INFY", IST.localize(DAY.replace(hour=9, minute=41, second=50)), 1027, 1000, 1027.5, 999.5)
    row = build_sp_structure_payload(_orch({"INFY": True}, tracker=t))["stocks"][0]
    # 09:20 ... 09:40 finished (5 values); 09:45 still forming at 09:42
    assert len(row["slot_sp"]) == 5 and "30M" not in row["sp"]
    assert row["live"]["slot"] == 5
    assert (row["live"]["long"], row["live"]["short"]) == long_short_sp(1027.5, 999.5, 1027)


def test_stock_without_candles_is_listed_empty():
    orch = _orch({"INFY": True})
    orch.instruments.append(Instrument(symbol="NEWCO", token="9", sector="AUTO", is_liquid=True))
    row = build_sp_structure_payload(orch)["stocks"][-1]
    assert row["symbol"] == "NEWCO" and row["slot_sp"] == [] and row["slot_long"] == [] and row["category"] == "NON_NIFTY_LIQUID"
    assert row["live"] is None


def test_unknown_change_is_null_and_left_out_of_the_sector_average():
    orch = _orch({"INFY": True, "TCS": True, "WIPRO": True})
    orch.pct_changes = {"INFY": 2.0, "TCS": -1.0}
    orch.last_prices = {"INFY": 1500.0}
    body = build_sp_structure_payload(orch)
    assert [r["pct_change"] for r in body["stocks"]] == [2.0, -1.0, None]
    assert [r["last_price"] for r in body["stocks"]] == [1500.0, None, None]
    assert body["sectors"] == [{"sector": "IT", "pct_change": 0.5}]


def test_stale_slot_is_marked_and_not_counted_as_covered(monkeypatch):
    class _Now(datetime):
        @classmethod
        def now(cls, tz=None):
            return IST.localize(DAY.replace(hour=9, minute=25, second=40))

    monkeypatch.setattr(payloads, "datetime", _Now)
    t = SpTracker()
    t.on_quote("INFY", IST.localize(DAY.replace(hour=9, minute=19, second=59)), 101, 100, 102, 99)
    t.on_quote("INFY", IST.localize(DAY.replace(hour=9, minute=22)), 101, 100, 102, 99)
    orch = _orch({"INFY": True}, tracker=t)
    orch.books.clear()
    body = build_sp_structure_payload(orch)
    assert body["stocks"][0]["stale"] == [1] and body["covered"] == 0
    assert body["feed_delay_s"] == 220


def test_route_body_is_the_payload(monkeypatch):
    import asyncio
    import json

    from app.api.routes.dashboard import sp_structure
    from app.core.jsonresponse import ISTJSONResponse

    orch = _orch({"INFY": True})
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(orchestrator=orch)))
    res = asyncio.run(sp_structure(req))
    assert json.loads(res.body) == json.loads(ISTJSONResponse(build_sp_structure_payload(orch)).body)
