"""Verify the 1H Breakout Filter (Part 3) -- ranking by breakout TIME."""
from app.engine.breakout_filter import build_breakout_filter, detect_breakout
from app.engine.aggregator import SymbolCandleBook
from tests.conftest import book_from_minutes, fill_hour, minute_candle


def _stock_with_breakout(symbol, high, low, close, brk_h, brk_m, brk_price):
    minutes = fill_hour(symbol, 9, 15, 10, 15, high=high, low=low, open_=low, close=close)
    if brk_h is not None:
        minutes.append(minute_candle(symbol, brk_h, brk_m, brk_price, brk_price, brk_price, brk_price))
    return book_from_minutes(symbol, minutes)


def test_breakout_detected_in_window():
    # OFSS zone high 10630; 10:22 close 10640 > 10630 -> breakout.
    book = _stock_with_breakout("OFSS", 10630, 10410, 10570, 10, 22, 10640)
    entry = detect_breakout("OFSS", "IT", book, sector_is_bearish=False)
    assert entry is not None
    assert entry.one_hour_high == 10630
    assert entry.one_hour_sp == 73.0  # documented
    assert entry.breakout_price == 10640


def test_breakout_after_11_still_shows():
    # Breakout close at 11:05 -> no upper cutoff -> still detected.
    book = _stock_with_breakout("LATE", 100, 90, 95, 11, 5, 110)
    entry = detect_breakout("LATE", "X", book, sector_is_bearish=False)
    assert entry is not None
    assert entry.breakout_price == 110


def test_no_breakout_when_price_never_exceeds_zone_high():
    book = _stock_with_breakout("FLAT", 100, 90, 95, 10, 30, 99)  # 99 < 100
    assert detect_breakout("FLAT", "X", book, sector_is_bearish=False) is None


def test_bearish_sector_still_shows_upward_break():
    # Bearish sector must NOT flip direction: a close above zone high still fires.
    book = _stock_with_breakout("SUNPHARMA", 1205, 1165, 1180, 10, 30, 1210)  # 1210 > 1205
    entry = detect_breakout("SUNPHARMA", "PHARMA", book, sector_is_bearish=True)
    assert entry is not None
    assert entry.breakout_price == 1210


def test_downward_break_is_a_breakdown():
    # A close BELOW zone low is a BREAKDOWN (never a breakout), in any sector.
    book = _stock_with_breakout("SUNPHARMA", 1205, 1165, 1180, 10, 30, 1160)  # 1160 < 1165
    entry = detect_breakout("SUNPHARMA", "PHARMA", book, sector_is_bearish=True)
    assert entry is not None
    assert entry.direction == "BREAKDOWN"
    assert entry.breakout_price == 1160
    assert entry.one_hour_low == 1165


def test_breakdown_in_bullish_sector():
    book = _stock_with_breakout("TCS", 4000, 3950, 3990, 10, 40, 3940)
    entry = detect_breakout("TCS", "IT", book, sector_is_bearish=False)
    assert entry is not None and entry.direction == "BREAKDOWN"


def test_close_equal_to_zone_low_is_not_breakdown():
    book = _stock_with_breakout("EQ", 100, 90, 95, 10, 30, 90)
    assert detect_breakout("EQ", "X", book, sector_is_bearish=False) is None


def test_upward_breakout_direction_is_breakout():
    book = _stock_with_breakout("OFSS", 10630, 10410, 10570, 10, 22, 10640)
    assert detect_breakout("OFSS", "IT", book, sector_is_bearish=False).direction == "BREAKOUT"


def test_only_first_event_counts():
    # Breaks DOWN at 10:20, then UP at 10:40 -> stays a breakdown (first event).
    minutes = fill_hour("FLIP", 9, 15, 10, 15, high=100, low=90, open_=90, close=95)
    minutes.append(minute_candle("FLIP", 10, 20, 89, 89, 89, 89))
    minutes.append(minute_candle("FLIP", 10, 40, 101, 101, 101, 101))
    entry = detect_breakout("FLIP", "X", book_from_minutes("FLIP", minutes), False)
    assert entry.direction == "BREAKDOWN"
    assert entry.breakout_price == 89

    # And the reverse: UP first, DOWN later -> stays a breakout.
    minutes = fill_hour("FLOP", 9, 15, 10, 15, high=100, low=90, open_=90, close=95)
    minutes.append(minute_candle("FLOP", 10, 20, 101, 101, 101, 101))
    minutes.append(minute_candle("FLOP", 10, 40, 89, 89, 89, 89))
    entry = detect_breakout("FLOP", "X", book_from_minutes("FLOP", minutes), False)
    assert entry.direction == "BREAKOUT"


def test_breakdowns_do_not_shift_breakout_ranks():
    # A breakdown at 10:16 (earliest of all) must not push breakouts down.
    infy = _stock_with_breakout("INFY", 1925, 1870, 1923, 10, 17, 1928)
    ofss = _stock_with_breakout("OFSS", 10630, 10410, 10570, 10, 22, 10640)
    down = _stock_with_breakout("DOWN", 100, 90, 95, 10, 16, 85)
    down2 = _stock_with_breakout("DOWN2", 100, 90, 95, 10, 30, 80)
    section = build_breakout_filter(
        [("INFY", "IT", False), ("OFSS", "IT", False), ("DOWN", "X", False), ("DOWN2", "X", False)],
        {"INFY": infy, "OFSS": ofss, "DOWN": down, "DOWN2": down2},
    )
    got = {(e.symbol, e.direction, e.rank) for e in section}
    assert got == {
        ("INFY", "BREAKOUT", 1),
        ("OFSS", "BREAKOUT", 2),
        ("DOWN", "BREAKDOWN", 1),
        ("DOWN2", "BREAKDOWN", 2),
    }


def test_ranking_is_by_time_not_sp():
    # INFY breaks at 10:17 (rank 1); OFSS breaks at 10:22 (rank later) even
    # though OFSS has a different SP. VEDL (higher SP than OFSS) breaks at 10:25
    # and must rank BELOW OFSS because OFSS broke earlier.
    infy = _stock_with_breakout("INFY", 1925, 1870, 1923, 10, 17, 1928)
    ofss = _stock_with_breakout("OFSS", 10630, 10410, 10570, 10, 22, 10640)
    vedl = _stock_with_breakout("VEDL", 460, 436, 458, 10, 25, 462)

    books = {"INFY": infy, "OFSS": ofss, "VEDL": vedl}
    section = build_breakout_filter(
        [("INFY", "IT", False), ("OFSS", "IT", False), ("VEDL", "METAL", False)],
        books,
    )
    order = [(e.symbol, e.rank) for e in section]
    assert order == [("INFY", 1), ("OFSS", 2), ("VEDL", 3)]


# --- scan memoisation (sub-minute rescans) ----------------------------------
#
# run_breakout_filter now fires every 15s so a break reaches the Sector Scope
# board within seconds. build_breakout_filter memoises each symbol against its
# book revision to keep that affordable. These tests pin the property that
# makes the memo safe: a cached run must return exactly what an uncached run
# would, including after the candles change underneath it.


def _triples():
    return [("INFY", "IT", False), ("DOWN", "X", False)]


def _books():
    return {
        "INFY": _stock_with_breakout("INFY", 1925, 1870, 1923, 10, 17, 1928),
        "DOWN": _stock_with_breakout("DOWN", 100, 90, 95, 10, 16, 85),
    }


def _shape(section):
    return [
        (e.symbol, e.direction, e.rank, e.breakout_price, e.breakout_time, e.one_hour_sp)
        for e in section
    ]


def test_cached_scan_matches_uncached_scan():
    books = _books()
    cache = {}
    first = build_breakout_filter(_triples(), books, cache=cache)
    second = build_breakout_filter(_triples(), books, cache=cache)  # served from cache
    plain = build_breakout_filter(_triples(), books)                # no cache at all
    assert _shape(first) == _shape(second) == _shape(plain)
    assert len(second) == 2


def test_a_new_candle_invalidates_the_cache():
    # FLAT has no event yet; the cache must not freeze that "no event" answer
    # when the next minute actually breaks the zone.
    book = _stock_with_breakout("FLAT", 100, 90, 95, 10, 30, 99)  # 99 < 100: no event
    books = {"FLAT": book}
    cache = {}
    assert build_breakout_filter([("FLAT", "X", False)], books, cache=cache) == []

    book.add_minute(minute_candle("FLAT", 10, 31, 101, 101, 101, 101))
    section = build_breakout_filter([("FLAT", "X", False)], books, cache=cache)
    assert [(e.symbol, e.direction, e.breakout_price) for e in section] == [
        ("FLAT", "BREAKOUT", 101.0)
    ]


def test_a_repaired_candle_invalidates_the_cache():
    # A broker-exact repair that REMOVES the break (the 1-min close is nudged
    # back inside the zone) must be picked up, not masked by the memo.
    book = _stock_with_breakout("FIX", 100, 90, 95, 10, 30, 101)
    books = {"FIX": book}
    cache = {}
    assert len(build_breakout_filter([("FIX", "X", False)], books, cache=cache)) == 1

    # same minute, authoritative source -> replaces it
    book.add_minute(minute_candle("FIX", 10, 30, 99, 99, 99, 99), live=False)
    assert build_breakout_filter([("FIX", "X", False)], books, cache=cache) == []


def test_sector_direction_flip_rescans_instead_of_serving_the_cache():
    # The sector's bullish/bearish flag is an input to detect_breakout (it
    # selects the reference 1H SP) and the 30s sector_scope job can flip it
    # with no candle moving, so it is part of the cache key: after a flip the
    # memo must re-run the scan and agree with an uncached one.
    books = {"SUN": _stock_with_breakout("SUN", 1205, 1165, 1180, 10, 30, 1210)}
    cache = {}
    build_breakout_filter([("SUN", "PHARMA", False)], books, cache=cache)
    assert cache["SUN"][0][2] is False

    flipped = build_breakout_filter([("SUN", "PHARMA", True)], books, cache=cache)
    assert cache["SUN"][0][2] is True  # key moved -> a real rescan happened
    assert _shape(flipped) == _shape(build_breakout_filter([("SUN", "PHARMA", True)], books))


def test_cached_entry_keeps_current_price_live():
    # current_price is the one field that moves without a candle mutation
    # being relevant to the scan; a cache hit must still report the latest.
    book = _stock_with_breakout("LIVE", 100, 90, 95, 10, 30, 101)
    books = {"LIVE": book}
    cache = {}
    build_breakout_filter([("LIVE", "X", False)], books, cache=cache)
    book.add_minute(minute_candle("LIVE", 10, 31, 105, 105, 105, 105))
    entry = build_breakout_filter([("LIVE", "X", False)], books, cache=cache)[0]
    assert entry.current_price == 105.0
    assert entry.breakout_price == 101.0  # first event still wins


def test_book_revision_moves_only_on_real_mutations():
    book = _stock_with_breakout("REV", 100, 90, 95, 10, 30, 99)
    start = book.revision
    book.add_minute(minute_candle("REV", 10, 31, 98, 98, 98, 98))
    assert book.revision > start
    steady = book.revision
    assert build_breakout_filter([("REV", "X", False)], {"REV": book}, cache={}) == []
    assert book.revision == steady  # scanning never mutates the book


# --- day boundary ------------------------------------------------------------
#
# A board read at 10:54 was showing breaks timed 11:15 AM. The engine had
# scanned books that still held only YESTERDAY's minutes (normal for the first
# minutes after a restart, while ~200 symbols rehydrate through a rate-limited
# broker API), and those events were filed under today. These pin the guard.

def test_scan_skips_a_book_still_on_another_day():
    from datetime import timedelta as _td

    book = _stock_with_breakout("STALE", 100, 90, 95, 10, 30, 105)
    day = book.trading_date
    triples = [("STALE", "X", False)]

    # unpinned: the old behaviour, the break is reported whatever day it is on
    assert len(build_breakout_filter(triples, {"STALE": book})) == 1
    # pinned to the book's own day: still reported
    assert len(build_breakout_filter(triples, {"STALE": book}, trading_date=day)) == 1
    # pinned to the NEXT day: the book is stale, so it contributes nothing
    assert build_breakout_filter(triples, {"STALE": book}, trading_date=day + _td(days=1)) == []


def test_trading_date_is_the_newest_candles_day():
    book = _stock_with_breakout("D", 100, 90, 95, 10, 30, 105)
    assert book.trading_date == minute_candle("D", 10, 30, 1, 1, 1, 1).start.date()
    assert SymbolCandleBook("EMPTY").trading_date is None


def test_pinning_does_not_disturb_the_cache():
    from datetime import timedelta as _td

    book = _stock_with_breakout("C", 100, 90, 95, 10, 30, 105)
    day = book.trading_date
    cache = {}
    a = build_breakout_filter([("C", "X", False)], {"C": book}, cache=cache, trading_date=day)
    b = build_breakout_filter([("C", "X", False)], {"C": book}, cache=cache, trading_date=day)
    assert _shape(a) == _shape(b) and len(a) == 1
    # a skipped symbol must not leave a bogus entry behind for the day it IS on
    skipped = build_breakout_filter(
        [("C", "X", False)], {"C": book}, cache=cache, trading_date=day + _td(days=1)
    )
    assert skipped == []
    again = build_breakout_filter([("C", "X", False)], {"C": book}, cache=cache, trading_date=day)
    assert _shape(again) == _shape(a)
