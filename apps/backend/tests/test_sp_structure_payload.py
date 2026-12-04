"""GET /api/sp/structure body: per-stock SP per timeframe + the first hour's
twelve 5M candles with the SP of each, using the engine's own bias."""

from datetime import datetime
from types import SimpleNamespace

from app.api import payloads
from app.api.payloads import SP_STRUCTURE_SLOTS, build_sp_structure_payload
from app.core.timeframes import IST
from app.engine.sp_math import directional_sp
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


def _orch(stocks: dict[str, bool], sp_bias: dict[str, str] | None = None):
    instruments = [Instrument(symbol=s, token=str(i), sector="IT", is_nifty=(i == 0)) for i, s in enumerate(stocks)]
    books = {s: book_from_minutes(s, _first_hour(s, up)) for s, up in stocks.items()}
    ranked = [
        StockSP(symbol=s, sector="IT", sp={"5M": 90.0, "1H": 80.0}, bias=b, rank=k + 1)
        for k, (s, b) in enumerate((sp_bias or {}).items())
    ]
    state = SimpleNamespace(sp_view={"sectors": {"IT": ranked}, "active_timeframe": "1H"}, sp_finalized=True, updated_at=None)
    return SimpleNamespace(instruments=instruments, books=books, state=state, pct_changes={}, last_prices={})


def test_slots_are_the_twelve_5m_closes_of_the_first_hour():
    assert SP_STRUCTURE_SLOTS[0] == "09:20" and SP_STRUCTURE_SLOTS[-1] == "10:15" and len(SP_STRUCTURE_SLOTS) == 12


def test_previous_session_returns_all_twelve_candles_with_engine_bias():
    body = build_sp_structure_payload(_orch({"INFY": True}, {"INFY": "bullish"}))
    assert body["trade_date"] == DAY.date().isoformat() and body["is_today"] is False
    row = body["stocks"][0]
    assert row["category"] == "NIFTY" and row["rank"] == 1 and row["sp"]["1H"] == 80.0
    assert len(row["candles"]) == 12 and len(row["slot_sp"]) == 12
    c = row["candles"][0]
    assert row["slot_sp"][0] == directional_sp(c["h"], c["l"], c["c"], "bullish")


def test_bearish_bias_uses_inverted_sp_and_falls_back_to_first_candle():
    body = build_sp_structure_payload(_orch({"TCS": False, "WIPRO": False}, {"TCS": "bearish"}))
    tcs, wipro = body["stocks"]
    c = tcs["candles"][3]
    assert tcs["bias"] == "bearish" and tcs["slot_sp"][3] == directional_sp(c["h"], c["l"], c["c"], "bearish")
    # WIPRO has no SP snapshot yet -> bias comes from its own first 5M candle (red)
    assert wipro["bias"] == "bearish" and wipro["sp"] == {} and wipro["rank"] is None


def test_today_drops_the_5m_candle_that_is_still_forming(monkeypatch):
    class _Now(datetime):
        @classmethod
        def now(cls, tz=None):
            return IST.localize(DAY.replace(hour=9, minute=42))

    monkeypatch.setattr(payloads, "datetime", _Now)
    row = build_sp_structure_payload(_orch({"INFY": True}))["stocks"][0]
    # 09:15-09:40 finished (5 candles); 09:40-09:45 is still forming at 09:42
    assert len(row["candles"]) == 5 and len(row["slot_sp"]) == 5


def test_stock_without_candles_is_listed_empty():
    orch = _orch({"INFY": True})
    orch.instruments.append(Instrument(symbol="NEWCO", token="9", sector="AUTO", is_liquid=True))
    row = build_sp_structure_payload(orch)["stocks"][-1]
    assert row["symbol"] == "NEWCO" and row["candles"] == [] and row["slot_sp"] == [] and row["category"] == "NON_NIFTY_LIQUID"
