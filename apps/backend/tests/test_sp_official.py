"""SP Structure: official first-hour candles, locked once for the day.

The numbers are those of 29 Dec 2026: GLENMARK's official 5-minute candles, and what the
live feed had at the same closes (its last price before 09:25, 09:30 and 10:15 was not the
last trade, so SP read 67 / 67 / 91 instead of 63 / 62 / 90).
"""
import asyncio
import gzip
import json
from datetime import timedelta
from types import SimpleNamespace

import httpx
import pytest

from app.api.payloads import build_sp_structure_payload
from app.core.timeframes import IST
from app.engine.orchestrator import Orchestrator
from app.engine.sp_live import SLOT_COUNT, SRC_BROKER
from app.engine.sp_official import AnotherShare, OfficialSlots, exact_rows, fold_rows, late_slots, with_opening_price
from app.models.domain import Candle, Instrument
from app.services import sp_official as service
from app.services.sp_official import OfficialCandles, read_candles, read_keys
from tests.conftest import DAY

TODAY = DAY.date()
FIVE = [
    (3271.9, 3292.7, 3260.0, 3278.0), (3279.9, 3285.3, 3276.8, 3280.5), (3281.1, 3283.0, 3274.4, 3280.3),
    (3281.4, 3301.3, 3280.8, 3296.9), (3296.1, 3297.9, 3292.6, 3296.9), (3297.4, 3300.6, 3292.9, 3296.7),
    (3296.7, 3297.9, 3290.2, 3292.3), (3291.4, 3291.8, 3284.7, 3290.2), (3290.0, 3302.8, 3288.5, 3301.8),
    (3300.6, 3305.0, 3295.9, 3303.5), (3303.5, 3317.1, 3303.4, 3309.2), (3310.0, 3314.3, 3309.0, 3311.2),
]
FEED = {0: (3271.9, 3292.7, 3260.0, 3278.0), 1: (3271.9, 3292.7, 3260.0, 3281.8), 2: (3271.9, 3292.7, 3260.0, 3281.8),
        5: (3271.9, 3301.3, 3260.0, 3296.7), 11: (3271.9, 3317.1, 3260.0, 3311.7)}
LATE = [True] * SLOT_COUNT
SP_1H = {"5M": 55, "10M": 63, "15M": 62, "30M": 89, "1H": 90}


def at(h, m, s=0, day=DAY):
    return IST.localize(day.replace(hour=h, minute=m, second=s))


def rows(upto=60):
    """The candles above as 1-minute rows: high and low in the first minute, close in the last."""
    out = []
    for i, (o, h, lo, c) in enumerate(FIVE):
        out += [(5 * i, o, h, lo, o), *((5 * i + k, o, o, o, o) for k in (1, 2, 3)), (5 * i + 4, o, max(o, c), min(o, c), c)]
    return [r for r in out if r[0] < upto]


def final(now=None):
    return fold_rows(rows(), 60, TODAY, now or at(10, 20))


def engine(symbols=("GLENMARK",), feed=True, day=DAY):
    """An engine holding the live feed's snapshots of the day."""
    o = Orchestrator()
    o.set_instruments([Instrument(symbol=s, token=str(i), sector="PHARMA") for i, s in enumerate(symbols)])
    for s in symbols if feed else ():
        for i, (op, h, lo, c) in FEED.items():
            o.sp_tracker.on_quote(s, at(9, 15, 58, day) + timedelta(minutes=5 * i + 4), c, op, h, lo)
    return o


def sp_of(o, now, monkeypatch):
    class Clock:
        @staticmethod
        def now(tz=None):
            return now

    monkeypatch.setattr("app.api.payloads.datetime", Clock)
    body = build_sp_structure_payload(o)
    return body["stocks"][0], body


# --- which candles are final --------------------------------------------------


def test_a_close_is_final_when_its_last_minute_is_published():
    early = fold_rows(rows(4), 3, TODAY, at(9, 20, 40))
    assert early == [None] * SLOT_COUNT                      # 09:19 is not out yet
    c = fold_rows(rows(5), 4, TODAY, at(9, 20, 40))
    assert c[0] == FIVE[0] and c[1] is None
    assert fold_rows(rows(5), 4, TODAY, at(9, 20, 10))[0] is None   # too soon to be complete


def test_the_twelve_candles_run_from_0915():
    c = final()
    assert c[1] == (3271.9, 3292.7, 3260.0, 3280.5)
    assert c[5] == (3271.9, 3301.3, 3260.0, 3296.7) and c[11] == (3271.9, 3317.1, 3260.0, 3311.2)


def test_a_slot_that_ended_without_trades_is_final_later():
    some = rows(3)                                           # nothing traded after 09:18
    assert fold_rows(some, 2, TODAY, at(9, 21, 40))[0] is None
    assert fold_rows(some, 2, TODAY, at(9, 24, 40))[0] is not None
    # Our feed saw a trade at 09:19: the source is behind, not the stock quiet.
    seen = [at(9, 19, 5)] + [None] * 11
    assert fold_rows(some, 2, TODAY, at(9, 24, 40), seen)[0] is None


def test_the_opening_auction_counts_and_another_share_is_refused():
    late = [(3270.0, 3292.7, 3262.0, 3280.5)] + [None] * 11
    feed = [(3259.0, 3292.7, 3259.0, 3280.0)] + [None] * 11
    assert with_opening_price(late, feed)[0] == (3259.0, 3292.7, 3259.0, 3280.5)
    with pytest.raises(AnotherShare):
        with_opening_price([(100, 101, 99, 100)] + [None] * 11, feed)


def test_a_low_from_after_the_close_is_not_taken_from_the_feed():
    """360ONE, 29 Dec: the packet of the last trade before 09:25 already had the day low of 09:25:0x."""
    official = [(1265.5, 1275.4, 1264.8, 1270.0), (1265.5, 1275.4, 1264.8, 1265.6)] + [None] * 10
    feed = [(1265.5, 1275.4, 1264.8, 1270.0), (1265.5, 1275.4, 1264.5, 1265.6)] + [None] * 10
    assert with_opening_price(official, feed) == official


# --- locked for the day -------------------------------------------------------


def test_the_board_shows_the_official_values(monkeypatch):
    o = engine()
    before, body = sp_of(o, at(10, 16), monkeypatch)
    assert before["sp"] == {"5M": 55, "10M": 67, "15M": 67, "30M": 89, "1H": 91} and body["confirmed"] == 0
    o.sp_official.offer("GLENMARK", TODAY, with_opening_price(final(), o.sp_tracker.slots("GLENMARK")), LATE)
    row, body = sp_of(o, at(10, 17), monkeypatch)
    assert row["sp"] == SP_1H and row["slot_src"] == ["official"] * 12 and row["stale"] == []
    assert body["confirmed"] == body["covered"] == 1 and body["is_today"]


def test_nothing_after_1015_changes_a_value(monkeypatch):
    """The fault of 29 Dec: repairs and restarts moved SP values until 13:30."""
    o = engine()
    o.sp_official.offer("GLENMARK", TODAY, final(), LATE)
    first, _ = sp_of(o, at(10, 17), monkeypatch)
    # An Angel repair rewrites the first hour, wrongly, at 13:20.
    for m in range(240):
        start = at(9, 15) + timedelta(minutes=m)
        o.ingest_minute(Candle(symbol="GLENMARK", start=start, end=start + timedelta(minutes=1),
                               open=3300, high=3400, low=3200, close=3390, volume=1), source="reconcile")
    assert o.sp_official.offer("GLENMARK", TODAY, [(1, 2, 0.5, 1.5)] * 12, LATE) == (0, 0, 12)
    after, _ = sp_of(o, at(13, 20), monkeypatch)
    # A restart: the candles come back from the DB as live ones, the locked ones as they were.
    again = Orchestrator()
    again.set_instruments(o.instruments)
    again.ingest_minute(Candle(symbol="GLENMARK", start=at(12, 0), end=at(12, 1), open=1, high=2, low=1, close=2, volume=1))
    assert again.sp_official.load(o.sp_official.dump()) == 1 and again.sp_official.dump() is None
    restarted, _ = sp_of(again, at(13, 21), monkeypatch)
    for row in (after, restarted):
        assert (row["slot_sp"], row["slot_ohlc"], row["bias"]) == (first["slot_sp"], first["slot_ohlc"], first["bias"])


def test_ranks_and_zones_read_the_same_candles():
    o = engine()
    o.sp_official.offer("GLENMARK", TODAY, final(), LATE)
    r = o.resolved_slots("GLENMARK", at(12, 0))
    assert r["src"][11] == SRC_BROKER and r["done"] == 12 and not any(r["stale"] + r["gap"])
    c = o.cumulative_first_candles()["GLENMARK"]["1H"]
    assert (c.open, c.high, c.low, c.close) == (3271.9, 3317.1, 3260.0, 3311.2)


def test_a_new_day_starts_without_yesterdays_candles():
    o = engine(day=DAY + timedelta(days=1))
    o.sp_official.offer("GLENMARK", TODAY, final(), LATE)
    r = o.resolved_slots("GLENMARK", at(9, 21, day=DAY + timedelta(days=1)))
    assert r["date"] == TODAY + timedelta(days=1) and r["official"] == [False] * 12 and r["slots"][0] == FEED[0]
    assert o.sp_official.missing(["GLENMARK"], TODAY + timedelta(days=1), at(9, 21, day=DAY + timedelta(days=1)))


def test_locked_candles_show_while_the_server_still_holds_an_older_day():
    o = engine(feed=False)
    for m in range(60):
        start = at(9, 15, day=DAY - timedelta(days=3)) + timedelta(minutes=m)
        o.ingest_minute(Candle(symbol="GLENMARK", start=start, end=start + timedelta(minutes=1), open=1, high=2, low=1, close=2, volume=1))
    o.sp_official.offer("GLENMARK", TODAY, final(), LATE)
    r = o.resolved_slots("GLENMARK", at(11, 0))
    assert r["date"] == TODAY and r["slots"] == final()


def test_missing_counts_only_closed_slots():
    s = OfficialSlots()
    assert s.missing(["X"], TODAY, at(9, 19)) == []
    assert s.missing(["X"], TODAY, at(9, 20, 40)) == ["X"]
    s.offer("X", TODAY, [FIVE[0]] + [None] * 11, late_slots(4, TODAY, at(9, 20, 40)))
    assert s.missing(["X"], TODAY, at(9, 20, 40)) == [] and s.missing(["X"], TODAY, at(9, 25, 40)) == ["X"]


def test_a_candle_is_read_twice_before_it_is_locked():
    s, now = OfficialSlots(), at(9, 20, 40)
    first, second = [FIVE[0]] + [None] * 11, [(3271.9, 3292.7, 3260.0, 3279.0)] + [None] * 11
    assert late_slots(4, TODAY, now) == [False] * 12
    assert s.offer("X", TODAY, first, late_slots(4, TODAY, now)) == (1, 0, 0)
    assert s.offer("X", TODAY, second, late_slots(5, TODAY, now)) == (0, 0, 0) and s.slots("X")[0] == FIVE[0]
    # The next close's look has the minutes after 09:20 too: what it says is locked.
    assert late_slots(9, TODAY, at(9, 25, 40))[:2] == [True, False]
    assert s.offer("X", TODAY, second, late_slots(9, TODAY, at(9, 25, 40))) == (0, 1, 0)
    assert s.offer("X", TODAY, first, LATE) == (0, 0, 1) and s.slots("X")[0] == second[0]
    # The last close gets its second look at 10:19; a restart in between does not lose that.
    s.offer("X", TODAY, final(), late_slots(59, TODAY, at(10, 15, 40)))
    again = OfficialSlots()
    again.load(s.dump())
    for store in (s, again):
        assert store.missing(["X"], TODAY, at(10, 16, 40)) == [] and store.missing(["X"], TODAY, at(10, 19, 40)) == ["X"]
        store.offer("X", TODAY, final(), late_slots(63, TODAY, at(10, 19, 40)))
        assert store.missing(["X"], TODAY, at(10, 20, 40)) == []


def test_angels_running_minute_is_not_taken_as_final():
    o = engine(feed=False)
    for m, op, h, lo, c in rows(5):
        start = at(9, 15) + timedelta(minutes=m)
        o.ingest_minute(Candle(symbol="GLENMARK", start=start, end=start + timedelta(minutes=1), open=op, high=h, low=lo, close=c, volume=1), source="reconcile")
    got, newest = exact_rows(o.books["GLENMARK"], TODAY)
    assert len(got) == 5 and newest == 3        # 09:19 may have been read before it ended
    assert fold_rows(got, newest, TODAY, at(9, 21))[0] is None


# --- reading the source -------------------------------------------------------


def _list(*entries):
    return gzip.compress(json.dumps([{"segment": k.split("|")[0], "name": "x", "trading_symbol": s, "instrument_type": t,
                                      "instrument_key": k} for s, t, k in entries]).replace("&", "\\u0026").encode())


LIST = _list(("GLENMARK", "N1", "NSE_EQ|INE935A07012"), ("GLENMARK", "EQ", "NSE_EQ|INE935A01035"),
             ("M&M", "EQ", "NSE_EQ|INE101A01026"), ("GLENMARK", "A", "BSE_EQ|INE935A01035"), ("OTHER", "EQ", "NSE_EQ|INE000000001"))


def test_keys_are_those_of_the_shares_whatever_the_chunks():
    want = {"GLENMARK": "NSE_EQ|INE935A01035", "M&M": "NSE_EQ|INE101A01026"}
    for size in (1, 7, 64, 100000):
        assert read_keys((LIST[i:i + size] for i in range(0, len(LIST), size)), set(want)) == want


def body(upto=65, day=TODAY):
    """The API's answer once ``upto`` minutes are published (newest first)."""
    r = [[f"{day}T{(555 + m) // 60:02d}:{(555 + m) % 60:02d}:00+05:30", *v, 100, 0] for m, *v in rows(upto)]
    r += [[f"{day}T10:{m - 45}:00+05:30", 3312.0, 3500.0, 3000.0, 3312.0, 100, 0] for m in range(60, upto)]
    return {"status": "success", "data": {"candles": r[::-1]}}


def test_an_answer_is_cut_to_the_first_hour_of_the_day():
    got, newest = read_candles(body(), TODAY)
    assert got == rows() and newest == 64
    assert read_candles(body(day=TODAY - timedelta(days=1)), TODAY) == ([], -1)
    assert read_candles({"status": "success", "data": {"candles": []}}, TODAY) == ([], -1)


class Source:
    """Stands in for the candle API."""

    def __init__(self, answer):
        self.answer, self.paths = answer, []

    def __call__(self, request):
        self.paths.append(request.url.raw_path.decode())
        return self.answer(request)


@pytest.fixture
def make(monkeypatch):
    monkeypatch.setattr(OfficialCandles, "_download_keys", lambda self, url, wanted: read_keys([LIST], wanted))

    def _make(orch, answer):
        src, told = Source(answer), []
        return OfficialCandles(orch, False, told.append, httpx.MockTransport(src)), src, told

    monkeypatch.setattr(service, "PAUSE_AFTER_EACH", 0)
    return _make


def run(feed, now):
    asyncio.run(feed.step(now))


def test_every_close_is_locked_a_minute_later_and_then_left_alone(make, monkeypatch):
    o = engine(("GLENMARK", "M&M"))
    upto = {"n": 4}                       # 09:19 not published yet
    feed, src, told = make(o, lambda r: httpx.Response(200, json=body(upto["n"])))
    run(feed, at(9, 20, 40))
    assert src.paths == ["/v3/historical-candle/intraday/NSE_EQ%7CINE935A01035/minutes/1",
                         "/v3/historical-candle/intraday/NSE_EQ%7CINE101A01026/minutes/1"]
    assert told == [] and o.sp_official.slots("GLENMARK") == [None] * 12
    upto["n"] = 5
    run(feed, at(9, 21, 40))
    assert told == ["sp_official"] and o.sp_official.slots("GLENMARK")[:2] == [FIVE[0], None]
    n = len(src.paths)
    run(feed, at(9, 22, 40))              # nothing missing: no request
    run(feed, at(9, 36, 40))              # a close in between is asked for once
    assert len(src.paths) == n
    upto["n"] = 20
    run(feed, at(9, 35, 40))              # and changes no rank: they use 09:20/25/30/45/10:15
    assert None not in o.sp_official.slots("GLENMARK")[:4] and told == ["sp_official"] * 2
    upto["n"] = 25
    run(feed, at(9, 40, 40))
    assert o.sp_official.slots("GLENMARK")[4] == final()[4] and told == ["sp_official"] * 2
    upto["n"] = 60
    run(feed, at(10, 15, 40))
    assert o.sp_official.slots("M&M") == final() and told == ["sp_official"] * 3
    n = len(src.paths)
    run(feed, at(10, 18, 40))
    assert len(src.paths) == n
    upto["n"] = 64
    run(feed, at(10, 19, 40))             # the second look at 10:15
    assert len(src.paths) == n + 2 and told == ["sp_official"] * 3
    run(feed, at(10, 20, 40))
    run(feed, at(15, 0, 40))
    assert len(src.paths) == n + 2
    assert o.state.sp_finalized and o.state.sp_view["sectors"]["PHARMA"][0].sp == {k: float(v) for k, v in SP_1H.items()}


def test_the_last_session_is_read_from_the_history(make):
    o = engine(feed=False)
    feed, src, _ = make(o, lambda r: httpx.Response(200, json=body()))
    run(feed, at(8, 0, 40, DAY + timedelta(days=1)))        # before the next open
    assert src.paths == [f"/v3/historical-candle/NSE_EQ%7CINE935A01035/minutes/1/{TODAY}/{TODAY}"]
    assert o.sp_official.slots("GLENMARK", TODAY) == final()


def test_a_silent_source_is_left_alone_and_angels_candles_are_used(make, monkeypatch, caplog):
    names = tuple(f"S{i}" for i in range(30))
    o = engine((*names, "GLENMARK"))
    keys = {s: f"NSE_EQ|{s}" for s in (*names, "GLENMARK")}
    feed, src, told = make(o, lambda r: httpx.Response(403))
    monkeypatch.setattr(OfficialCandles, "_download_keys", lambda self, url, wanted: keys)
    for m, op, h, lo, c in [*rows(), *((k, 3312.0, 3313.0, 3310.0, 3312.0) for k in range(60, 64))]:
        start = at(9, 15) + timedelta(minutes=m)
        o.ingest_minute(Candle(symbol="GLENMARK", start=start, end=start + timedelta(minutes=1), open=op, high=h, low=lo, close=c, volume=1), source="reconcile")
    run(feed, at(10, 17, 40))
    assert service.GIVE_UP_AFTER <= len(src.paths) < service.GIVE_UP_AFTER + service.WORKERS
    assert o.sp_official.slots("GLENMARK") == final() and told == ["sp_official"]
    assert o.sp_official.slots("S0") == [None] * 12 and "does not answer (HTTP 403)" in caplog.text
    n = len(src.paths)
    run(feed, at(10, 18, 40))
    assert len(src.paths) == n            # five minutes' rest
    r = o.resolved_slots("S0", at(10, 19))
    assert r["slots"][11] == FEED[11] and not r["official"][11]     # the feed's value stays
    # Angel's candles are shown, not locked: the source has the last word when it is back.
    assert o.sp_official.locked_for_the_day(["GLENMARK"], TODAY) == 0
    feed._quiet_until, feed._again_at = 0.0, {}
    src.answer = lambda r: httpx.Response(200, json=body())
    run(feed, at(10, 24, 40))
    assert o.sp_official.locked_for_the_day([*names, "GLENMARK"], TODAY) == 31


def test_a_late_source_is_waited_for(make):
    o = engine(feed=False)
    feed, _, _ = make(o, lambda r: httpx.Response(200, json=body(3)))
    for m in range(40):                   # what an Angel repair put in the book, all wrong
        start = at(9, 15) + timedelta(minutes=m)
        o.ingest_minute(Candle(symbol="GLENMARK", start=start, end=start + timedelta(minutes=1), open=1, high=9, low=1, close=5, volume=1), source="reconcile")
    run(feed, at(9, 20, 40))
    assert o.sp_official.slots("GLENMARK") == [None] * 12


def test_a_stock_without_candles_is_asked_less_and_less(make, monkeypatch):
    clock = {"t": 1000.0}
    monkeypatch.setattr(service, "_time", SimpleNamespace(monotonic=lambda: clock["t"]))
    o = engine(feed=False)
    feed, src, _ = make(o, lambda r: httpx.Response(200, json={"status": "success", "data": {"candles": []}}))
    for minute in range(60):
        clock["t"] = 1000.0 + 60 * minute
        run(feed, at(11, 0, 40) + timedelta(minutes=minute))
    assert len(src.paths) == 6            # after 0, 1, 3, 7, 15 and 31 minutes


def test_the_published_request_limit_is_kept(make, monkeypatch):
    monkeypatch.setattr(service, "MAX_PER_30_MIN", 3)
    names = tuple(f"S{i}" for i in range(10))
    o = engine(names, feed=False)
    feed, src, _ = make(o, lambda r: httpx.Response(200, json=body()))
    monkeypatch.setattr(OfficialCandles, "_download_keys", lambda self, url, wanted: {s: f"NSE_EQ|{s}" for s in names})
    run(feed, at(11, 0, 40))
    run(feed, at(11, 1, 40))
    assert len(src.paths) == 3 and sum(None not in o.sp_official.slots(s) for s in names) == 3


def test_the_job_runs_with_a_live_source_only():
    from app.scheduler.schedule import build_scheduler

    class Live:
        async def fetch_historical_candles(self, *a, **k):
            return 0

    assert build_scheduler(Orchestrator(), source=Live()).get_job("sp_official") is not None
    assert build_scheduler(Orchestrator()).get_job("sp_official") is None


def test_angels_candles_are_compared_twice_an_hour(make, caplog):
    caplog.set_level("INFO")
    o = engine(("GLENMARK", "M&M"))
    feed, _, _ = make(o, lambda r: httpx.Response(200, json=body()))
    run(feed, at(10, 17, 40))
    assert "6 of 10 SP values off (M&M 15M by 5" in caplog.text
    for m, op, h, lo, c in [*rows(), *((k, 3312.0, 3313.0, 3310.0, 3312.0) for k in range(60, 64))]:
        start = at(9, 15) + timedelta(minutes=m)
        o.ingest_minute(Candle(symbol="GLENMARK", start=start, end=start + timedelta(minutes=1), open=op, high=h, low=lo, close=c, volume=1), source="reconcile")
    run(feed, at(12, 49, 40))
    assert "agree" not in caplog.text
    run(feed, at(12, 50, 40))
    assert "agree with 12 of 12 locked ones" in caplog.text


def test_the_requests_do_not_fill_the_log(make, caplog):
    caplog.set_level("INFO")
    o = engine(feed=False)
    feed, src, _ = make(o, lambda r: httpx.Response(200, json=body()))
    run(feed, at(10, 17, 40))
    assert len(src.paths) == 1 and "api.upstox.com" not in caplog.text and "1/1 stocks complete, 1 locked for the day" in caplog.text
