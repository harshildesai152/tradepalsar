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
    from datetime import UTC
    naive_ist = datetime(2026, 12, 4, 12, 7)  # noqa: DTZ001 -- SQLite hands back naive IST
    assert slot_of(_t(9, 20).astimezone(UTC)) == 1
    assert slot_of(_t(12, 7).astimezone(UTC)) == slot_of(naive_ist) == 34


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


def test_broken_points_and_untrusted_previous_close_are_ignored():
    rows = [
        ("AAA", _t(9, 15), 100, 101, 1),
        ("AAA", _t(9, 20), 101, 10100, 1),   # a price in paise: ignored
        ("AAA", _t(9, 25), 101, 102, 1),
        ("AAA", _t(9, 30), 102, 103, 1),
        # BBB: whole day in a different scale from its previous close -> run from the day's open
        ("BBB", _t(9, 15), 5000, 5050, 1),
        ("BBB", _t(9, 20), 5050, 5100, 1),
    ]
    out = build_sector_flux(rows, {"AAA": 100, "BBB": 50}, SECTOR)
    it = {s["symbol"]: s for s in out["stocks"]["IT"]}
    assert it["AAA"]["change"] == [1.0, 1.0, 2.0, 3.0]        # the paise point never shows
    assert it["BBB"]["prev_close"] == 5000 and it["BBB"]["change"] == [1.0, 2.0, 2.0, 2.0]
    assert max(abs(v) for s in out["sectors"] for v in s["series"]) < 10


def test_live_snapshot_continues_the_series_and_keeps_membership():
    from app.engine.sector_flux import live_snapshot

    bases = {"AAA": 100.0, "BBB": 50.0, "CCC": 10.0}
    last = {"AAA": (101.0, 1.0), "BBB": (50.5, 1.0), "CCC": (10.0, 0.0)}
    # AAA and CCC have fresh quotes; BBB has none and keeps its last reading;
    # ZZZ is not tracked; a mis-scaled CCC quote is ignored and CCC keeps its last one
    snap = live_snapshot({"AAA": 103.0, "CCC": 1000.0, "ZZZ": 5.0}, bases, SECTOR, last)
    assert snap["stocks"]["AAA"] == {"ltp": 103.0, "change": 3.0}
    assert snap["stocks"]["BBB"] == {"ltp": 50.5, "change": 1.0}
    assert snap["stocks"]["CCC"] == {"ltp": 10.0, "change": 0.0}
    assert "ZZZ" not in snap["stocks"]
    assert snap["sectors"]["IT"] == {"change": 2.0, "advancing": 2, "declining": 0, "count": 2}
    assert snap["sectors"]["BANK"]["count"] == 1
