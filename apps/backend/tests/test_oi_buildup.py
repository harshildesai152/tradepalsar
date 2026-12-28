"""OI Build-Up · Intraday page: the rules (engine) and what the API answers through a day."""
import asyncio
import json
import random
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.core.timeframes import IST
from app.engine import oi_buildup as bu

K = [100.0, 110.0, 120.0]
BASE = {100.0: {"call_oi": 10, "put_oi": 100}, 110.0: {"call_oi": 50, "put_oi": 50}, 120.0: {"call_oi": 100, "put_oi": 10}}


def rows(call, put, strikes=K):
    return list(zip(strikes, call, put))


def chain(base=BASE, **readings) -> bu.ChainDay:
    """s0=(spot, call, put) ... -> the day with those slots stored."""
    d = bu.ChainDay()
    d.set_base(base)
    for name, (spot, call, put) in readings.items():
        d.put(int(name[1:]), spot, rows(call, put))
    return d


def payload(d, live=None, quote=None, **meta) -> dict:
    return json.loads(bu.to_json(d, live, quote, meta))


# --- engine --------------------------------------------------------------------


def test_opening_is_the_previous_close_and_changes_add_up():
    p = payload(chain(s0=(109, [11, 50, 100], [100, 50, 10]), s1=(109, [15, 60, 100], [90, 50, 10])))
    assert p["times"] == ["09:15", "09:18"] and p["open_known"]
    assert p["call_oi"] == [[10, 50, 100], [15, 60, 100]]     # 09:15 = previous close, not the 09:15 reading
    assert p["total_call_oi"] == [160, 175] and p["call_change"] == [0, 15] and p["put_change"] == [0, -10]
    assert p["call_change_pct"][1] == 9.38
    assert p["pcr"] == [1.0, round(150 / 175, 4)] and p["pcr_change"][1] == round(p["pcr"][1] - 1, 4)


def test_partial_reading_is_not_an_unwinding():
    """23 Dec 2026, 15:40: a chain half-filled after a restart read as call OI -87%."""
    p = payload(chain(s1=(109, [12, 52, 102], [100, 50, 10]), s2=(109, [0, 53, 0], [0, 0, 11])))
    assert p["call_oi"][2] == [12, 53, 102] and p["put_oi"][2] == [100, 50, 11]
    d = chain(s1=(109, [12, 52, 102], [100, 50, 10]))
    d.put(2, 109, [(110.0, 53, 50)])                          # whole strikes missing
    assert payload(d)["call_oi"][2] == [12, 53, 102]


def test_strike_listed_today_opens_at_zero_and_a_hole_in_the_close_at_its_first_reading():
    base = {k: v for k, v in BASE.items() if k != 110.0}
    d = bu.ChainDay()
    d.set_base(base)
    d.put(1, 109, rows([10, 55, 100, 7], [100, 60, 10, 9], [*K, 130.0]))
    p = payload(d)
    assert p["strikes"] == [100, 110, 120, 130]
    assert p["call_oi"][0] == [10, 55, 100, 0] and p["put_oi"][0] == [100, 60, 10, 0]


def test_no_close_on_file():
    d = chain(base=None, s0=(109, [11, 50, 100], [1, 1, 1]), s1=(109, [12, 50, 100], [1, 1, 1]))
    p = payload(d)
    assert p["open_known"] and p["call_change"] == [0, 1]     # the 09:15 reading is the opening
    p = payload(chain(base=None, s1=(109, [12, 50, 100], [1, 1, 1])))
    assert not p["open_known"] and p["call_change"] == [None, None] and p["pcr_change"] == [None, None]
    assert p["call_wall"]["state"] == p["put_wall"]["state"] == [None, None]
    assert p["call_wall"]["change"] == [None, None] and p["real"] == [0, 1]


def test_missing_slots_are_carried_and_marked():
    p = payload(chain(s1=(109, [11, 50, 100], [100, 50, 10]), s4=(112, [15, 50, 100], [100, 50, 10])))
    assert p["real"] == [1, 1, 0, 0, 1]
    assert p["call_oi"][3] == p["call_oi"][1] and p["spot"] == [None, 109, 109, 109, 112]
    assert p["regime"][:4] == [None] * 4                      # first three slots, then a gap
    assert p["regime"][4] == {"k": "lb", "d": 4, "ds": 3.0}


@pytest.mark.parametrize("oi, state", [(1006, "build"), (1005, "hold"), (1000, "hold"), (995, "hold"), (994, "unwind")])
def test_wall_status_is_the_change_since_the_open(oi, state):
    opening = {k: {"call_oi": c, "put_oi": q} for k, c, q in rows([1, 5, 1000], [1, 1000, 1])}
    # on the way there it went to the other side, which the status does not care about
    way = {f"s{s}": (115, [1, 5, 2000 - oi], [1, 2000 - oi, 1]) for s in range(1, 8)}
    p = payload(chain(opening, **way, s8=(115, [1, 5, oi], [1, oi, 1])))
    for wall in (p["call_wall"], p["put_wall"]):
        assert wall["state"][-1] == state and wall["change"][-1] == oi - 1000 and wall["state"][0] == "hold"


@pytest.mark.parametrize("d_oi, d_spot, k", [(5, 1, "lb"), (5, -1, "sb"), (-5, 1, "sc"), (-5, -1, "lu"),
                                             (0, 1, "flat"), (5, 0.001, "flat")])
def test_regime(d_oi, d_spot, k):
    day = chain(**{f"s{s}": (109, [10, 50, 100], [100, 50, 10]) for s in range(4)},
                s4=(109 + d_spot, [10 + d_oi, 50, 100], [100, 50, 10]))
    assert payload(day)["regime"][4]["k"] == k


def test_walls_follow_spot_and_say_what_they_do():
    d = chain(**{f"s{s}": (115, [10, 50, 1000 + 2 * s], [500 - s, 700 - 10 * s, 900]) for s in range(1, 9)})
    p = payload(d)
    assert p["call_wall"]["strike"][-1] == 120 and p["put_wall"]["strike"][-1] == 110   # 900 at 120 is above spot
    assert p["call_wall"]["oi"][-1] == 1016 and p["call_wall"]["change"][-1] == 916
    # the status is the change since the open: the put wall grew from 50 and only lost a little lately
    assert p["call_wall"]["state"][-1] == p["put_wall"]["state"][-1] == "build"
    assert p["put_wall"]["oi"][-1] < p["put_wall"]["oi"][3]
    assert p["atm"][-1] == 110                                    # 115 is as near to 120: the lower one
    # spot on a strike belongs to both sides, spot outside the chain never fails
    assert payload(chain(s1=(110, [9, 99, 1], [1, 99, 9])))["call_wall"]["strike"][1] == 110
    p = payload(chain(s1=(500, [9, 99, 1], [1, 99, 9])))
    assert p["call_wall"]["strike"][1] == 120 and p["atm"][1] == 120
    p = payload(chain(s1=(1, [9, 99, 1], [1, 99, 9])))
    assert p["put_wall"]["strike"][1] == 100 and p["atm"][1] == 100


def test_max_pain_equals_the_definition():
    rng = random.Random(4)
    for _ in range(60):
        ks = sorted(rng.sample(range(1000, 3000, 50), rng.randint(1, 30)))
        c, p = [rng.randrange(0, 900) for _ in ks], [rng.randrange(0, 900) for _ in ks]
        pain = {x: sum(max(0, x - k) * a + max(0, k - x) * b for k, a, b in zip(ks, c, p)) for x in ks}
        assert bu.max_pain([float(k) for k in ks], c, p) == min(ks, key=lambda x: (pain[x], x))


def test_live_reading_replaces_the_forming_slot_only():
    d = chain(s1=(109, [11, 50, 100], [100, 50, 10]), s2=(110, [12, 50, 100], [100, 50, 10]))
    p = payload(d, live=(2, 111.0, rows([20, 50, 100], [100, 50, 10])))
    assert p["live_slot"] == 2 and p["call_oi"][2][0] == 20 and p["spot"][2] == 111
    p = payload(d, live=(3, 112.0, rows([21, 50, 100], [100, 50, 10])))
    assert p["live_slot"] == 3 and p["call_oi"][2][0] == 12       # 09:21 is back to its stored reading
    p = payload(d, live=(1, 99.0, rows([1, 1, 1], [1, 1, 1])))
    assert p["live_slot"] == -1 and p["call_oi"][1][0] == 11      # an old tick changes nothing


def test_first_minutes_of_the_day():
    d = bu.ChainDay()
    assert payload(d)["times"] == []
    d.set_base(BASE)
    p = payload(d, live=(0, 109.5, rows([11, 50, 100], [100, 50, 10])))
    assert p["times"] == ["09:15"] and p["spot"] == [109.5] and p["call_oi"] == [[10, 50, 100]]


def test_late_and_second_readings_recompute_what_follows():
    d = chain(s1=(109, [11, 50, 100], [100, 50, 10]), s3=(109, [0, 50, 100], [100, 50, 10]))
    assert payload(d)["call_oi"][3][0] == 11
    d.put(2, 109, rows([14, 50, 100], [100, 50, 10]))             # a bucket that was still missing
    p = payload(d)
    assert p["real"] == [1, 1, 1, 1] and p["call_oi"][3][0] == 14
    d.put(3, 109, rows([15, 0, 0], [0, 0, 0]))                    # the final chain over the early one
    assert payload(d)["call_oi"][3] == [15, 50, 100]


def test_futures_are_taken_at_the_moment_of_the_spot():
    d = chain(**{f"s{s}": (100 + s, [10, 50, 100], [100, 50, 10]) for s in (1, 2, 3)})
    quote = {"ltp": 150, "series": [{"t": "09:15", "open": 101, "ltp": 111}, {"t": "09:18", "ltp": 112},
                                    {"t": "09:21", "ltp": 113}]}
    p = payload(d, quote=quote, prev_close={"spot": 90.0, "futures": 100.0})
    # 09:15 its open; later slots the last price before the slot began
    assert p["futures"] == [101, 111, 112, 113] and p["premium"] == [None, 10, 10, 10]
    assert p["futures_change"] == [1, 11, 12, 13] and p["spot_change"] == [None, 11, 12, 13]
    p = payload(d, live=(3, 105.0, rows([10, 50, 100], [100, 50, 10])), quote=quote)
    assert p["futures"][3] == 150 and p["premium"][3] == 45 and p["futures_change"][3] is None


def test_closing_slot_takes_the_last_futures_trade():
    """F&O trade until 15:40: the close is the last trade against the closing spot."""
    d = chain(s126=(100, [10, 50, 100], [100, 50, 10]), s128=(97, [10, 50, 100], [100, 50, 10]))
    series = [{"t": "15:30", "ltp": 104}, {"t": "15:33", "ltp": 105}, {"t": "15:36", "ltp": 103}, {"t": "15:39", "open": 102, "ltp": 101}]
    p = payload(d, quote={"ltp": 101, "series": series})
    assert p["times"][-4:] == ["15:30", "15:33", "15:36", "15:40"]
    assert p["futures"][-3:] == [104, 105, 101] and p["premium"][-1] == 4
    p = payload(d, quote={"ltp": 0, "series": series[:1]})         # prices unknown after 15:33: both carried
    assert p["futures"][-2:] == [104, 104] and p["premium"][-2:] == [4, 4]


def test_a_holiday_is_recognised():
    same = (109, [11, 50, 100], [100, 50, 10])
    assert chain(**{f"s{s}": same for s in range(4)}).traded()     # too early to tell
    frozen = chain(**{f"s{s}": same for s in range(5)})
    assert not frozen.traded()
    assert frozen.fingerprint() == bu.fingerprint(rows([11, 50, 100], [100, 50, 10]))
    frozen.put(5, 109, rows([11, 51, 100], [100, 50, 10]))
    assert frozen.traded()


# --- service and route -----------------------------------------------------------

DAY, PREV = date(2026, 12, 23), date(2026, 12, 22)
EXP = "29DEC2026"
URL = f"/api/oi/index/NIFTY%2050/buildup?expiry={EXP}"


def at(h, m, s=0, day=DAY):
    return IST.localize(datetime(day.year, day.month, day.day, h, m, s))


def analytics(spot, call, put, strikes=K):
    return {"index": "NIFTY 50", "expiry": EXP, "spot": spot, "strikes": [
        {"strike": k, "call_oi": float(c), "put_oi": float(p)} for k, c, p in rows(call, put, strikes)]}


@pytest.fixture
def page(tmp_path, monkeypatch):
    """The real route, service, engine and repository on SQLite; clock and market data are set by the test."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    from app.api.routes.auth import get_current_user
    from app.api.routes.oi import index_oi
    from app.db import models, repository
    from app.services import oi_buildup as svc

    # NullPool: `store` runs in its own event loop, a connection must not outlive it.
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/t.db", poolclass=NullPool)
    sm = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(repository, "get_sessionmaker", lambda: sm)
    monkeypatch.setattr(repository, "get_engine", lambda: engine)
    monkeypatch.setattr(repository, "_PREV_CLOSE_CACHE", {})
    monkeypatch.setattr(svc, "_chains", {})
    monkeypatch.setattr(svc, "_closes", {})
    monkeypatch.setattr(svc, "_last_spots", {})
    p = SimpleNamespace(svc=svc, repo=repository, now=at(10, 1), live=None, day_closes={"spot": 0.0, "fut": {}},
                        futures={"ltp": 118.0, "expiry": EXP, "prev_close": 99.0,
                                 "series": [{"t": "09:54", "ltp": 115.0}, {"t": "09:57", "ltp": 116.0}]})

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return p.now

    monkeypatch.setattr(svc, "datetime", Clock)

    async def futures(index, expiry, day):
        return p.futures

    async def futures_prev_close(index, expiry, day):
        return 88.0

    app = FastAPI()
    app.include_router(index_oi.router)
    app.dependency_overrides[get_current_user] = lambda: None
    app.state.orchestrator = SimpleNamespace(indices={}, prev_close_oi={}, prev_close_date={})
    app.state.data_source = SimpleNamespace(
        get_live_option_chain=lambda i: p.live, fetch_index_futures=futures,
        futures_prev_close=futures_prev_close, index_day_closes=lambda i: p.day_closes)

    def store(when, spot, call, put, feed=False):
        a = {"NIFTY 50": analytics(spot, call, put)}
        asyncio.run(repository.save_index_oi_5m(when, a))
        if feed:
            svc.feed(when, a)

    def get(**headers):
        for c in svc._chains.values():
            c.expires = min(c.expires, 0.0)                # time passes between two polls
        return p.client.get(URL, headers=headers)

    p.store, p.get = store, get

    async def create():
        async with engine.begin() as c:
            await c.run_sync(models.Base.metadata.create_all)

    asyncio.run(create())
    store(at(15, 36, day=PREV), 101, [9, 49, 99], [99, 49, 9])
    store(at(15, 40, day=PREV), 100, [10, 50, 100], [100, 50, 10])
    with TestClient(app) as client:
        p.client = client
        yield p


def test_a_day_on_the_page(page):
    from app.services.oi_buildup import _chains

    # before the open: yesterday, and asked again right at 09:15
    page.now = at(9, 10)
    r = page.get().json()
    assert (r["state"], r["trade_date"], r["poll_s"]) == ("pre_open", "2026-12-22", 310)
    assert not r["open_known"] and r["times"][-1] == "15:40"
    page.now = at(9, 14, 50)                     # the answer must be stale when the page asks again
    assert page.get().json()["poll_s"] == 20
    assert all(c.expires - c.built < 20 for c in _chains.values())

    # live: stored buckets, the forming one from the stream, change since yesterday's close
    page.now = at(10, 1, 30)
    page.store(at(9, 57), 111, [15, 50, 100], [100, 50, 10])
    page.live = {"expiry": EXP, "spot": 112.0, "as_of": at(10, 1, 25).isoformat(),
                 "strikes": analytics(0, [25, 50, 100], [100, 50, 10])["strikes"]}
    r = page.get().json()
    assert (r["state"], r["trade_date"], r["poll_s"], r["opening_from"]) == ("live", "2026-12-23", 10, "2026-12-22")
    assert r["times"][r["live_slot"]] == "10:00" and r["call_change"][-2:] == [5, 15] and r["spot"][-1] == 112
    assert r["futures"][-1] == 118 and r["premium"][-1] == 6
    assert r["prev_close"] == {"spot": 100.0, "futures": 99.0} and r["spot_change"][-1] == 12
    assert r["as_of"].startswith("2026-12-23T10:01:25")

    # the collector hands the next bucket over in memory: no second read of the day
    page.live = None
    page.store(at(10, 0), 113, [16, 50, 100], [100, 50, 10], feed=True)
    r = page.get().json()
    assert r["live_slot"] == -1 and r["spot"][-1] == 113 and r["call_change"][-1] == 6

    # the feed stops: said so, instead of a green "live"
    page.now = at(10, 6)
    assert page.get().json()["state"] == "delayed"

    # after the close, then the exchange's final chain over the early reading
    page.now = at(15, 42)
    page.store(at(15, 40), 114, [1, 0, 0], [0, 0, 0], feed=True)
    r = page.get().json()
    assert (r["state"], r["poll_s"], r["call_oi"][-1]) == ("closed", 60, [1, 50, 100])
    page.now = at(16, 17)
    page.store(at(15, 40), 115, [30, 60, 90], [70, 40, 20], feed=True)
    r = page.get().json()
    assert r["call_oi"][-1] == [30, 60, 90] and r["spot"][-1] == 115 and r["as_of"].startswith("2026-12-23T15:40")
    page.now = at(17, 0)
    assert page.get().json()["poll_s"] == 60                       # the futures' last trade is still to be read
    for c in _chains.values():
        c.quote_due = 0.0
    assert page.get().json()["poll_s"] == 900


def test_missed_buckets_are_read_once_they_are_there(page):
    page.store(at(9, 57), 111, [15, 50, 100], [100, 50, 10])
    assert page.get().json()["times"][-1] == "09:57"
    page.store(at(10, 0), 113, [16, 50, 100], [100, 50, 10])       # by another instance: nobody handed it over
    page.now = at(10, 4)
    c = next(iter(page.svc._chains.values()))
    c.read_at -= 30
    assert page.get().json()["times"][-1] == "10:00"


def test_unchanged_answer_is_a_304(page):
    page.now = at(18, 0)
    page.store(at(9, 57), 111, [15, 50, 100], [100, 50, 10])
    r = page.get()
    assert r.headers["content-encoding"] == "gzip" and r.json()["state"] == "closed"
    again = page.get(**{"If-None-Match": r.headers["etag"]})
    assert again.status_code == 304 and again.headers["etag"] == r.headers["etag"]
    plain = page.get(**{"Accept-Encoding": "identity"})
    assert "content-encoding" not in plain.headers and plain.json() == r.json()


def test_an_open_page_downloads_only_the_changed_slots(page):
    """Every 10-15 s an open page downloaded the whole day again: 25-40 MB an hour."""

    def poll(held, **headers):
        """What useBuildup.js does with an answer."""
        page.get()                                                 # refreshes the server's answer
        r = page.client.get(URL, params={"expiry": EXP, "have": held["oi_rev"]}, headers=headers).json()
        patch = r.pop("oi_patch", None)
        if patch:
            assert patch["from"] == held["oi_rev"] and not {"call_oi", "put_oi"} & set(r)
            for side in ("call_oi", "put_oi"):
                r[side] = held[side][:len(r["times"])]
                for i, slot in enumerate(patch["slots"]):
                    r[side][slot:slot + 1] = [patch[side][i]]
        return r, patch and patch["slots"]

    for m in range(15, 60, 3):
        page.store(at(9, m), 100, [10, 50, 100], [100, 50, m])
    held = page.get().json()
    assert held["oi_rev"] and "oi_patch" not in held

    page.store(at(10, 0), 101, [11, 50, 100], [100, 50, 60], feed=True)
    r, slots = poll(held)
    assert slots == [15] and r == page.get().json()                # 10:00, the 16th slot
    again, slots = poll(r)
    assert slots == [] and again == r                              # nothing new
    page.store(at(9, 30), 100, [10, 77, 100], [100, 50, 30], feed=True)
    r2, slots = poll(r)
    assert slots == [5] and r2 == page.get().json()                # an old slot corrected
    r3, slots = poll(held)
    assert slots == [5, 15] and r3 == r2                           # a page that missed one answer

    # the whole answer: a version nobody knows, and no gzip
    assert poll({**r2, "oi_rev": "0" * 16}) == (r2, None)
    assert poll(r2, **{"Accept-Encoding": "identity"}) == (r2, None)
    # a strike more shifts the tables: no slot can be patched
    asyncio.run(page.repo.save_index_oi_5m(at(10, 3), a := {"NIFTY 50": analytics(101, [1, 2, 3, 4], [4, 3, 2, 1], [*K, 140])}))
    page.svc.feed(at(10, 3), a)
    page.now = at(10, 4)
    r4, slots = poll(r2)
    assert slots is None and len(r4["strikes"]) == 4 and r4 == page.get().json()


def test_holiday_shows_the_last_session(page):
    page.now = at(9, 31, day=DAY)
    for m in (15, 18, 21, 24, 27):                                 # the frozen chain, stored all day
        page.store(at(9, m), 100, [10, 50, 100], [100, 50, 10])
    r = page.get().json()
    assert (r["state"], r["trade_date"]) == ("previous", "2026-12-22")
    page.store(at(9, 30), 100, [10, 50, 100], [100, 50, 10], feed=True)
    assert page.get().json()["trade_date"] == "2026-12-22"
    page.store(at(9, 33), 101, [10, 51, 100], [100, 50, 10], feed=True)   # it trades after all
    page.now = at(9, 34)
    assert page.get().json()["trade_date"] == "2026-12-23"


def test_without_the_contract_file(page, monkeypatch):
    """Angel refuses its contract file at times: the nearest expiry then comes from our own readings."""
    async def refused(index):
        raise RuntimeError("403 Forbidden")

    async def offered(index):
        return [EXP, "26JAN2027"]

    page.store(at(9, 57), 111, [15, 50, 100], [100, 50, 10])
    monkeypatch.setattr(page.svc.oi_expiries, "datetime", page.svc.datetime)      # the test's clock
    source, url = page.client.app.state.data_source, "/api/oi/index/NIFTY%2050/buildup"
    source.get_available_expiries = offered
    assert page.client.get(url).json()["expiry"] == EXP
    source.get_available_expiries = refused
    page.svc._chains.clear()
    r = page.client.get(url)
    assert (r.status_code, r.json()["expiry"], r.json()["trade_date"]) == (200, EXP, DAY.isoformat())
    assert page.client.get("/api/oi/index/SENSEX/buildup").status_code == 503    # nothing stored for it


def test_a_day_without_data_is_never_passed_off_as_today(page):
    """The market is open, or has been, and nothing was collected: the page is told that the data is old."""
    state = lambda: (page.get().json()["state"], page.get().json()["trade_date"])
    for now, want in (
        (at(9, 14), "pre_open"), (at(9, 16), "previous"),          # the first reading is on its way
        (at(9, 20), "outdated"), (at(13, 0), "outdated"), (at(20, 0), "outdated"),
        (at(8, 0, day=DAY + timedelta(days=1)), "outdated"),
    ):
        page.now = now
        assert state() == (want, PREV.isoformat()), now
    page.now = at(13, 0)
    page.store(at(12, 57), 111, [15, 50, 100], [100, 50, 10], feed=True)
    assert state() == ("live", DAY.isoformat())


def test_index_cards(page):
    """Live from the index board; after hours the last stored reading, also when the board is empty."""
    def save(when, name, spot):
        asyncio.run(page.repo.save_index_oi_5m(when, {name: {**analytics(spot, [1, 1, 1], [1, 1, 1]), "index": name}}))

    board = page.client.app.state.orchestrator.indices
    board.update({
        "NIFTY 50": {"ltp": 112.5, "change": 12.5, "pct_change": 12.5, "high": 114.0, "low": 99.0, "open": 101.0},
        "BANK NIFTY": {"ltp": 510.0, "change": -5.0, "pct_change": -0.97, "high": 520.0, "low": 505.0, "open": 515.0},
        "SENSEX": {"ltp": 810.0, "change": 0.0, "pct_change": 0.0, "high": 0.0, "low": 0.0, "open": 0.0},
    })
    save(at(15, 40, day=PREV), "SENSEX", 800)
    save(at(15, 40, day=PREV), "FIN NIFTY", 250)
    page.store(at(9, 57), 111, [15, 50, 100], [100, 50, 10])
    page.live = {**analytics(111.9, [16, 50, 100], [100, 50, 10]), "as_of": at(10, 1).isoformat()}
    got = page.get().json()
    cards = got["quotes"]
    assert cards["NIFTY 50"] == {"price": 112.5, "change": 12.5, "change_pct": 12.5, "high": 114.0, "low": 99.0}
    assert got["spot"][-1] == 112.5                                # the page and its card agree
    assert cards["BANK NIFTY"]["change_pct"] == -0.97
    assert cards["SENSEX"] == {"price": 810.0, "change": 10.0, "change_pct": 1.25, "high": None, "low": None}
    assert cards["FIN NIFTY"] == dict.fromkeys(("price", "change", "change_pct", "high", "low"))  # nothing of today

    save(at(15, 40), "BANK NIFTY", 508)
    save(at(15, 40, day=PREV), "BANK NIFTY", 500)
    page.store(at(15, 40), 113, [16, 50, 100], [100, 50, 10])
    page.now, page.live = at(18, 0), None
    page.svc._last_spots.clear()
    cards = page.get().json()["quotes"]
    assert cards["NIFTY 50"] == {"price": 113.0, "change": 13.0, "change_pct": 13.0, "high": 114.0, "low": 99.0}
    board.clear()                                                  # a restart, and Angel does not answer
    cards = page.get().json()["quotes"]
    assert cards["BANK NIFTY"] == {"price": 508.0, "change": 8.0, "change_pct": 1.6, "high": None, "low": None}


def test_previous_closes_are_kept_from_the_quotes(page):
    """After 15:30 a quote's `close` is TODAY's close: "pts today" then read almost 0."""
    page.store(at(9, 57), 111, [15, 50, 100], [100, 50, 10])
    page.day_closes = {"spot": 100.45, "fut": {EXP: 101.2}}
    asyncio.run(page.svc.record_prev_closes(SimpleNamespace(index_day_closes=lambda i: page.day_closes), ["NIFTY 50"]))
    page.svc._closes.clear()                                       # a restart
    page.now = at(16, 0)
    page.day_closes = {"spot": 111.0, "fut": {EXP: 112.0}}         # today's close by now
    page.futures = {**page.futures, "prev_close": 112.0}
    assert page.get().json()["prev_close"] == {"spot": 100.45, "futures": 101.2}
    # nothing kept: our own last spot of the day before, the futures' daily candle
    page.svc._chains.clear()
    page.svc._closes[DAY] = {}
    assert page.get().json()["prev_close"] == {"spot": 100.0, "futures": 88.0}


def test_futures_trouble_never_costs_the_page(page):
    page.store(at(9, 57), 111, [15, 50, 100], [100, 50, 10])
    good, page.futures = page.futures, {}
    r = page.get().json()
    assert r["spot"][-1] == 111 and set(r["futures"]) == {None}
    page.futures = good
    c = next(iter(page.svc._chains.values()))
    c.quote_due = 0.0
    assert page.get().json()["futures"][-1] == 115.0               # the price when 09:57 began
    page.futures, c.quote_due = {}, 0.0
    assert page.get().json()["futures"][-1] == 115.0               # throttled again: the last answer stays


def test_late_previous_close_of_the_futures_is_fetched_soon(page):
    """23 Dec: the price came in time, its previous close a moment later: "— pts today" for 15 minutes."""
    page.store(at(9, 57), 111, [15, 50, 100], [100, 50, 10])
    page.now = at(18, 0)
    source = page.client.app.state.data_source

    async def slow(*a):
        await asyncio.sleep(1.2)
        return 88.0

    source.futures_prev_close = slow
    r = page.get().json()
    assert r["futures"][-1] and r["futures_change"][-1] is None and r["poll_s"] == 6
    for _ in range(3):
        r = page.get().json()
    assert r["futures_change"][-1] is not None and r["poll_s"] == 900
    # never answered: a few chances, then the page rests
    page.svc._chains.clear()
    page.futures, polls = {}, []
    for _ in range(6):
        for c in page.svc._chains.values():
            c.quote_due = 0.0
        polls.append(page.get().json()["poll_s"])
    assert polls == [60, 60, 60, 60, 900, 900]


def test_bad_requests_and_no_data(page):
    get = page.client.get
    assert get("/api/oi/index/ACME/buildup").status_code == 404
    assert get("/api/oi/index/NIFTY%2050/buildup?expiry=junk").status_code == 422
    r = get("/api/oi/index/NIFTY%2050/buildup?expiry=05JAN2027").json()
    assert (r["state"], r["trade_date"], r["times"], r["call_oi"]) == ("no_data", None, [], [])


def test_database_trouble_keeps_the_last_answer(page, monkeypatch):
    page.store(at(9, 57), 111, [15, 50, 100], [100, 50, 10])
    first = page.get().json()

    async def broken(*a, **k):
        raise OSError("connection lost")

    monkeypatch.setattr(page.repo, "load_index_prev_close_oi", broken)
    assert page.get().json() == first
    page.svc._chains.clear()
    r = page.get()
    assert r.status_code == 503 and "OI data" in r.json()["detail"]


def test_chains_in_memory_are_bounded(page):
    for i in range(12):
        page.client.get(f"/api/oi/index/NIFTY%2050/buildup?expiry=0{i % 9 + 1}JAN20{27 + i}")
    assert len(page.svc._chains) == page.svc._MAX_CHAINS
    c = next(iter(page.svc._chains.values()))
    c.used -= 10_000                                               # nobody looks at it any more
    page.svc.feed(at(10, 0), {c.index: {**analytics(1, [1, 1, 1], [1, 1, 1]), "expiry": c.expiry}})
    assert (c.index, c.expiry) not in page.svc._chains


# --- collection: what is stored and which reading is the close -------------------------


def test_saved_bucket_is_updated_in_place(page):
    async def stored():
        out = []
        async for part in page.repo.iter_index_oi_readings("NIFTY 50", EXP, DAY):
            out += part
        return out

    page.store(at(9, 57), 111, [15, 50, 100], [100, 50, 10])
    page.store(at(9, 57), 112, [16, 51, 101], [101, 51, 11])
    (when, spot, got), = asyncio.run(stored())
    assert (when, spot, sorted(got)) == (at(9, 57), 112, [(100, 16, 101), (110, 51, 51), (120, 101, 11)])


def test_previous_close_is_the_last_complete_chain(page):
    """22 Dec 2026: BANK NIFTY's last bucket held 151 of 229 strikes and became the next day's opening."""
    strikes = [float(k) for k in range(100, 300, 10)]
    ones = [1] * len(strikes)
    day = PREV - timedelta(days=1)

    def save(when, a):
        asyncio.run(page.repo.save_index_oi_5m(when, {"NIFTY 50": a}))

    save(at(15, 36, day=day), analytics(100, [5] * 20, ones, strikes))
    save(at(15, 39, day=day), analytics(100, [7] * 20, ones, strikes))
    save(at(15, 40, day=day), analytics(100, [3] * 9, ones[:9], strikes[:9]))
    pc = asyncio.run(page.repo.load_index_prev_close_oi("NIFTY 50", EXP, PREV))
    assert pc["bucket"] == at(15, 39, day=day) and len(pc["strikes"]) == 20 and pc["strikes"][100.0]["call_oi"] == 7
