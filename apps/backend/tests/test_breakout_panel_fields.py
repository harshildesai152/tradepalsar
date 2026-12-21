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
        ((11, 15), True),
        # No upper cutoff: Part 3 counts a break at any time after 10:15, and the
        # panel used to hide everything past 11:15 -- so most of the session's
        # real breaks were detected, stored and then never displayed.
        ((11, 16), True),
        ((14, 0), True),
        ((15, 29), True),
        ((9, 45), False),   # inside the zone itself -> not a panel event
    ],
)
def test_panel_window_is_everything_after_10_15(hm, expected):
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


# --- stale-row guard ---------------------------------------------------------
#
# A board read at 10:54 showed breaks timed 11:15 AM: rows stamped with today's
# trade_date but carrying YESTERDAY's candle. The payload now believes the
# candle, not the label.

from datetime import date, timedelta  # noqa: E402

from app.api.payloads import event_belongs_to_day  # noqa: E402

TODAY = date(2026, 12, 10)


def test_row_from_todays_candle_is_kept():
    assert event_belongs_to_day(_t(10, 16), TODAY) is True
    assert event_belongs_to_day(_t(11, 15), TODAY) is True


def test_row_carrying_yesterdays_candle_is_dropped():
    yesterday = datetime(2026, 12, 9, 11, 15, tzinfo=IST)
    assert event_belongs_to_day(yesterday, TODAY) is False


def test_row_carrying_a_future_candle_is_dropped():
    tomorrow = datetime(2026, 12, 11, 10, 30, tzinfo=IST)
    assert event_belongs_to_day(tomorrow, TODAY) is False


def test_missing_time_is_dropped():
    assert event_belongs_to_day(None, TODAY) is False


def test_day_is_decided_in_ist_not_utc():
    # 2026-12-10 00:30 IST is 2026-12-09 19:00 UTC: the IST day is what counts,
    # so a stored UTC-tz datetime must still land on the Indian trading day.
    from datetime import timezone

    as_utc = datetime(2026, 12, 9, 19, 0, tzinfo=timezone.utc)
    assert as_utc.astimezone(IST).date() == TODAY
    assert event_belongs_to_day(as_utc, TODAY) is True
    assert event_belongs_to_day(as_utc, TODAY - timedelta(days=1)) is False
