"""Sector Flux grid: 5-minute slots, % vs previous close, forward fill, sector average."""
from datetime import datetime
from zoneinfo import ZoneInfo

from app.engine.sector_flux import SLOTS, TIMES, build_sector_flux, slot_of

IST = ZoneInfo("Asia/Kolkata")
SECTOR = {"AAA": "IT", "BBB": "IT", "CCC": "BANK"}


def _t(h, m):
    return datetime(2026, 12, 4, h, m, tzinfo=IST)


def test_grid_labels_and_slots():
    assert len(TIMES) == SLOTS == 76 and TIMES[0] == "09:15" and TIMES[-1] == "15:30"
    assert slot_of(_t(9, 14)) is None
    assert slot_of(_t(9, 15)) == 0 and slot_of(_t(9, 19)) == 0 and slot_of(_t(9, 20)) == 1
    assert slot_of(_t(15, 29)) == 74 and slot_of(_t(15, 40)) == 75
    # the same instant given in UTC (as Postgres returns it) and as naive IST (SQLite)
    from datetime import timezone
    assert slot_of(_t(9, 20).astimezone(timezone.utc)) == 1
    assert slot_of(_t(12, 7).astimezone(timezone.utc)) == slot_of(datetime(2026, 12, 4, 12, 7)) == 34


def test_change_vs_prev_close_last_candle_wins_and_forward_fill():
    rows = [
        # given out of order on purpose: the 09:19 close must win slot 0
        ("AAA", _t(9, 19), 101, 102, 10),
        ("AAA", _t(9, 15), 100, 101, 5),
        ("AAA", _t(9, 31), 102, 99, 1),      # slot 3; slots 1-2 forward-fill 102
        ("BBB", _t(9, 26), 50, 51, 2),        # first reading in slot 2
        ("CCC", _t(9, 16), 10, 10, 0),
        ("ZZZ", _t(9, 16), 1, 1, 0),          # not a tracked symbol: ignored
    ]
    out = build_sector_flux(rows, {"AAA": 100, "BBB": 50, "CCC": 10}, SECTOR, avg_volume={"AAA": 1000})
    assert out["latest_slot"] == 3
    it = {s["symbol"]: s for s in out["stocks"]["IT"]}
    assert it["AAA"]["ltp"] == [102, 102, 102, 99]
    assert it["AAA"]["change"] == [2.0, 2.0, 2.0, -1.0]
    assert it["AAA"]["volume"] == [15, 15, 15, 16]            # cumulative
    assert it["AAA"]["avg_volume"] == 1000
    assert it["BBB"]["change"] == [None, None, 2.0, 2.0]       # nothing before its first candle
    sec = {s["name"]: s for s in out["sectors"]}
    # IT = average of the stocks that have a reading at that slot
    assert sec["IT"]["series"] == [2.0, 2.0, 2.0, 0.5]
    assert sec["IT"]["advancing"] == [1, 1, 2, 1] and sec["IT"]["declining"] == [0, 0, 0, 1]
    assert sec["BANK"]["series"] == [0.0, 0.0, 0.0, 0.0]
    assert [s["name"] for s in out["sectors"]] == ["IT", "BANK"]   # strongest first


def test_missing_prev_close_falls_back_to_the_open_and_empty_day():
    out = build_sector_flux([("CCC", _t(9, 15), 10, 11, 0)], {}, SECTOR)
    assert out["stocks"]["BANK"][0]["change"] == [10.0]
    empty = build_sector_flux([], {}, SECTOR)
    assert empty["latest_slot"] == -1 and empty["sectors"] == [] and empty["stocks"] == {}
