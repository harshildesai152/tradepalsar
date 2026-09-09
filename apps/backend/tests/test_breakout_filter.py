"""Verify the 1H Breakout Filter (Part 3) -- ranking by breakout TIME."""
from app.engine.breakout_filter import build_breakout_filter, detect_breakout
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


def test_downward_break_does_not_trigger():
    # A close BELOW zone low is never a breakout, in any sector.
    book = _stock_with_breakout("SUNPHARMA", 1205, 1165, 1180, 10, 30, 1160)  # 1160 < 1165
    assert detect_breakout("SUNPHARMA", "PHARMA", book, sector_is_bearish=True) is None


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
