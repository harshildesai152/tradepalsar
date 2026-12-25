"""The News page's calendars: what the sources send -> the rows a trader reads.

Payloads are shaped like the ones NSE, Upstox, BLS, BEA, the Fed and RBI really return
(read on 24 Dec 2026), so a change upstream shows up here and not as an empty table.
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime

import pytest

from app.services import market_calendar as mc
from app.services.saved_feed import SavedFeed, SourceDown


@pytest.fixture(autouse=True)
def _nothing_kept(monkeypatch):
    monkeypatch.setattr(SavedFeed, "_stored", staticmethod(lambda: False))
    monkeypatch.setattr(mc, "_today", lambda: date(2026, 12, 24))
    mc.forget()
    yield
    mc.forget()


class _Page:
    """What ``mc._get`` returns."""

    def __init__(self, text="", data=None):
        self.text, self._data = text, data

    def json(self):
        return self._data


def _pages(monkeypatch, pages: dict):
    asked = []

    async def _get(url, agent=mc.BROWSER_UA):
        asked.append((url, agent))
        for part, page in pages.items():
            if part in url:
                if isinstance(page, Exception):
                    raise page
                return page
        raise SourceDown("HTTP 404")

    monkeypatch.setattr(mc, "_get", _get)
    return asked


def _nse(monkeypatch, answers: dict):
    """NSE's JSON by path; None = NSE refuses us."""
    asked = []

    async def fetch_json(path, **_):
        asked.append(path)
        return next((a for part, a in answers.items() if part in path), None)

    monkeypatch.setattr(mc.nse_client, "fetch_json", fetch_json)
    return asked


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
    assert mc._fy_quarter(date(2026, 12, 24)) == "Q2 FY 26-27"


@pytest.mark.parametrize("text,quarter", [
    ("To consider and approve the financial results for the period ended December 31, 2026", "Q3 FY 26-27"),
    ("Unaudited results for the quarter and nine months ended 31st December, 2026", "Q3 FY 26-27"),
    # a late filer: in January it still reports the September quarter
    ("Results for the quarter and half year ended 30.09.2026", "Q2 FY 26-27"),
    ("Audited financial results for the year ended March 31, 2026", "Q4 FY 25-26"),
    ("Quarterly Results", "Q3 FY 26-27"),                       # nothing said: the usual one
    ("Results for the quarter ending March 31, 2027", "Q3 FY 26-27"),   # not over yet: a typo
])
def test_the_quarter_comes_from_the_companys_own_words(text, quarter):
    assert mc._reported_quarter(text, date(2027, 1, 13)) == quarter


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
    ("Demerger", "Demerger"),
])
def test_classify_subject(subject, expected):
    assert mc._classify_subject(subject) == expected


# ── stock calendar rows ────────────────────────────────────────────────────

EVENTS = [
    {"symbol": "INFY", "company": "Infosys Limited",
     "purpose": "Financial Results", "bm_desc": "Quarterly Results", "date": "13-Jan-2027"},
    {"symbol": "TCS", "company": "Tata Consultancy Services Limited", "purpose": "Financial Results/Dividend",
     "bm_desc": "To consider and approve the audited financial results of the Company for the period ended "
                "December 31, 2026 and consideration of declaration of interim dividend", "date": "12-Jan-2027"},
    {"symbol": "RELIANCE", "company": "Reliance Industries Limited",
     "purpose": "Fund Raising/Other business matters", "bm_desc": "Consider fund raising", "date": "20-Jan-2027"},
    # out of window — must be dropped
    {"symbol": "WIPRO", "company": "Wipro Limited",
     "purpose": "Financial Results", "bm_desc": "", "date": "15-Jun-2027"},
]

ACTIONS = [
    {"symbol": "SBCL", "comp": "Shivalik Bimetal Controls Limited", "series": "EQ",
     "subject": "Bonus 2:1", "exDate": "24-Dec-2026", "recDate": "24-Dec-2026"},
    {"symbol": "679GS2029", "comp": "GOVERNMENT OF INDIA", "series": "GS",
     "subject": "Interest Payment", "exDate": "24-Dec-2026", "recDate": "24-Dec-2026"},
    {"symbol": "IOC", "comp": "Indian Oil Corporation Limited", "series": "EQ",
     "subject": "Interim Dividend - Rs 3 Per Share", "exDate": "30-Dec-2026", "recDate": "30-Dec-2026"},
    {"symbol": "IOC", "comp": "Indian Oil Corporation Limited", "series": "EQ",
     "subject": "Special Dividend - Rs 2 Per Share", "exDate": "30-Dec-2026", "recDate": "30-Dec-2026"},
]

FRM, TO = date(2026, 12, 18), date(2027, 2, 3)


def test_build_stock_rows_covers_results_actions_and_board_meetings():
    rows = mc._build_stock_rows(EVENTS, ACTIONS, FRM, TO)
    assert {r["event"] for r in rows} == {"Stock Results", "Board Meeting", "Dividend", "Bonus"}
    assert not any(r["symbol"] == "WIPRO" for r in rows)
    infy = next(r for r in rows if r["symbol"] == "INFY")
    assert infy["details"] == "Q3 FY 26-27"
    assert infy["stock_name"] == "Infosys Limited (INFY)"
    assert infy["date"] == "13th Jan, Wednesday"
    # what else the board decides is not lost behind "Stock Results"
    assert next(r for r in rows if r["symbol"] == "TCS")["details"] == "Q3 FY 26-27 · Dividend"
    assert next(r for r in rows if r["symbol"] == "RELIANCE")["details"] == "Consider fund raising"


def test_interest_dates_of_bonds_are_not_company_events():
    rows = mc._build_stock_rows([], ACTIONS, FRM, TO)
    assert [r["symbol"] for r in rows] == ["SBCL", "IOC", "IOC"]


def test_rows_are_sorted_and_every_id_is_its_own_and_stable():
    rows = mc._build_stock_rows(EVENTS + EVENTS, ACTIONS + ACTIONS, FRM, TO)
    assert [r["date_iso"] for r in rows] == sorted(r["date_iso"] for r in rows)
    # two dividends of one company on one day used to share an id (a duplicate React key)
    assert len(rows) == 6 and len({r["id"] for r in rows}) == 6
    assert [r["id"] for r in rows] == [r["id"] for r in mc._build_stock_rows(EVENTS, ACTIONS, FRM, TO)]


def test_a_meeting_listed_twice_is_one_row_with_the_whole_agenda():
    twice = [{**EVENTS[1], "purpose": "Financial Results", "bm_desc": "Financial Results"}, EVENTS[1]]
    rows = mc._build_stock_rows(twice, [], FRM, TO)
    assert [r["details"] for r in rows] == ["Q3 FY 26-27 · Dividend"]


def test_rows_are_enriched_from_the_sector_map_and_todays_fno_list():
    infy = next(r for r in mc._build_stock_rows(EVENTS, ACTIONS, FRM, TO) if r["symbol"] == "INFY")
    assert infy["sector"] == "Tech" and infy["liquid"] is True
    # the broker's contract list decides when we have it: new in F&O, and gone from it
    row = {"symbol": "ICICILIFE", "company": "ICICI Life", "date_iso": "2027-01-13"}
    assert mc._with_company_facts(row, frozenset({"ICICILIFE"}))["liquid"] is True
    assert mc._with_company_facts({**row, "symbol": "INFY"}, frozenset({"ICICILIFE"}))["liquid"] is False


def test_stock_calendar_reads_nse_once_for_every_range(monkeypatch):
    asked = _nse(monkeypatch, {"event-calendar": EVENTS, "corporateActions": ACTIONS})

    async def run():
        month, sources = await mc.get_stock_calendar("2026-12-24", "2027-01-23")
        week, _ = await mc.get_stock_calendar("2026-12-24", "2026-12-31")
        results, _ = await mc.get_stock_calendar("2026-12-24", "2027-01-23", "stock results")
        return month, week, results, sources

    month, week, results, sources = asyncio.run(run())
    assert [r["symbol"] for r in month] == ["SBCL", "IOC", "IOC", "TCS", "INFY", "RELIANCE"]
    assert [r["symbol"] for r in week] == ["SBCL", "IOC", "IOC"]
    assert [r["symbol"] for r in results] == ["TCS", "INFY"]
    assert [s["state"] for s in sources] == ["ok", "ok"]
    assert len(asked) == 2      # one call per list, not one per range and reader


def test_when_nse_refuses_the_page_says_so_and_keeps_the_last_rows(monkeypatch):
    _nse(monkeypatch, {})
    rows, sources = asyncio.run(mc.get_stock_calendar("2026-12-24", "2027-01-23"))
    assert rows == []
    assert [s["state"] for s in sources] == ["down", "down"]        # not "no events"
    assert "not answering" in sources[0]["reason"] and sources[0]["retry_in"] > 0

    mc.forget()

    async def refused_after_one_answer():
        _nse(monkeypatch, {"event-calendar": EVENTS, "corporateActions": ACTIONS})
        await mc.get_stock_calendar("2026-12-24", "2027-01-23")
        _nse(monkeypatch, {})
        for feed in (mc.EVENTS, mc.ACTIONS):
            await feed.refresh()
        return await mc.get_stock_calendar("2026-12-24", "2027-01-23")

    rows, sources = asyncio.run(refused_after_one_answer())
    assert len(rows) == 6 and sources[0]["as_of"]


def test_an_older_range_is_asked_for_separately(monkeypatch):
    old = [{**EVENTS[0], "date": "14-Oct-2026"}]

    async def fetch_json(path, **_):
        if "event-calendar" not in path:
            return ACTIONS if "from_date=19-11-2026" in path else []
        return EVENTS if "from_date=19-11-2026" in path else old

    monkeypatch.setattr(mc.nse_client, "fetch_json", fetch_json)
    rows, sources = asyncio.run(mc.get_stock_calendar("2026-10-01", "2026-12-24"))
    assert [(r["date_iso"], r["details"]) for r in rows] == [
        ("2026-10-14", "Q2 FY 26-27"), ("2026-12-24", "Bonus 2:1")]
    assert len(sources) == 2


# ── economic calendar ──────────────────────────────────────────────────────

@pytest.mark.parametrize("title,impact", [
    ("Consumer Price Index for December 2026", "High"),
    ("Employment Situation", "High"),
    ("FOMC Interest Rate Decision", "High"),
    ("Gross Domestic Product", "High"),
    ("Personal Income and Outlays", "High"),
    ("RBI Monetary Policy Decision", "High"),
    ("Retail Sales", "Medium"),
    ("U.S. International Trade in Goods and Services", "Medium"),
    ("Job Openings and Labor Turnover Survey", "Medium"),
    ("County Employment and Wages", "Low"),
    # the big names inside small releases
    ("Employment Situation of Veterans", "Low"),
    ("Gross Domestic Product by State and Personal Income by State", "Low"),
])
def test_econ_impact_ranking(title, impact):
    assert mc._econ_impact(title) == impact


def test_us_releases_are_shown_at_their_indian_time(monkeypatch):
    ics = (
        "BEGIN:VCALENDAR\r\n"
        "BEGIN:VEVENT\r\nDTSTART;TZID=US-Eastern:20270113T083000\r\n"
        "SUMMARY:Consumer Price Index for\r\n  December 2026\r\nEND:VEVENT\r\n"
        "BEGIN:VEVENT\r\nDTSTART:20270604T123000Z\r\n"
        "SUMMARY:Employment Situation\\, May 2027\r\nEND:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )
    asked = _pages(monkeypatch, {"bls.ics": _Page(ics)})
    cpi, jobs = asyncio.run(mc._fetch_bls())
    # 8:30 am in Washington: 19:00 IST in winter, 18:00 in summer
    assert (cpi["date_iso"], cpi["time"], cpi["event"]) == (
        "2027-01-13", "19:00", "Consumer Price Index for December 2026")
    assert (jobs["date_iso"], jobs["time"], jobs["event"]) == ("2027-06-04", "18:00", "Employment Situation, May 2027")
    assert cpi["impact"] == "High" and cpi["country"] == "US"
    assert cpi["details"] == "8:30 AM US Eastern, 13 Jan"
    assert asked[0][1] == mc.OUR_UA         # BLS refuses robots that do not say whose they are


def test_bea_dates(monkeypatch):
    _pages(monkeypatch, {"release_dates.json": _Page(data={
        "Gross Domestic Product": {"release_dates": ["2027-01-28T13:30:00+00:00"]},
        "Personal Income and Outlays": {"release_dates": ["2027-01-28T13:30:00+00:00", "2027-01-28T13:30:00+00:00"]},
        "file_last_updated": "2026-12-10T11:53:17.821027"})})
    rows = asyncio.run(mc._fetch_bea())
    assert [(r["event"], r["date_iso"], r["time"]) for r in rows] == [
        ("Gross Domestic Product", "2027-01-28", "19:00"), ("Personal Income and Outlays", "2027-01-28", "19:00")]
    assert rows[1]["details"].startswith("PCE inflation")


def _panel(year, *meetings):
    return f'<div class="panel"><h4><a id="1">{year} FOMC Meetings</a></h4>' + "".join(
        f'<div class="row fomc-meeting"><div class="fomc-meeting__month col-xs-5"><strong>{m}</strong></div>'
        f'<div class="fomc-meeting__date col-xs-4">{d}</div><div class="col-xs-12">{rest}</div></div>'
        for m, d, rest in meetings) + "</div>"


def test_fomc_decisions_fall_on_the_next_indian_day_in_winter():
    html = (_panel(2026, ("January", "27-28", "Statement"), ("December", "8-9*", "Press Conference"))
            + _panel(2025, ("January", "28-29", "Statement"), ("August", "22 (notation vote)", ""))
            + _panel(2027, ("January", "26-27", ""), ("June", "8-9*", ""),
                     ("October", "26-27", "Monetary Policy Strategy Meeting")))
    rows = {r["date_iso"]: r for r in mc._fomc_rows(html)}
    # every meeting once, in its own year: a panel used to run on into the next one
    assert sorted(rows) == ["2025-01-30", "2026-01-29", "2026-12-10", "2027-01-28", "2027-06-09", "2027-10-27"]
    assert rows["2027-01-28"]["time"] == "00:30"        # 2 pm on 27 Jan in Washington
    assert rows["2027-06-09"]["time"] == "23:30"
    assert "2:00 PM US Eastern, 27 Jan" in rows["2027-01-28"]["details"]
    assert "projections" in rows["2027-06-09"]["details"]
    assert rows["2027-10-27"]["event"] == "FOMC Strategy Meeting" and rows["2027-10-27"]["impact"] == "Medium"


@pytest.mark.parametrize("line", [
    "February 3, 4 and 5, 2027", "February 3 to 5, 2027", "February 3-5, 2027", "February 03 to 05, 2027"])
def test_rbi_policy_dates_come_from_rbis_own_schedule(line):
    html = ("<b>Minutes of the Monetary Policy Committee Meeting, October 5 to 7, 2026</b>"
            "<td>Mar 23, 2026</td><b>Meeting Schedule of the Monetary Policy Committee for 2026-2027</b><table>"
            "<tr><td>September 29, 30 and October 1, 2026</td></tr>"
            f"<tr><td>December 2, 3 and 4, 2026</td></tr><tr><td>{line}</td></tr></table>")
    rows = mc._mpc_rows(html)
    assert [r["date_iso"] for r in rows] == ["2026-10-01", "2026-12-04", "2027-02-05"]
    assert all(r["impact"] == "High" and r["country"] == "IN" for r in rows)
    assert mc._mpc_rows("<p>Press releases of March 23, 2026</p>") == []


def test_rbi_releases_keep_policy_only(monkeypatch):
    item = "<item><title>{}</title><pubDate>Fri, 18 Dec 2026 17:00:00 +0530</pubDate></item>"
    _pages(monkeypatch, {"pressreleases_rss": _Page("<rss><channel>" + "".join(item.format(t) for t in (
        "Money Market Operations as on December 17, 2026", "RBI imposes monetary penalty on a bank",
        "Minutes of the Monetary Policy Committee Meeting, December 2 to 4, 2026")) + "</channel></rss>")})
    rows = asyncio.run(mc._fetch_rbi_releases())
    assert [(r["event"][:7], r["date_iso"]) for r in rows] == [("Minutes", "2026-12-18")]


def test_one_dead_source_does_not_empty_the_economic_tab(monkeypatch):
    _pages(monkeypatch, {
        "bls.ics": SourceDown("HTTP 403"),
        "release_dates.json": _Page(data={"Gross Domestic Product": {"release_dates": ["2027-01-28T13:30:00+00:00"]}}),
        "fomccalendars": _Page(_panel(2027, ("January", "26-27", ""))),
        "Annualpolicy": _Page("Meeting Schedule of the Monetary Policy Committee: February 3, 4 and 5, 2027"),
        "pressreleases_rss": _Page("<rss><channel></channel></rss>"),
    })
    rows, sources = asyncio.run(mc.get_economic_calendar("2026-12-24", "2027-02-07"))
    assert [(r["date_iso"], r["event"]) for r in rows] == [
        ("2027-01-28", "FOMC Interest Rate Decision"), ("2027-01-28", "Gross Domestic Product"),
        ("2027-02-05", "RBI Monetary Policy Decision")]
    assert {s["name"]: s["state"] for s in sources}["US BLS (CPI, jobs)"] == "down"


# ── holidays ───────────────────────────────────────────────────────────────

NSE_HOLIDAYS = {
    "CD": [{"tradingDate": "19-Feb-2026", "description": "Chatrapati Shivaji Maharaj Jayanti"},
           {"tradingDate": "25-Dec-2026", "description": "Christmas"}],
    "CM": [{"tradingDate": "14-Sep-2026", "description": "Ganesh Chaturthi"},
           {"tradingDate": "08-Nov-2026", "description": "Diwali Laxmi Pujan*"},
           {"tradingDate": "25-Dec-2026", "description": "Christmas"}],
    "FO": [{"tradingDate": "14-Sep-2026", "description": "Ganesh Chaturthi"},
           {"tradingDate": "08-Nov-2026", "description": "Diwali Laxmi Pujan*"},
           {"tradingDate": "25-Dec-2026", "description": "Christmas"}],
    "COM": [{"tradingDate": "01-Jan-2026", "description": "New year", "morning_session": "Open", "evening_session": "Closed"},
            {"tradingDate": "14-Sep-2026", "description": "Ganesh Chaturthi", "morning_session": "Closed", "evening_session": "Open"},
            {"tradingDate": "25-Dec-2026", "description": "Christmas", "morning_session": "Closed", "evening_session": "Closed"}],
    "SLBS": [{"tradingDate": "25-Dec-2026", "description": "Christmas"}],
}
UPSTOX = {"status": "success", "data": [
    {"date": "2026-02-19", "description": "Chhatrapati Shivaji Maharaj Jayanti", "holiday_type": "SETTLEMENT_HOLIDAY",
     "closed_exchanges": ["CDS", "BCD"], "open_exchanges": [{"exchange": "NSE", "start_time": 1, "end_time": 2}]},
    {"date": "2026-11-08", "description": "Diwali Laxmi Pujan", "holiday_type": "SPECIAL_TIMING", "closed_exchanges": [],
     "open_exchanges": [{"exchange": "NSE", "start_time": 1794127800000, "end_time": 1794132000000}]},
    {"date": "2026-12-25", "description": "Christmas", "holiday_type": "TRADING_HOLIDAY",
     "closed_exchanges": ["NSE", "NFO", "CDS", "BSE", "MCX", "NSCOM"], "open_exchanges": []}]}


def test_holidays_say_which_markets_are_shut(monkeypatch):
    _nse(monkeypatch, {"holiday-master": NSE_HOLIDAYS})
    rows, sources = asyncio.run(mc.get_holidays(2026))
    by_day = {r["date_iso"]: r for r in rows}
    assert sorted(by_day) == ["2026-02-19", "2026-09-14", "2026-11-08", "2026-12-25"]   # 1 Jan: only an evening
    assert by_day["2026-02-19"]["segments"] == ["Currency"] and not by_day["2026-02-19"]["equity_closed"]
    christmas = by_day["2026-12-25"]
    assert christmas["exchange"] == "BOTH" and christmas["date"] == "25th Dec, Friday"
    assert christmas["segments"] == ["Equity", "F&O", "Currency", "Commodity"]
    assert "evening session" in by_day["2026-09-14"]["note"]
    diwali = by_day["2026-11-08"]
    assert diwali["name"] == "Diwali Laxmi Pujan" and "Muhurat" in diwali["note"] and diwali["weekend"]
    assert sources[0]["state"] == "ok"
    assert asyncio.run(mc.get_holidays(2028))[0] == []


def test_the_brokers_list_fills_in_only_when_there_is_none(monkeypatch):
    _nse(monkeypatch, {})
    asked = _pages(monkeypatch, {"upstox": _Page(data=UPSTOX)})
    rows, _ = asyncio.run(mc.get_holidays())
    assert [(r["date_iso"], r["exchange"], r["source"]) for r in rows] == [
        ("2026-02-19", "Currency", "Upstox"), ("2026-11-08", "", "Upstox"), ("2026-12-25", "BOTH", "Upstox")]
    assert rows[1]["note"] == "Special session 14:20 – 15:30"

    async def nse_first_then_refused():
        mc.forget()
        _nse(monkeypatch, {"holiday-master": NSE_HOLIDAYS})
        await mc.get_holidays()
        _nse(monkeypatch, {})
        await mc.HOLIDAYS.refresh()
        return (await mc.get_holidays())[0]

    asked.clear()
    assert {r["source"] for r in asyncio.run(nse_first_then_refused())} == {"NSE Holiday Master"}
    assert asked == []


def test_the_brokers_list_is_asked_again_when_ours_came_from_it(monkeypatch):
    _nse(monkeypatch, {})
    _pages(monkeypatch, {"upstox": _Page(data=UPSTOX)})
    moved = {"data": [{**UPSTOX["data"][2], "date": "2026-12-28"}]}

    async def the_next_day():
        await mc.get_holidays()
        _pages(monkeypatch, {"upstox": _Page(data=moved)})
        await mc.HOLIDAYS.refresh()
        return list(mc.closed_days())

    assert asyncio.run(the_next_day()) == ["2026-12-28"]


def test_holidays_say_down_when_nobody_answers(monkeypatch):
    _nse(monkeypatch, {})
    _pages(monkeypatch, {})
    rows, sources = asyncio.run(mc.get_holidays(2027))
    assert rows == [] and sources[0]["state"] == "down"


# ── market status: a listed holiday is never "open" ────────────────────────

def _status(monkeypatch, *now):
    """GET /api/market-status at this IST time."""
    import app.main as main

    class Now(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(*now, tzinfo=tz)

    with monkeypatch.context() as m:
        m.setattr("datetime.datetime", Now)
        m.setattr(main, "_market_status_cache", {"data": None, "expires_at": 0.0})
        return asyncio.run(main.market_status())


def test_a_holiday_is_not_open_while_nse_refuses_us(monkeypatch):
    _nse(monkeypatch, {})
    _pages(monkeypatch, {"upstox": _Page(data=UPSTOX)})
    christmas = _status(monkeypatch, 2026, 12, 25, 11, 11)
    assert (christmas["status"], christmas["is_trading_day"]) == ("closed", False)
    assert christmas["holiday_name"] == "Christmas"
    assert christmas["next_change"].startswith("2026-12-28T09:15")          # Monday
    assert christmas["holidays"] == ["2026-11-08", "2026-12-25"]            # 19 Feb: only currency is shut
    assert _status(monkeypatch, 2026, 12, 25, 9, 0)["status"] == "closed"   # not "pre-open"

    assert _status(monkeypatch, 2026, 12, 24, 11, 0)["status"] == "open"
    eve = _status(monkeypatch, 2026, 12, 24, 16, 0)
    assert eve["status"] == "post-close" and eve["next_change"].startswith("2026-12-28T09:15")


def test_a_muhurat_day_on_a_weekday_is_a_holiday(monkeypatch):
    _nse(monkeypatch, {})
    _pages(monkeypatch, {"upstox": _Page(data={"data": [{**UPSTOX["data"][1], "date": "2027-10-29"}]})})
    assert _status(monkeypatch, 2027, 10, 29, 11, 0)["holiday_name"] == "Diwali Laxmi Pujan"


def test_nse_saying_closed_is_believed_without_a_list(monkeypatch):
    _nse(monkeypatch, {"marketStatus": {"marketState": [{"market": "Capital Market", "marketStatus": "Closed"}]}})
    _pages(monkeypatch, {})
    assert _status(monkeypatch, 2026, 12, 28, 11, 0)["status"] == "post-close"
