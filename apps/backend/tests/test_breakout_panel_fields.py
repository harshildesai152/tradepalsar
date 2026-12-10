"""Sector Scope 1H SP Breakout Panel fields added to /api/stocks rows."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.api.payloads import breakout_panel_fields

IST = ZoneInfo("Asia/Kolkata")


def _t(h: int, m: int) -> datetime:
    return datetime(2026, 12, 10, h, m, tzinfo=IST)


def test_range_pct_is_zone_size_as_percent_of_low():
    f = breakout_panel_fields(102.0, 100.0, _t(10, 30))
    assert f["one_hour_range_pct"] == 2.0
    assert f["one_hour_high"] == 102.0
    assert f["one_hour_low"] == 100.0


def test_range_pct_rounds_to_two_decimals():
    # (1452.35 - 1418.10) / 1418.10 * 100 = 2.4152...
    assert breakout_panel_fields(1452.35, 1418.10, _t(10, 30))["one_hour_range_pct"] == 2.42


@pytest.mark.parametrize("high,low", [(None, 100.0), (100.0, None), (100.0, 0.0), (99.0, 100.0)])
def test_range_pct_none_when_unusable(high, low):
    assert breakout_panel_fields(high, low, _t(10, 30))["one_hour_range_pct"] is None


@pytest.mark.parametrize(
    "hm,expected",
    [
        ((10, 15), False),  # zone candle itself, not after 10:15
        ((10, 16), True),   # first possible 1-minute close after the zone
        ((10, 59), True),
        ((11, 15), True),   # inclusive end of the 2nd 1H candle
        ((11, 16), False),  # after 11:15 -> never added to the panel
        ((14, 0), False),
    ],
)
def test_panel_window_10_15_to_11_15(hm, expected):
    assert breakout_panel_fields(102.0, 100.0, _t(*hm))["sp_panel_eligible"] is expected


def test_window_uses_ist_even_for_utc_timestamps():
    utc = datetime(2026, 12, 10, 5, 0, tzinfo=ZoneInfo("UTC"))  # 10:30 IST
    assert breakout_panel_fields(102.0, 100.0, utc.astimezone(IST))["sp_panel_eligible"] is True


def test_no_event_defaults():
    f = breakout_panel_fields(None, None, None)
    assert f == {
        "one_hour_high": None,
        "one_hour_low": None,
        "one_hour_range_pct": None,
        "sp_panel_eligible": False,
    }
