"""Parsing tests for the News-page calendars.

These exercise the pure transform layer with payloads shaped like the ones
NSE / BLS / the Fed actually return, so a field rename upstream shows up
here rather than as an empty table in production.
"""
from __future__ import annotations

import asyncio
from datetime import date

import pytest

from app.services import market_calendar as mc


# ── date + label helpers ───────────────────────────────────────────────────

def test_pretty_matches_ui_format():
    assert mc._pretty(date(2026, 12, 22)) == "22nd Dec, Tuesday"
    assert mc._pretty(date(2027, 1, 13)) == "13th Jan, Wednesday"
    assert mc._pretty(date(2027, 2, 3)) == "3rd Feb, Wednesday"
    assert mc._pretty(date(2027, 1, 1)) == "1st Jan, Friday"


def test_parse_any_handles_every_nse_date_shape():
    assert mc._parse_any("13-Jan-2027") == date(2027, 1, 13)
    assert mc._parse_any("13-01-2027") == date(2027, 1, 13)
    assert mc._parse_any("2027-01-13") == date(2027, 1, 13)
    assert mc._parse_any("-") is None
    assert mc._parse_any("") is None
    assert mc._parse_any(None) is None


def test_fy_quarter_uses_indian_financial_year():
    # Jan-Feb meetings report Q3 of the FY that began the previous April.
    assert mc._fy_quarter(date(2027, 1, 13)) == "Q3 FY 26-27"
    assert mc._fy_quarter(date(2027, 2, 3)) == "Q3 FY 26-27"
    # Apr-May meetings report Q4 of the FY that just ended.
    assert mc._fy_quarter(date(2027, 5, 2)) == "Q4 FY 26-27"
    # Jul-Sep meetings report Q1 of the FY that began that April.
    assert mc._fy_quarter(date(2027, 7, 20)) == "Q1 FY 27-28"
    assert mc._fy_quarter(date(2026, 10, 15)) == "Q2 FY 26-27"


@pytest.mark.parametrize("purpose,expected", [
    ("Financial Results", "Stock Results"),
    ("Quarterly Results & Dividend", "Stock Results"),
    ("Dividend", "Dividend"),
    ("Buyback", "Buyback"),
    ("Fund Raising", "Board Meeting"),
])
def test_classify_purpose(purpose, expected):
    assert mc._classify_purpose(purpose) == expected


@pytest.mark.parametrize("subject,expected", [
    ("Interim Dividend - Rs 5 Per Share", "Dividend"),
    ("Bonus 1:3", "Bonus"),
    ("Face Value Split From Rs 10 To Rs 2", "Split"),
    ("Rights 1:5", "Rights"),
    ("Scheme Of Arrangement", "Merger"),
])
def test_classify_subject(subject, expected):
    assert mc._classify_subject(subject) == expected


# ── stock calendar rows ────────────────────────────────────────────────────

EVENTS = [
    {"symbol": "INFY", "company": "Infosys Limited",
     "purpose": "Financial Results", "bm_desc": "Quarterly Results", "date": "13-Jan-2027"},
    {"symbol": "BOSCHLTD", "company": "Bosch Limited",
     "purpose": "Financial Results", "bm_desc": "", "date": "03-Feb-2027"},
    {"symbol": "RELIANCE", "company": "Reliance Industries Limited",
     "purpose": "Fund Raising", "bm_desc": "Consider fund raising", "date": "20-Jan-2027"},
    # out of window — must be dropped
    {"symbol": "TCS", "company": "TCS Limited",
     "purpose": "Financial Results", "bm_desc": "", "date": "15-Jun-2027"},
]

ACTIONS = [
    {"symbol": "GAIL", "comp": "GAIL (India) Limited", "series": "EQ",
     "subject": "Interim Dividend - Rs 5 Per Share",
     "exDate": "22-Dec-2026", "recDate": "22-Dec-2026"},
    {"symbol": "BOSCHLTD", "comp": "Bosch Limited", "series": "EQ",
     "subject": "Face Value Split From Rs 10 To Rs 2",
     "exDate": "23-Dec-2026", "recDate": "23-Dec-2026"},
    {"symbol": "BOSCHLTD", "comp": "Bosch Limited", "series": "EQ",
     "subject": "Bonus 1:3", "exDate": "23-Dec-2026", "recDate": "23-Dec-2026"},
]

FRM, TO = date(2026, 12, 18), date(2027, 2, 3)


def test_build_stock_rows_covers_results_actions_and_board_meetings():
    rows = mc._build_stock_rows(EVENTS, ACTIONS, FRM, TO)
    by_event = {}
    for row in rows:
        by_event.setdefault(row["event"], []).append(row)

    assert set(by_event) == {"Stock Results", "Board Meeting", "Dividend", "Split", "Bonus"}
    # The out-of-window TCS row is gone.
    assert not any(r["symbol"] == "TCS" for r in rows)
    # Results rows are labelled with the reported quarter, like Sensibull.
    infy = next(r for r in rows if r["symbol"] == "INFY")
    assert infy["details"] == "Q3 FY 26-27"
    assert infy["stock_name"] == "Infosys Limited (INFY)"
    assert infy["date"] == "13th Jan, Wednesday"
    # Bosch has three separate rows (split, bonus, results) on their own dates.
    bosch = sorted(r["event"] for r in rows if r["symbol"] == "BOSCHLTD")
    assert bosch == ["Bonus", "Split", "Stock Results"]


def test_build_stock_rows_sorted_and_deduped():
    rows = mc._build_stock_rows(EVENTS + EVENTS, ACTIONS + ACTIONS, FRM, TO)
    assert [r["date_iso"] for r in rows] == sorted(r["date_iso"] for r in rows)
    assert len({r["id"] for r in rows}) == len(rows)


def test_rows_are_enriched_from_the_sector_map():
    rows = mc._build_stock_rows(EVENTS, ACTIONS, FRM, TO)
    infy = next(r for r in rows if r["symbol"] == "INFY")
    # INFY is an F&O name, so it must resolve to a sector and be liquid.
    assert infy["sector"] == "Tech"
    assert infy["liquid"] is True


def test_prices_come_only_from_the_live_tick_map():
    rows = asyncio.run(mc.get_stock_calendar(
        "2026-12-18", "2027-02-03",
        last_prices={"INFY": 1098.9}, pct_changes={"INFY": 0.31},
    )) if False else None  # network call — covered by the unit below instead

    enriched = mc._price_fields("INFY", {"INFY": 1098.9}, {"INFY": 0.31})
    assert enriched == {"price": 1098.9, "change_pct": 0.31}
    # No tick -> nulls, never a made-up number.
    assert mc._price_fields("ZZZZ", {}, {}) == {"price": None, "change_pct": None}


# ── economic calendar parsing ──────────────────────────────────────────────

def test_econ_impact_ranking():
    assert mc._econ_impact("Consumer Price Index") == "High"
    assert mc._econ_impact("FOMC Interest Rate Decision") == "High"
    assert mc._econ_impact("Retail Sales") == "Medium"
    assert mc._econ_impact("County Employment and Wages") == "Low"


def test_bls_ics_block_is_parsed(monkeypatch):
    ics = (
        "BEGIN:VCALENDAR\r\n"
        "BEGIN:VEVENT\r\nDTSTART:20270113T133000Z\r\n"
        "SUMMARY:Consumer Price Index for December 2026\r\nEND:VEVENT\r\n"
        "BEGIN:VEVENT\r\nDTSTART:20270605T133000Z\r\n"
        "SUMMARY:Employment Situation for May 2027\r\nEND:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )

    class _Resp:
        status_code = 200
        text = ics

    class _Client:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, *a, **k): return _Resp()

    import httpx
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: _Client())

    rows = asyncio.run(mc._fetch_bls_calendar(date(2027, 1, 1), date(2027, 2, 28)))
    assert len(rows) == 1          # the June event is outside the window
    assert rows[0]["event"].startswith("Consumer Price Index")
    assert rows[0]["impact"] == "High"
    assert rows[0]["country"] == "US"
    assert rows[0]["date_iso"] == "2027-01-13"
    assert rows[0]["time"] == "13:30"


# ── holiday grouping ───────────────────────────────────────────────────────

def test_holidays_merge_cm_and_fo_into_one_row(monkeypatch):
    payload = {
        "CM": [{"tradingDate": "26-Jan-2027", "description": "Republic Day"}],
        "FO": [{"tradingDate": "26-Jan-2027", "description": "Republic Day"},
               {"tradingDate": "14-Mar-2027", "description": "Holi"}],
    }

    async def _fake(*a, **k):
        return payload

    monkeypatch.setattr(mc.nse_client, "fetch_json", _fake)
    mc.invalidate()

    rows = asyncio.run(mc.get_holidays(2027))
    assert [r["date_iso"] for r in rows] == ["2027-01-26", "2027-03-14"]
    assert rows[0]["exchange"] == "BOTH"
    assert rows[0]["name"] == "Republic Day"
    assert rows[0]["date"] == "26th Jan, Tuesday"
    assert rows[1]["exchange"] == "FO"

    # A year filter keeps other years out.
    mc.invalidate()
    assert asyncio.run(mc.get_holidays(2028)) == []


def test_holidays_return_empty_when_nse_is_down(monkeypatch):
    async def _fake(*a, **k):
        return None

    monkeypatch.setattr(mc.nse_client, "fetch_json", _fake)
    mc.invalidate()
    assert asyncio.run(mc.get_holidays(2027)) == []
