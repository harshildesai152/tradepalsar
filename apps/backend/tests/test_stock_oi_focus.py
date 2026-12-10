"""The 1-minute focus tier: which stocks get the full-chain refresh."""
from app.services import stock_oi_focus as f


def setup_function():
    f.reset()


def test_fixed_first_then_most_recent_capped():
    f.touch("aaa")
    f.touch("BBB")
    f.touch("CCC")
    assert f.active(600, 3, ["ZZZ"]) == ["ZZZ", "CCC", "BBB"]


def test_expired_symbols_drop_out():
    f.touch("AAA")
    assert f.active(600, 5) == ["AAA"]
    assert f.active(-1, 5) == []  # ttl elapsed


def test_fixed_symbols_parsing_and_is_focused():
    fixed = f.fixed_symbols(" reliance, ,HDFCBANK ")
    assert fixed == ["RELIANCE", "HDFCBANK"]
    assert f.is_focused("hdfcbank", 600, 5, fixed)
    assert not f.is_focused("TCS", 600, 5, fixed)


# --- sticky day focus (Dec 10 2026: charts were cut while nobody watched) ----
from datetime import date

D1, D2 = date(2026, 12, 10), date(2026, 12, 11)


def test_sticky_day_keeps_a_stock_viewed_today_past_the_ttl():
    f.touch("RELIANCE", D1)
    assert f.active(-1, 5, None, D1) == ["RELIANCE"]   # ttl elapsed, still focused today
    assert f.active(-1, 5) == []                        # without sticky: expires as before


def test_sticky_day_drops_yesterdays_stocks():
    f.touch("RELIANCE", D1)
    assert f.active(600, 5, None, D2) == []


def test_restore_after_restart_keeps_order_and_newer_touch():
    f.touch("TCS", D1)
    f.restore(["RELIANCE", "INFY", "TCS"], D1)          # oldest first
    assert f.active(-1, 5, None, D1) == ["TCS", "INFY", "RELIANCE"]


def test_sticky_still_capped_most_recent_first():
    for s in ["A", "B", "C"]:
        f.touch(s, D1)
    assert f.active(-1, 2, None, D1) == ["C", "B"]
