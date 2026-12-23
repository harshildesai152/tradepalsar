"""`ExpiryDay`: compact day of OI readings, and the check for half-filled chains."""
from __future__ import annotations

from datetime import date

from app.engine.oi_day import MAX_PARTIAL_RUN, ExpiryDay, Reading, missing_share, pick_session

KS = [25400.0, 25450.0, 25500.0, 25550.0, 25600.0]


def _r(label, call, put, strikes=KS, **kw):
    return Reading(label, f"2026-12-23T{label}:00+05:30", 25500.0, 25500.0, strikes, call, put, **kw)


FULL = [100, 200, 300, 400, 500], [500, 400, 300, 200, 100]


def test_missing_share_counts_absent_strikes_and_empty_sides():
    ref = _r("09:15", *FULL).oi()                                          # 3000 in total
    assert missing_share(_r("09:18", *FULL), ref) == 0
    assert missing_share(_r("09:18", [100, 200, 300, 400, 0], FULL[1]), ref) == 500 / 3000
    assert missing_share(_r("09:18", [100, 200], [500, 400], strikes=KS[:2]), ref) == 1800 / 3000


def test_half_filled_reading_after_a_restart_is_skipped():
    day = ExpiryDay("29DEC2026")
    day.add([_r("13:42", *FULL), _r("13:45", [0, 0, 310, 0, 0], [0, 0, 305, 0, 0]), _r("13:48", *FULL)])
    assert [r.label for r in day.usable()] == ["13:42", "13:48"]
    assert day.readings["13:45"].partial


def test_first_reading_is_judged_by_the_previous_close():
    base = {k: {"call_oi": c, "put_oi": p} for k, c, p in zip(KS, *FULL)}
    day = ExpiryDay("29DEC2026", base)
    day.add([_r("09:15", [0, 0, 300, 400, 0], [0, 0, 300, 0, 0]), _r("09:18", *FULL)])
    assert [r.label for r in day.usable()] == ["09:18"]
    # Without any reference the reading is taken as it is.
    free = ExpiryDay("29DEC2026")
    free.add([_r("09:15", [0, 0, 300, 400, 0], [0, 0, 300, 0, 0])])
    assert [r.label for r in free.usable()] == ["09:15"]


def test_normal_moves_and_new_strikes_are_not_partial():
    day = ExpiryDay("29DEC2026")
    day.add([
        _r("10:00", *FULL),
        _r("10:03", [1, 90, 700, 380, 510], [450, 420, 290, 10, 120]),                        # large but real moves
        _r("10:06", [1, 90, 700, 380, 510, 50], [450, 420, 290, 10, 120, 0], strikes=KS + [25650.0]),
    ])
    assert len(day.usable()) == 3


def test_oi_that_stays_away_is_accepted_after_a_few_readings():
    day = ExpiryDay("29DEC2026")
    gone = [100, 200, 300, 400, 0], FULL[1]
    day.add([_r("10:00", *FULL)] + [_r(f"10:{3 * i:02d}", *gone) for i in range(1, MAX_PARTIAL_RUN + 3)])
    assert [r.label for r in day.usable()] == ["10:00", "10:12", "10:15"]


def test_empty_reading_is_never_used():
    day = ExpiryDay("29DEC2026")
    day.add([_r("10:00", [0] * 5, [0] * 5)])
    assert day.usable() == [] and day.last_known_oi() is None


def test_add_replaces_a_rewritten_bucket_and_versions_only_real_changes():
    day = ExpiryDay("29DEC2026")
    assert day.add([_r("15:36", *FULL), _r("15:40", [0, 0, 310, 0, 0], [0, 0, 305, 0, 0])])
    v = day.version
    assert not day.add([_r("15:36", *FULL)]) and day.version == v      # same content
    assert day.add([_r("15:40", *FULL)]) and day.version == v + 1      # final chain replaces the partial one
    assert [r.label for r in day.usable()] == ["15:36", "15:40"]


def test_late_previous_close_rechecks_the_day():
    day = ExpiryDay("29DEC2026")
    day.add([_r("09:15", [0, 0, 300, 400, 0], [0, 0, 300, 0, 0]), _r("09:18", *FULL)])
    assert len(day.usable()) == 2
    day.set_base({k: {"call_oi": c, "put_oi": p} for k, c, p in zip(KS, *FULL)})
    assert [r.label for r in day.usable()] == ["09:18"]


def _stored(*rows):
    return [{"trade_date": date(2026, 12, d), "expiry": e, "buckets": n, "distinct": k} for d, e, n, k in rows]


def test_pick_session():
    fri, thu, wed = date(2026, 12, 25), date(2026, 12, 24), date(2026, 12, 23)
    normal = _stored((24, "24DEC2026", 120, 119), (24, "31DEC2026", 3, 3), (23, "24DEC2026", 128, 127))
    assert pick_session(normal, thu) == (thu, {"24DEC2026", "31DEC2026"}, False)
    assert pick_session(normal, fri) == (thu, {"24DEC2026", "31DEC2026"}, False)              # nothing for today yet
    # today's first readings count at once; a day that never moves is a holiday
    assert pick_session(normal + _stored((25, "31DEC2026", 2, 1)), fri)[0] == fri
    assert pick_session(normal + _stored((25, "31DEC2026", 4, 1)), fri) == (thu, {"24DEC2026", "31DEC2026"}, True)
    assert pick_session(normal + _stored((25, "31DEC2026", 128, 1)), date(2026, 12, 27))[0] == thu
    # a day with only a few readings (server off) does not replace the last full one
    assert pick_session(_stored((24, "31DEC2026", 6, 6), (23, "24DEC2026", 128, 127)), fri)[0] == wed
    assert pick_session(_stored((24, "31DEC2026", 6, 6)), fri)[0] == thu
    assert pick_session(_stored((25, "31DEC2026", 9, 1)), fri) == (fri, {"31DEC2026"}, False)  # nothing else to show
    assert pick_session([], fri) == (None, set(), False)
