"""The News page around the calendars: NSE's refusals, kept copies, live prices, news, routes."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.core.timeframes import IST
from app.services import calendar_prices as cp
from app.services import gemini as news
from app.services import market_calendar as mc
from app.services import nse_client
from app.services.saved_feed import SavedFeed, SourceDown


@pytest.fixture(autouse=True)
def _nothing_kept(monkeypatch):
    monkeypatch.setattr(SavedFeed, "_stored", staticmethod(lambda: False))
    for part in (mc, cp, news):
        part.forget()
    yield
    for part in (mc, cp, news):
        part.forget()


def at(h, m, day=24):
    return IST.localize(datetime(2026, 12, day, h, m))


# ── NSE client: a refusal is not answered with more calls ──────────────────

class _Web:
    """httpx.AsyncClient that plays back answers and counts the calls."""

    def __init__(self, answers):
        self.answers, self.calls, self.headers = answers, [], []

    def __call__(self, *_, **__):
        self.cookies = nse_client.httpx.Cookies()
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def get(self, url, headers=None):
        self.calls.append(url)
        self.headers.append(headers or {})
        status, body, *more = next(a for part, a in self.answers.items() if part in url)
        return nse_client.httpx.Response(status, content=body, headers=more[0] if more else {},
                                         request=nse_client.httpx.Request("GET", url))


@pytest.fixture
def nse(monkeypatch):
    def play(answers):
        web = _Web(answers)
        monkeypatch.setattr(nse_client.httpx, "AsyncClient", web)
        return web
    for name, value in (("_refusals", 0), ("_quiet_until", 0.0), ("_cookie_jar", None), ("_cookie_expires", 0.0)):
        monkeypatch.setattr(nse_client, name, value)
    return play


def test_nse_is_left_alone_after_a_refusal(nse):
    web = nse({"/api/": (403, b"denied"), "nseindia.in": (403, b"denied")})
    assert asyncio.run(nse_client.fetch_json("/api/marketStatus")) is None
    assert len(web.calls) == 2                      # home page and the call; it was four
    assert 290 < nse_client.retry_in() <= 300
    assert asyncio.run(nse_client.fetch_json("/api/holiday-master")) is None
    assert len(web.calls) == 2                      # nobody asks during the pause
    waits = []
    for _ in range(4):
        nse_client._quiet_until = 0.0
        asyncio.run(nse_client.fetch_json("/api/marketStatus"))
        waits.append(round(nse_client.retry_in()))
    assert waits == [600, 1200, 1800, 1800]


def test_an_answer_ends_the_pause_and_uses_the_new_domain(nse, monkeypatch):
    monkeypatch.setattr(nse_client, "_refusals", 3)
    web = nse({"/api/": (200, b'{"ok": 1}'), "nseindia.in": (200, b"<html>")})
    assert asyncio.run(nse_client.fetch_json("/api/marketStatus")) == {"ok": 1}
    assert nse_client._refusals == 0
    assert all(u.startswith("https://www.nseindia.in") for u in web.calls)


def test_old_cookies_are_renewed_once_before_it_counts_as_a_refusal(nse, monkeypatch):
    monkeypatch.setattr(nse_client, "_cookie_jar", nse_client.httpx.Cookies({"a": "1"}))
    monkeypatch.setattr(nse_client, "_cookie_expires", float("inf"))
    web = nse({"/api/": (401, b""), "nseindia.in": (200, b"<html>")})
    asyncio.run(nse_client.fetch_json("/api/marketStatus"))
    assert [u.count("/api/") for u in web.calls] == [1, 0, 1]
    assert nse_client.retry_in() > 0


# ── a source's last good copy ──────────────────────────────────────────────

def test_the_copy_survives_a_restart_and_a_source_that_is_down(monkeypatch):
    db, calls = {}, []

    async def get(key, default=""):
        return db.get(key, default)

    async def put(key, value):
        db[key] = value

    monkeypatch.setattr(SavedFeed, "_stored", staticmethod(lambda: True))
    monkeypatch.setattr("app.db.repository.get_system_setting", get)
    monkeypatch.setattr("app.db.repository.set_system_setting", put)

    async def works():
        calls.append("ok")
        return [{"id": "1", "name": "Diwali – दीवाली"}]

    async def down():
        calls.append("down")
        raise SourceDown("HTTP 403", wait=900)

    async def first_server():
        feed = SavedFeed("x", "X", works, every=3600)
        await feed.ready()
        assert feed.status()["state"] == "ok"

    async def next_server():
        feed = SavedFeed("x", "X", down, every=3600)
        await feed.ready()
        assert feed.rows == [{"id": "1", "name": "Diwali – दीवाली"}] and calls == ["ok"]   # not due yet
        saved = json.loads(db["feed:x"])
        saved["as_of"] = (datetime.now(IST) - timedelta(hours=5)).isoformat()
        db["feed:x"] = json.dumps(saved)

        feed = SavedFeed("x", "X", down, every=3600)
        await feed.ready()                          # rows at once, the source in the background
        assert feed.rows and feed.running
        await feed.refresh()
        s = feed.status()
        assert (s["state"], s["reason"], s["retry_in"]) == ("saved", "HTTP 403", 900) and feed.rows
        await feed.refresh_for_reader()             # Refresh pressed right after: no second call
        assert calls == ["ok", "down"]

    asyncio.run(first_server())
    asyncio.run(next_server())

    async def damaged_copy():
        db["feed:x"] = "z:not base64"
        feed = SavedFeed("x", "X", works, every=3600)
        await feed.ready()
        assert feed.status()["state"] == "ok"       # asked the source instead

    asyncio.run(damaged_copy())


def test_a_long_list_is_stored_small():
    text = json.dumps({"as_of": "x", "rows": [{"id": str(i), "company": f"Company {i} लिमिटेड"} for i in range(3000)]})
    stored = SavedFeed._pack(text)
    assert len(stored) < len(text) / 4 and SavedFeed._unpack(stored) == text
    assert SavedFeed._unpack(SavedFeed._pack('{"rows":[]}')) == '{"rows":[]}'


def test_readers_at_the_same_moment_share_one_call():
    calls = []

    async def slow():
        calls.append(1)
        await asyncio.sleep(0.02)
        return [{"id": "1"}]

    async def run():
        feed = SavedFeed("x", "X", slow, every=60)
        await asyncio.gather(*(feed.ready() for _ in range(5)))
        return feed.rows

    assert asyncio.run(run()) == [{"id": "1"}] and calls == [1]


def test_a_slow_source_does_not_hold_the_page():
    async def slow():
        await asyncio.sleep(0.2)
        return [{"id": "1"}]

    async def run():
        feed = SavedFeed("x", "X", slow, every=60)
        await feed.ready(wait=0.01)
        first = feed.status()["state"]
        await feed.refresh()                        # the same call went on
        return first, feed.status()["state"]

    assert asyncio.run(run()) == ("loading", "ok")


# ── prices ─────────────────────────────────────────────────────────────────

class _Orch:
    """Two streamed stocks. The day % runs from the previous close, not from the open."""

    def __init__(self, day, prices):
        self.instruments = [SimpleNamespace(symbol=s) for s in prices]
        self.books = {s: SimpleNamespace(trading_date=day) for s in prices}
        self.prices = prices
        self.pct_changes = {s: 9.99 for s in prices}    # since 09:15: must not be shown
        self.prev_closes = SimpleNamespace(change_pct=lambda s, p, o, d: round((p / 100 - 1) * 100, 2))

    def newest_price(self, symbol):
        return self.prices.get(symbol), None

    def day_open(self, symbol, day):
        return None


def _broker(quotes, calls, low=False):
    async def market_data(mode, exchange_tokens):
        calls.append(exchange_tokens["NSE"])
        return {"data": {"fetched": [{"symbolToken": t, **quotes[t]} for t in exchange_tokens["NSE"] if t in quotes]}}

    async def budget_low():
        return low

    rows = [{"exch_seg": "NFO", "instrumenttype": "FUTSTK", "name": "INFY", "symbol": "INFY26DECFUT", "token": "9"},
            {"exch_seg": "NSE", "symbol": "INFY-EQ", "token": "1"},
            {"exch_seg": "NSE", "symbol": "CANFINHOME-EQ", "token": "2"},
            {"exch_seg": "NSE", "symbol": "SBCL-BE", "token": "3"},
            {"exch_seg": "NSE", "symbol": "Nifty 50", "token": "4"}]
    return SimpleNamespace(_scrip_cache=(date(2026, 12, 24), rows), _market_data=market_data, rest_budget_low=budget_low)


@pytest.fixture
def clock(monkeypatch):
    def set_to(now):
        monkeypatch.setattr(cp, "datetime", SimpleNamespace(now=lambda tz=None: now))
    return set_to


def test_day_change_is_against_the_previous_close(clock):
    clock(at(14, 30))
    orch = _Orch(date(2026, 12, 24), {"INFY": 101.5, "TCS": 98.0})
    assert asyncio.run(cp.prices_for(orch, object(), ["INFY", "TCS", "ZZZZ"])) == ({
        "INFY": {"price": 101.5, "change_pct": 1.5}, "TCS": {"price": 98.0, "change_pct": -2.0}}, False)


def test_on_a_holiday_the_last_sessions_change_is_shown_not_zero(clock, monkeypatch):
    clock(at(11, 0, day=25))

    async def bases(day):
        assert day == date(2026, 12, 24)
        return {"INFY": 100.0}

    monkeypatch.setattr(cp, "_bases_of", bases)
    orch = _Orch(date(2026, 12, 24), {"INFY": 101.5, "TCS": 98.0})
    out, _ = asyncio.run(cp.prices_for(orch, object(), ["INFY", "TCS"]))
    assert out["INFY"]["change_pct"] == 1.5 and out["TCS"]["change_pct"] is None
    assert not cp.in_session(orch, at(11, 0, day=25))
    assert cp.in_session(orch, at(11, 0)) and not cp.in_session(orch, at(15, 31))


def test_other_stocks_are_read_from_the_broker_in_one_call(clock):
    clock(at(14, 30))
    orch, calls = _Orch(date(2026, 12, 24), {"INFY": 101.5}), []
    source = _broker({"2": {"ltp": 880, "close": 860}, "3": {"ltp": 300, "close": 900}}, calls)

    async def run():
        first, waiting = await cp.prices_for(orch, source, ["INFY", "CANFINHOME", "SBCL", "UNKNOWN"])
        assert not waiting
        again, waiting = await cp.prices_for(orch, source, ["CANFINHOME", "SBCL"])
        assert not waiting
        cp._quotes.pop("SBCL")
        assert (await cp.prices_for(orch, source, ["SBCL"])) == ({}, True)      # its turn comes in seconds
        return first, again

    first, again = asyncio.run(run())
    assert calls == [["2", "3"]]            # one call for both, kept for the next reader
    assert first["CANFINHOME"] == {"price": 880.0, "change_pct": 2.33}
    assert first["SBCL"] == {"price": 300.0, "change_pct": None}     # bonus day: the close is not in today's scale
    assert "UNKNOWN" not in first and again["CANFINHOME"] == first["CANFINHOME"]


def test_after_hours_todays_close_is_never_taken_for_the_previous_one(clock):
    orch, calls = _Orch(date(2026, 12, 24), {"INFY": 101.5}), []
    source = _broker({"2": {"ltp": 880, "close": 860}}, calls)

    async def run():
        clock(at(15, 0))
        await cp.prices_for(orch, source, ["CANFINHOME"])
        clock(at(18, 0))
        cp._quotes["CANFINHOME"]["read"] = cp._next_call = float("-inf")
        source_now = _broker({"2": {"ltp": 882, "close": 881}}, calls)      # `close` is today's by now
        kept, _ = await cp.prices_for(orch, source_now, ["CANFINHOME"])
        cp._quotes.clear()
        cp._next_call = float("-inf")
        unknown, _ = await cp.prices_for(orch, source_now, ["CANFINHOME"])
        return kept, unknown

    kept, unknown = asyncio.run(run())
    assert kept["CANFINHOME"] == {"price": 882.0, "change_pct": 2.56}       # against 860
    assert unknown["CANFINHOME"] == {"price": 882.0, "change_pct": None}


def test_the_broker_is_not_asked_when_its_budget_is_low(clock):
    clock(at(14, 30))
    calls = []
    out = asyncio.run(cp.prices_for(_Orch(date(2026, 12, 24), {"INFY": 101.5}),
                                    _broker({"2": {"ltp": 1, "close": 1}}, calls, low=True), ["CANFINHOME"]))
    assert out == ({}, False) and calls == []


def test_fno_list_comes_from_the_brokers_contracts():
    assert asyncio.run(cp.fno_symbols(_broker({}, []))) == {"INFY"}
    cp.forget()
    assert asyncio.run(cp.fno_symbols(SimpleNamespace(_scrip_cache=None))) == frozenset()


# ── news ───────────────────────────────────────────────────────────────────

NOW = at(14, 30)


def _rss(*items):
    return ("<?xml version='1.0' encoding='UTF-8'?><rss><channel>" + "".join(
        f"<item><title>{t}</title><description>{d}</description><link>{u}</link><pubDate>{p}</pubDate></item>"
        for t, d, u, p in items) + "</channel></rss>").encode()


def test_story_times_are_never_made_up():
    read = lambda text: news._published(text, NOW)
    assert read("Thu, 24 Dec 2026 14:05:00 +0530") == at(14, 5)
    assert read("Thu, 24 Dec 2026 08:35:00 GMT") == at(14, 5)
    assert read("Thu, 24 Dec 2026 14:05:00 GMT") == at(14, 5)       # Indian time labelled GMT
    assert read("Thu, 24 Dec 2026 14:05:00") == at(14, 5)
    assert read("2026-12-24T14:05:00+05:30") == at(14, 5)
    assert read("") is None and read("yesterday") is None and read(None) is None


def test_stories_are_plain_text_with_an_id_that_stays():
    xml = _rss(("India&amp;#39;s Nifty &amp;amp; Sensex slip", "&lt;p&gt;Down  1%&lt;/p&gt;", "https://x.in/a", "Thu, 24 Dec 2026 14:05:00 +0530"),
               ("Undated story", "Undated story", "javascript:alert(1)", ""),
               ("Old story", "", "https://x.in/old", "Thu, 10 Dec 2026 14:05:00 +0530"))
    first, undated = news._stories("Mint", "market", xml, NOW)
    assert first["headline"] == "India's Nifty & Sensex slip" and first["summary"] == "Down 1%"
    assert first["id"] == news._stories("Mint", "market", xml, NOW)[0]["id"]
    assert first["sentiment"] == "negative"
    assert undated["published_at"] is None and undated["url"] is None and undated["summary"] == ""


@pytest.mark.parametrize("title,sentiment,sector,symbols", [
    ("Sensex tumbles 800 points as IT stocks drag", "negative", "Tech", []),
    ("Sensex pares losses, ends 100 points higher", "positive", None, []),
    ("Nifty erases early gains, settles flat", "negative", None, []),
    ("Infosys, TCS fall up to 3% ahead of Q3 results", "negative", "Tech", ["INFY", "TCS"]),
    ("Rupee closes up 12 paise against dollar", "positive", None, []),
    # words inside other words: "it", "switch" (itc), "automatic" (auto), "Hospitality"
    ("Is it time to switch? Automatic route opens for hospitality", "neutral", None, []),
    ("Reliance Power gets notice", "neutral", None, []),
    ("ITC Hotels lists new property", "neutral", None, []),
])
def test_what_a_headline_is_about(title, sentiment, sector, symbols):
    assert news._rss_sentiment(title) == sentiment
    assert news._rss_sector(title) == sector
    assert news._symbols(title) == symbols


def _feeds(monkeypatch, answers):
    web = _Web(answers)
    monkeypatch.setattr(nse_client.httpx, "AsyncClient", web)       # the same httpx module
    monkeypatch.setattr(news, "datetime", SimpleNamespace(now=lambda tz=None: NOW, fromisoformat=datetime.fromisoformat))
    return web


def test_a_feed_that_fails_keeps_its_stories(monkeypatch):
    mint = _rss(("Nifty gains", "", "https://m.in/1", "Thu, 24 Dec 2026 14:05:00 +0530"))
    bs = _rss(("Bank stocks rally", "", "https://b.in/1", "Thu, 24 Dec 2026 14:10:00 +0530"),
              ("Nifty gains!", "", "https://b.in/2", "Thu, 24 Dec 2026 13:00:00 +0530"))

    async def run():
        _feeds(monkeypatch, {"livemint": (200, mint, {"etag": "v1"}), "markets-106": (200, bs), "": (500, b"")})
        first = await news.get_news()
        web = _feeds(monkeypatch, {"livemint": (304, b""), "": (503, b"")})
        news._asked_at = float("-inf")
        again = await news.get_news(refresh=True)
        return first, again, web

    first, again, web = asyncio.run(run())
    # newest first, the story two feeds carry once
    assert [s["headline"] for s in first["items"]] == ["Bank stocks rally", "Nifty gains"]
    assert again["items"] == first["items"] and again["warning"] is None
    assert {s["name"]: s["ok"] for s in again["sources"]}["Business Standard"] is False
    assert any(h.get("If-None-Match") == "v1" for h in web.headers)


def test_an_outage_is_not_kept_for_half_an_hour(monkeypatch):
    async def run():
        _feeds(monkeypatch, {"": (503, b"")})
        down = await news.get_news()
        web = _feeds(monkeypatch, {"": (200, _rss(("Nifty gains", "", "https://m.in/1", "Thu, 24 Dec 2026 14:05:00 +0530")))})
        soon = await news.get_news()            # not asked again within the minute
        asked = len(web.calls)
        news._asked_at -= news.ASK_AGAIN_SECONDS
        return down, soon, asked, await news.get_news()

    down, soon, asked, up = asyncio.run(run())
    assert down["items"] == [] and down["warning"] and down["updated_at"] is None
    assert soon["items"] == [] and asked == 0
    assert up["count"] == 1 and up["warning"] is None


def test_readers_get_the_kept_news_at_once_and_it_is_renewed_behind_them(monkeypatch):
    async def run():
        _feeds(monkeypatch, {"": (200, _rss(("One", "", "https://m.in/1", "Thu, 24 Dec 2026 14:05:00 +0530")))})
        await news.get_news()
        _feeds(monkeypatch, {"": (200, _rss(("Two", "", "https://m.in/2", "Thu, 24 Dec 2026 14:25:00 +0530")))})
        fresh = await news.get_news()
        news._asked_at -= news.FRESH_SECONDS
        stale = await news.get_news()
        await news._task
        return fresh, stale, await news.get_news()

    fresh, stale, new = asyncio.run(run())
    assert not fresh["refreshing"]
    assert stale["refreshing"] and stale["items"][0]["headline"] == "One"
    assert new["items"][0]["headline"] == "Two" and not new["refreshing"]


# ── routes ─────────────────────────────────────────────────────────────────

@pytest.fixture
def client(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.routes.auth import get_current_user
    from app.api.routes.news import router

    monkeypatch.setattr(mc, "_today", lambda: date(2026, 12, 24))
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1)
    app.state.orchestrator = _Orch(date(2026, 12, 24), {"INFY": 101.5})
    app.state.data_source = SimpleNamespace()
    return TestClient(app)


def test_calendar_routes(client, clock, monkeypatch):
    clock(at(14, 30))

    async def fetch_json(path, **_):
        return [{"symbol": "INFY", "company": "Infosys Limited", "purpose": "Financial Results", "date": "13-Jan-2027"},
                {"symbol": "XYZ", "company": "XYZ Limited", "purpose": "Dividend", "date": "14-Jan-2027"}] \
            if "event-calendar" in path else None

    monkeypatch.setattr(mc.nse_client, "fetch_json", fetch_json)
    url = "/api/calendar/stocks?from=2026-12-24&to=2027-01-31"
    rows = client.get(url).json()
    assert isinstance(rows, list)               # pages loaded before this change read a list
    assert [(r["symbol"], r["price"], r["change_pct"]) for r in rows] == [("INFY", 101.5, 1.5), ("XYZ", None, None)]
    full = client.get(f"{url}&meta=1").json()
    assert full["count"] == 2 and full["items"][0] == {
        "id": rows[0]["id"], "date_iso": "2027-01-13", "date": "13th Jan, Wednesday", "symbol": "INFY",
        "stock_name": "Infosys Limited (INFY)", "event": "Stock Results", "details": "Q3 FY 26-27",
        "sector": "Tech", "liquid": True, "price": 101.5, "change_pct": 1.5}
    assert "price" not in full["items"][1] and "liquid" not in full["items"][1]
    assert [s["state"] for s in full["sources"]] == ["ok", "down"]
    assert client.get("/api/calendar/stocks").status_code == 400

    prices = client.get("/api/calendar/prices", params={"symbols": "infy,XYZ,<script>,INFY"}).json()
    assert prices == {"market_open": True, "pending": False,
                      "prices": {"INFY": {"price": 101.5, "change_pct": 1.5}}}

    done = client.post("/api/calendar/refresh?calendar=stocks").json()
    assert done["ok"] and [s["name"] for s in done["sources"]] == ["NSE board meetings", "NSE corporate actions"]
