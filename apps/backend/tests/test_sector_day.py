"""The sector line of the Stock OI Overview (engine/sector_day.py)."""
from datetime import datetime, timedelta

import pytest

from app.engine.sector_day import change_at, sector_day
from app.engine.sector_flux import DayGrid, build_sector_flux
from app.engine.stock_oi_calc import IST

OPEN = datetime(2026, 12, 30, 9, 15, tzinfo=IST)


def _grid(**stocks):
    """symbol={minute since 09:15: close}"""
    g = DayGrid()
    for sym, closes in stocks.items():
        g.add_rows((sym, OPEN + timedelta(minutes=m), c, c, 10) for m, c in closes.items())
    return g


def test_plain_average_with_forward_fill():
    d = sector_day(_grid(A={0: 101, 1: 102, 3: 104}, B={1: 98, 2: 99}), {"A": 100, "B": 100})
    assert d["change"] == [1.0, 0.0, 0.5, 1.5]      # B joins at 09:16, A holds 102 at 09:17
    assert d["stocks"] == 2 and d["close"] is None


def test_same_number_as_sector_flux():
    a = {m: 100 + m / 7 for m in range(60)}
    b = {m: 250 - m / 3 for m in range(0, 60, 2)}
    bases = {"A": 99.5, "B": 251.0}
    flux = build_sector_flux(_grid(A=a, B=b), {}, {"A": "IT", "B": "IT"}, official=bases)
    day = sector_day(_grid(A=a, B=b), bases)
    assert [day["change"][i * 5 + 4] for i in range(12)] == flux["sectors"][0]["series"]


def test_stock_without_usable_close_is_left_out():
    g = _grid(A={0: 101}, NOBASE={0: 50}, SPLIT={0: 20})
    d = sector_day(g, {"A": 100, "SPLIT": 100})
    assert d["change"] == [1.0] and d["stocks"] == 1
    assert sector_day(g, {}) is None


def test_broken_point_is_ignored():
    d = sector_day(_grid(A={0: 100, 1: 10000, 2: 101, 3: 101, 4: 101}), {"A": 100})
    assert d["change"][:3] == [0.0, 0.0, 1.0]


def test_a_silent_feed_is_a_gap_not_a_flat_line():
    d = sector_day(_grid(A={0: 101, 30: 103}), {"A": 100})
    assert d["change"][10] == 1.0 and d["change"][11] is None and d["change"][30] == 3.0
    # stopped at 09:45: a reading at 09:50 still counts, one at 10:15 has no sector value
    assert change_at(d, 9 * 60 + 50) == 3.0
    assert change_at(d, 10 * 60 + 15) is None
    assert change_at(d, 9 * 60) is None


def test_the_last_price_holds_after_trading():
    d = sector_day(_grid(A={m: 101 for m in range(375)}), {"A": 100})     # last candle 15:29
    assert change_at(d, 15 * 60 + 45) == 1.0


def test_the_day_ends_on_the_official_close_as_in_sector_flux():
    a, b, c = ({m: p for m in range(375)} for p in (101, 99, 100))
    bases = {"A": 100, "B": 100, "C": 100}
    ends = {"A": 103, "B": 98, "C": 140}            # C: 40% from its last price, not trusted
    flux = build_sector_flux(_grid(A=a, B=b, C=c), {}, dict.fromkeys("ABC", "IT"), official=bases, day_close=ends)
    d = sector_day(_grid(A=a, B=b, C=c), bases, ends)
    assert d["close"] == flux["sectors"][0]["series"][-1] == 0.33
    assert change_at(d, 15 * 60 + 45, final=True) == 0.33
    assert change_at(d, 15 * 60 + 45) == 0.0        # only the last reading of the day
    assert change_at(d, 12 * 60, final=True) == 0.0  # and not a day that stopped at noon


def test_no_prices():
    assert sector_day(DayGrid(), {"A": 100}) is None


@pytest.mark.parametrize("sym,name", [("RELIANCE", "ENERGY"), ("NOSUCHSTOCK", None)])
def test_sector_of(sym, name):
    from app.services.sector_change import sector_of
    assert sector_of(sym) == name
