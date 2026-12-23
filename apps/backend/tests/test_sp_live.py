"""Exact first-hour SP: exchange day-OHLC tracker, source priority, rounding."""
from datetime import timedelta

from app.core.timeframes import IST
from app.engine.sp_live import (
    SRC_BROKER,
    SRC_EXCHANGE,
    SRC_TICKS,
    SpTracker,
    resolve_slots,
    slots_complete,
)
from app.engine.sp_math import long_short_sp, round_sp, sp
from tests.conftest import DAY, book_from_minutes, minute_candle


def at(h, m, s=0):
    return IST.localize(DAY.replace(hour=h, minute=m, second=s))


def test_round_half_up_survives_float_noise():
    # (100.91 - 100) / 2 * 100 is 45.5 on paper but 45.4999999 in floats.
    assert sp(102, 100, 100.91) == 46
    assert round_sp(45.49) == 45 and round_sp(66.67) == 67


def test_long_and_short_are_whole_numbers_from_the_same_candle():
    assert long_short_sp(110, 100, 107.5) == (75, 25)
    assert long_short_sp(102, 100, 100.91) == (46, 55)  # 45.5 -> 46, 54.5 -> 55
    assert long_short_sp(100, 100, 100) == (0, 0)


def test_tracker_uses_exchange_day_high_low_not_just_ticks_seen():
    t = SpTracker()
    t.on_quote("ABB", at(9, 14, 59), 7400, 7400, 7400, 7400)  # pre-open: ignored
    # We only saw two ticks in 09:15-09:20, but the exchange says the day high
    # is 7479 and low 7402 -- that is the real candle.
    t.on_quote("ABB", at(9, 16, 2), 7450, 7422, 7470, 7410)
    t.on_quote("ABB", at(9, 19, 58), 7472, 7422, 7479, 7402)
    t.on_quote("ABB", at(9, 20, 1), 7471, 7422, 7479, 7402)  # next slot
    s = t.slots("ABB")
    assert s[0] == (7422, 7479, 7402, 7472)
    assert s[1] == (7422, 7479, 7402, 7471)
    assert t.live("ABB")[:4] == (7422, 7479, 7402, 7471)


def test_tracker_widens_range_when_day_fields_lag_the_ltp():
    t = SpTracker()
    t.on_quote("X", at(9, 15, 30), 105, 100, 104, 99)
    assert t.slots("X")[0] == (100, 105, 99, 105)


def test_tracker_resets_on_a_new_day_and_ignores_older_packets():
    t = SpTracker()
    t.on_quote("X", at(9, 16), 101, 100, 101, 100)
    t.on_quote("X", at(9, 16) + timedelta(days=1), 201, 200, 201, 200)
    t.on_quote("X", at(9, 17), 999, 100, 999, 100)  # stale day
    assert t.trade_date == (DAY + timedelta(days=1)).date()
    assert t.slots("X")[0] == (200, 201, 200, 201)


def test_dump_and_load_round_trip_keeps_live_values_first():
    t = SpTracker()
    t.on_quote("X", at(9, 16), 101, 100, 102, 99)
    day, raw = t.dump()
    assert raw is not None and t.dump()[1] is None  # unchanged -> nothing to save
    t2 = SpTracker()
    t2.on_quote("X", at(9, 21), 103, 100, 103, 99)
    assert t2.load(day, raw) == 1
    assert t2.slots("X")[0] == (100, 102, 99, 101) and t2.slots("X")[1] == (100, 103, 99, 103)


def _book(symbol, minutes, exact_upto=None):
    book = book_from_minutes(symbol, [])
    for c in minutes:
        live = exact_upto is None or c.start >= exact_upto
        book.add_minute(c, live=live)
    return book


def _hour(symbol):
    out = []
    for i in range(60):
        h, m = divmod(9 * 60 + 15 + i, 60)
        out.append(minute_candle(symbol, h, m, 100 + i, 100 + i + 0.5, 100 + i - 0.5, 100 + i))
    return out


def test_broker_minutes_win_then_exchange_then_ticks():
    mins = _hour("X")
    # broker-exact up to 09:25; ticks after
    book = _book("X", mins, exact_upto=at(9, 25))
    t = SpTracker()
    t.on_quote("X", at(9, 29, 59), 120, 100, 130, 90)   # slot 2 (09:30)
    r = resolve_slots(book, t, "X", at(10, 30))
    assert r["src"][0] == SRC_BROKER and r["src"][1] == SRC_BROKER
    assert r["slots"][0] == (100, 104.5, 99.5, 104)
    assert r["src"][2] == SRC_EXCHANGE and r["slots"][2] == (100, 130, 90, 120)
    assert r["src"][3] == SRC_TICKS and r["slots"][3][3] == 119
    assert r["done"] == 12 and r["live"] is None


def test_only_closed_slots_today_plus_a_live_value():
    mins = [c for c in _hour("X") if c.start < at(9, 42)]
    book = _book("X", mins)
    t = SpTracker()
    t.on_quote("X", at(9, 41, 30), 126, 100, 127, 99.5)
    now = at(9, 42)
    r = resolve_slots(book, t, "X", now)
    assert r["done"] == 5  # 09:20 ... 09:40 closed; 09:45 still forming
    assert r["live_slot"] == 5 and r["live"] == (100, 127, 99.5, 126)
    assert all(r["slots"][i] is not None for i in range(5)) and r["slots"][5] is None


def test_tracker_on_a_newer_day_than_the_book_ignores_the_old_book():
    book = _book("X", _hour("X"))  # previous session in the book
    t = SpTracker()
    nxt = at(9, 20, 30) + timedelta(days=1)
    t.on_quote("X", nxt - timedelta(seconds=40), 50, 48, 51, 47)
    r = resolve_slots(book, t, "X", nxt)
    assert r["date"] == nxt.date() and r["done"] == 1
    assert r["slots"][0] == (48, 51, 47, 50) and r["src"][0] == SRC_EXCHANGE


def test_angel_tick_feeds_exchange_day_ohlc_to_the_tracker():
    import threading
    from types import SimpleNamespace

    from app.data.angel_one import EXCH_NSE_CM, AngelOneDataSource

    src = object.__new__(AngelOneDataSource)
    for name, val in dict(
        _index_by_token={}, _idx_fut_token_map={}, _opt_token_map={}, _fut_token_symbol={},
        _token_symbol={"13": "ABB"}, _last_price={}, _open_price={}, _spike_rejects={},
        _last_price_tick_at=None, ws_gaps=[], _ws_quote={}, _ws_fut={}, _cum_vol={},
        _building={}, _building_lock=threading.Lock(), _loop=None,
        settings=SimpleNamespace(use_futures_prices=False),
    ).items():
        setattr(src, name, val)
    t = SpTracker()
    src.on_day_quote = t.on_quote
    ts_ms = int(at(9, 18, 30).timestamp() * 1000)
    src._on_tick([{
        "token": "13", "exchange_type": EXCH_NSE_CM, "exchange_timestamp": ts_ms,
        "last_traded_price": 747200, "open_price_of_the_day": 742200,
        "high_price_of_the_day": 747900, "low_price_of_the_day": 740200,
    }])
    assert t.slots("ABB")[0] == (7422, 7479, 7402, 7472)


def test_late_packet_of_a_trade_before_the_close_still_sets_that_close():
    # HINDPETRO 15 Dec: last trade 09:19:59 at 388.20 reached us at 09:20:00.3.
    # Kite 09:15 5M: O 390.20 H 391.00 L 385.95 C 388.20 -> LONG 45 / SHORT 55.
    import threading
    from types import SimpleNamespace

    from app.data.angel_one import EXCH_NSE_CM, AngelOneDataSource

    src = object.__new__(AngelOneDataSource)
    for name, val in dict(
        _index_by_token={}, _idx_fut_token_map={}, _opt_token_map={}, _fut_token_symbol={},
        _token_symbol={"1406": "HINDPETRO"}, _last_price={}, _open_price={}, _spike_rejects={},
        _last_price_tick_at=None, ws_gaps=[], _ws_quote={}, _ws_fut={}, _cum_vol={},
        _building={}, _building_lock=threading.Lock(), _loop=None,
        settings=SimpleNamespace(use_futures_prices=False),
    ).items():
        setattr(src, name, val)
    t = SpTracker()
    src.on_day_quote = t.on_quote

    def tick(packet, trade, ltp, hi=391.0):
        src._on_tick([{
            "token": "1406", "exchange_type": EXCH_NSE_CM,
            "exchange_timestamp": int(packet.timestamp() * 1000),
            "last_traded_timestamp": int(trade.timestamp()),
            "last_traded_price": ltp * 100, "open_price_of_the_day": 39020,
            "high_price_of_the_day": hi * 100, "low_price_of_the_day": 38595,
        }])

    tick(at(9, 19, 58), at(9, 19, 57), 388.50)
    tick(at(9, 20, 0) + timedelta(milliseconds=300), at(9, 19, 59), 388.20)  # late packet
    tick(at(9, 20, 2), at(9, 20, 2), 388.40)
    assert t.slots("HINDPETRO")[0] == (390.2, 391.0, 385.95, 388.2)
    assert long_short_sp(391.0, 385.95, 388.2) == (45, 55)
    assert t.slots("HINDPETRO")[1][3] == 388.4
    # an older trade arriving even later never overwrites the newer one
    tick(at(9, 20, 5), at(9, 19, 50), 388.90)
    assert t.slots("HINDPETRO")[0][3] == 388.2


# --- restart / feed gap inside the first hour --------------------------------

def _feed(t, symbol, h, m, s, ltp, hi, lo, o=100):
    t.on_quote(symbol, at(h, m, s), ltp, o, hi, lo)


def test_times_survive_a_dump_and_old_dumps_without_times_still_load():
    t = SpTracker()
    _feed(t, "X", 9, 36, 5, 101, 102, 99)
    day, raw = t.dump()
    t2 = SpTracker()
    assert t2.load(day, raw) == 1
    assert t2.times("X")[0][4] == at(9, 36, 5) and t2.times("X")[1][4] == at(9, 36, 5)
    import json
    old = json.loads(raw); old.pop("_ts")
    t3 = SpTracker()
    assert t3.load(day, json.dumps(old)) == 1
    assert t3.times("X")[0] == [None] * 12


def test_slot_cut_short_by_a_restart_is_a_gap_until_broker_minutes_finish_it():
    # Process died at 09:36:05 and ticks came back at 09:41 -- the 09:40 value
    # is really the 09:36 one.
    t = SpTracker()
    _feed(t, "X", 9, 36, 5, 101, 102, 99)
    _feed(t, "X", 9, 41, 0, 95, 110, 94)
    book = _book("X", [minute_candle("X", 9, m, 100, 102, 99, 101) for m in range(15, 37)])
    r = resolve_slots(book, t, "X", at(9, 42))
    assert r["stale"][4] and r["gap"][4]
    assert not slots_complete(r, DAY.date())

    # broker backfill of the hole: high 110 and the real 09:40 close of 96
    for m in range(36, 40):
        book.add_minute(minute_candle("X", 9, m, 101, 110, 95, 96), live=False)
    r = resolve_slots(book, t, "X", at(9, 42))
    assert r["slots"][4] == (100, 110, 95, 96) and r["src"][4] == SRC_EXCHANGE
    assert not r["stale"][4]


def test_lagging_feed_is_stale_but_not_a_gap():
    t = SpTracker()
    _feed(t, "X", 9, 19, 58, 101, 102, 99)
    _feed(t, "X", 9, 23, 0, 101, 102, 99)      # clock says 09:25:30, feed is behind
    r = resolve_slots(None, t, "X", at(9, 25, 30))
    assert r["stale"][:2] == [False, True] and r["gap"][:2] == [False, False]
    assert slots_complete(r, DAY.date())        # no broker calls for a slow feed
    assert resolve_slots(None, t, "X", at(9, 32))["gap"][1]  # long silent: a gap


def test_stock_that_did_not_trade_carries_its_exact_candle_and_is_not_stale():
    t = SpTracker()
    _feed(t, "X", 9, 19, 0, 101, 102, 99)
    _feed(t, "Y", 9, 19, 59, 50, 51, 49, 50)
    _feed(t, "Y", 9, 24, 59, 50, 51, 49, 50)
    book = _book("X", [minute_candle("X", 9, 19, 101, 101, 101, 101)])
    r = resolve_slots(book, t, "X", at(9, 25, 1))
    assert r["slots"][1] == (100, 102, 99, 101) and r["src"][1] == SRC_EXCHANGE
    assert not any(r["stale"])


def test_broker_minutes_that_stop_early_do_not_beat_the_exchange_snapshot():
    book = _book("X", [c for c in _hour("X") if c.start < at(9, 20)], exact_upto=at(9, 20))
    t = SpTracker()
    _feed(t, "X", 9, 24, 59, 120, 130, 90)
    r = resolve_slots(book, t, "X", at(9, 25, 2))
    assert r["src"][0] == SRC_BROKER
    assert r["slots"][1] == (100, 130, 90, 120) and r["src"][1] == SRC_EXCHANGE


def test_first_hour_minutes_matches_a_plain_scan_over_two_days():
    from datetime import time
    mins = _hour("X")
    nxt = [c.model_copy(update={"start": c.start + timedelta(days=1), "end": c.end + timedelta(days=1)}) for c in mins]
    late = [minute_candle("X", 10, 15 + i, 1, 1, 1, 1) for i in range(5)]
    late = [c.model_copy(update={"start": c.start + timedelta(days=1)}) for c in late]
    book = _book("X", mins + nxt + late)
    got, exact = book.first_hour_minutes()
    assert got == book._slice(time(9, 15), time(10, 15)) == nxt and exact == [False] * 60
