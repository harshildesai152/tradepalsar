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
