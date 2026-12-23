"""OI Analytics dashboard maths (`app.engine.oi_dashboard`): totals, build-up,
PCR, strike range and expiry choices. Mirrors the rules the page used to run in
the browser (`lib/oiAnalyticsTransform.js`)."""
from __future__ import annotations

from datetime import date, time

from app.engine.oi_dashboard import build_dashboard, expiry_options


def _b(hhmm: str) -> str:
    return f"2026-12-08T{hhmm}:00+05:30"


def _sum(hhmm, expiry, call, put, spot=25590.0, atm=25600.0):
    return {"bucket": _b(hhmm), "expiry": expiry, "spot": spot, "atm_strike": atm,
            "total_call_oi": call, "total_put_oi": put, "max_pain": 25500}


def _k(hhmm, expiry, strike, call, put, cchg=0, pchg=0):
    return {"bucket": _b(hhmm), "expiry": expiry, "strike": strike,
            "call_oi": call, "put_oi": put, "call_oi_change": cchg, "put_oi_change": pchg}


def _chain(hhmm, expiry="08DEC2026", scale=1.0):
    # strike: (call, put, call_chg, put_chg)
    rows = {
        25500: (100, 400, -20, 150),
        25550: (200, 300, 50, -30),
        25600: (300, 200, 120, 40),
        25650: (500, 100, 80, -10),
    }
    return [_k(hhmm, expiry, k, c * scale, p * scale, cc * scale, pc * scale)
            for k, (c, p, cc, pc) in rows.items()]


def test_totals_buildup_and_pcr_at_window_end():
    summary = [_sum("09:15", "08DEC2026", 1000, 900), _sum("09:18", "08DEC2026", 1100, 1000)]
    strikes = _chain("09:15", scale=0.5) + _chain("09:18")
    d = build_dashboard("NIFTY 50", summary, strikes)

    assert d["has_data"] and d["baseline_known"]
    assert d["end_time"] == "09:18"
    put, call = d["flow"]["put"], d["flow"]["call"]
    # call: oi 1100, changes -20 +50 +120 +80 -> net 230, buildup 250, unwinding 20
    assert call["current"] == 1100 and call["net"] == 230
    assert call["buildup"] == 250 and call["unwinding"] == 20
    assert call["prev"] == 870
    assert call["buildup_pct"] == round(250 / 870 * 100, 2)
    assert call["unwinding_pct"] == round(20 / 870 * 100, 2)
    # put: oi 1000, changes +150 -30 +40 -10 -> net 150, buildup 190, unwinding 40
    assert put["current"] == 1000 and put["net"] == 150 and put["prev"] == 850
    t = d["totals"]
    assert t["pcr"] == round(1000 / 1100, 2)
    assert t["prev_pcr"] == round(850 / 870, 2)
    assert t["pcr_change"] == round(t["pcr"] - t["prev_pcr"], 2)
    assert t["total_oi"] == 2100 and t["call_pct"] == round(1100 / 2100 * 100, 1)
    n = d["net"]
    assert n["total"] == 380 and n["total_pct"] == round(380 / 1720 * 100, 2)
    assert n["put_share_pct"] == round(150 / 380 * 100, 2)
    assert n["call_share_pct"] == round(230 / 380 * 100, 2)


def test_window_end_follows_to_time():
    summary = [_sum("09:15", "08DEC2026", 500, 450), _sum("09:18", "08DEC2026", 1100, 1000)]
    strikes = _chain("09:15", scale=0.5) + _chain("09:18")
    d = build_dashboard("NIFTY 50", summary, strikes, to_time=time(9, 16))
    assert d["end_time"] == "09:15"
    assert d["flow"]["call"]["current"] == 550


def test_multi_expiry_rows_are_summed():
    summary = [_sum("09:18", "08DEC2026", 1100, 1000), _sum("09:18", "15DEC2026", 1100, 1000)]
    strikes = _chain("09:18") + _chain("09:18", expiry="15DEC2026")
    d = build_dashboard("NIFTY 50", summary, strikes)
    assert d["flow"]["call"]["current"] == 2200
    assert d["flow"]["call"]["net"] == 460
    assert {s["strike"]: s["call_oi"] for s in d["strikes"]}[25650] == 1000


def test_baseline_recovered_from_earlier_bucket():
    # End bucket stored with no baseline (all-zero changes): prev = oi - chg of 09:15.
    summary = [_sum("09:15", "08DEC2026", 1100, 1000), _sum("09:18", "08DEC2026", 1200, 1000)]
    early = _chain("09:15")
    late = [{**r, "bucket": _b("09:18"), "call_oi_change": 0, "put_oi_change": 0} for r in _chain("09:15")]
    late[3]["call_oi"] += 100  # 25650 call +100 since 09:15
    d = build_dashboard("NIFTY 50", summary, early + late)
    assert d["baseline_known"]
    assert d["flow"]["call"]["net"] == 330  # 230 vs prev close + 100 more
    assert d["flow"]["call"]["prev"] == 870


def test_no_baseline_reports_prev_as_unknown():
    summary = [_sum("09:18", "08DEC2026", 1100, 1000)]
    strikes = [{**r, "call_oi_change": 0, "put_oi_change": 0} for r in _chain("09:18")]
    d = build_dashboard("NIFTY 50", summary, strikes)
    assert d["baseline_known"] is False
    assert d["flow"]["call"]["prev"] == 0 and d["flow"]["call"]["net_pct"] == 0.0
    assert d["totals"]["prev_pcr"] is None and d["totals"]["pcr_change"] is None


def test_strike_count_limits_chart_and_totals():
    summary = [_sum("09:18", "08DEC2026", 1100, 1000)]
    d = build_dashboard("NIFTY 50", summary, _chain("09:18"), strike_count=1)
    assert [s["strike"] for s in d["strikes"]] == [25550, 25600, 25650]
    assert d["atm_strike"] == 25600
    assert d["flow"]["call"]["current"] == 1000  # 200 + 300 + 500
    assert d["totals"]["max_pain"] in (25550, 25600, 25650)


def test_side_with_falling_oi_adds_nothing_to_the_split():
    summary = [_sum("09:18", "08DEC2026", 1100, 1000)]
    strikes = [{**r, "put_oi_change": -abs(r["put_oi_change"])} for r in _chain("09:18")]
    d = build_dashboard("NIFTY 50", summary, strikes)
    assert d["flow"]["put"]["net"] < 0
    assert d["net"]["put_share_pct"] == 0.0 and d["net"]["call_share_pct"] == 100.0


def test_empty_history_has_no_data():
    assert build_dashboard("NIFTY 50", [], []) == {"index": "NIFTY 50", "has_data": False}


def test_expiry_options_weekly_index_offers_three():
    exps = ["08DEC2026", "15DEC2026", "22DEC2026", "29DEC2026", "05JAN2027", "26JAN2027", "01DEC2026"]
    opts = expiry_options(exps, date(2026, 12, 2), stored={"08DEC2026"})
    assert [o["expiry"] for o in opts] == ["08DEC2026", "15DEC2026", "22DEC2026"]
    assert [o["type"] for o in opts] == ["Weekly", "Weekly", "Weekly"]
    assert [o["has_data"] for o in opts] == [True, False, False]
    assert opts[0]["label"] == "08 Dec 2026"


def test_expiry_options_monthly_index_offers_two_and_marks_monthly():
    opts = expiry_options(["29DEC2026", "25JAN2027", "23FEB2027"], date(2026, 12, 2))
    assert [o["expiry"] for o in opts] == ["29DEC2026", "25JAN2027"]
    assert all(o["type"] == "Monthly" for o in opts)


def test_expiry_options_flags_month_end_contract_of_weekly_index():
    opts = expiry_options(["22DEC2026", "29DEC2026", "05JAN2027", "26JAN2027"], date(2026, 12, 20))
    assert [o["type"] for o in opts] == ["Weekly", "Monthly", "Weekly"]


def test_interval_window_measures_change_between_start_and_end_buckets():
    # 10:00 -> 11:00 like Sensibull: change = OI@11:00 - OI@10:00 per strike.
    summary = [_sum("09:15", "08DEC2026", 500, 450), _sum("10:00", "08DEC2026", 550, 500),
               _sum("11:00", "08DEC2026", 1100, 1000)]
    strikes = _chain("09:15", scale=0.5) + _chain("10:00", scale=0.5) + _chain("11:00")
    d = build_dashboard("NIFTY 50", summary, strikes, to_time=time(11, 0), from_time=time(10, 0))

    assert d["baseline"] == "window" and d["start_time"] == "10:00" and d["end_time"] == "11:00"
    call, put = d["flow"]["call"], d["flow"]["put"]
    # every strike doubled from 10:00 to 11:00, so change = half the 11:00 OI
    assert call["prev"] == 550 and call["current"] == 1100 and call["net"] == 550
    assert call["buildup"] == 550 and call["unwinding"] == 0
    assert put["prev"] == 500 and put["net"] == 500
    # previous-day PCR still comes from the previous close, not 10:00
    assert d["totals"]["prev_pcr"] == round(850 / 870, 2)


def test_window_start_at_open_falls_back_to_previous_close():
    summary = [_sum("09:15", "08DEC2026", 1000, 900), _sum("09:18", "08DEC2026", 1100, 1000)]
    strikes = _chain("09:15", scale=0.5) + _chain("09:18")
    d = build_dashboard("NIFTY 50", summary, strikes, to_time=time(9, 18), from_time=time(9, 15))
    assert d["baseline"] == "prev_close" and d["start_time"] is None
    assert d["flow"]["call"]["net"] == 230


def test_window_ignores_strikes_missing_at_start_and_mixed_moves():
    summary = [_sum("09:15", "08DEC2026", 1, 1), _sum("10:00", "08DEC2026", 1, 1), _sum("10:30", "08DEC2026", 1, 1)]
    strikes = [
        _k("10:00", "08DEC2026", 25550, 200, 300), _k("10:00", "08DEC2026", 25600, 300, 200),
        _k("10:30", "08DEC2026", 25550, 150, 360), _k("10:30", "08DEC2026", 25600, 380, 200),
        _k("10:30", "08DEC2026", 25700, 999, 999),   # entered the range after 10:00
    ]
    d = build_dashboard("NIFTY 50", summary, strikes, to_time=time(10, 30), from_time=time(10, 0))
    call, put = d["flow"]["call"], d["flow"]["put"]
    assert call["buildup"] == 80 and call["unwinding"] == 50 and call["net"] == 30
    assert put["buildup"] == 60 and put["unwinding"] == 0
    assert call["prev"] == 1529 - 30  # current includes the new strike; its change is 0


def test_strike_rows_carry_window_change():
    summary = [_sum("09:15", "08DEC2026", 1, 1), _sum("10:00", "08DEC2026", 1, 1), _sum("10:30", "08DEC2026", 1, 1)]
    strikes = [
        _k("10:00", "08DEC2026", 25550, 200, 300), _k("10:30", "08DEC2026", 25550, 150, 360),
    ]
    d = build_dashboard("NIFTY 50", summary, strikes, to_time=time(10, 30), from_time=time(10, 0))
    row = d["strikes"][0]
    assert row["call_oi"] == 150 and row["call_chg"] == -50 and row["put_chg"] == 60


def test_open_baseline_measures_from_the_0915_reading():
    from app.engine.oi_dashboard import build_from_prepared, prepare_rows
    summary = [_sum("09:15", "08DEC2026", 1, 1), _sum("11:30", "08DEC2026", 1, 1)]
    strikes = [_k("09:15", "08DEC2026", 25850, 673000, 1669000), _k("11:30", "08DEC2026", 25850, 2650000, 3809000)]
    d = build_from_prepared("NIFTY 50", prepare_rows(summary, strikes), to_time=time(11, 30), open_baseline=True)
    assert d["baseline"] == "open" and d["start_time"] == "09:15"
    row = d["strikes"][0]
    assert row["put_chg"] == 3809000 - 1669000 and row["call_chg"] == 2650000 - 673000


def test_open_baseline_falls_back_when_the_day_started_late():
    from app.engine.oi_dashboard import build_from_prepared, prepare_rows
    summary = [_sum("09:45", "08DEC2026", 1, 1), _sum("11:30", "08DEC2026", 1, 1)]
    strikes = [_k("09:45", "08DEC2026", 25850, 1, 1), _k("11:30", "08DEC2026", 25850, 5, 5)]
    d = build_from_prepared("NIFTY 50", prepare_rows(summary, strikes), to_time=time(11, 30), open_baseline=True)
    assert d["baseline"] == "prev_close"


def test_candle_end_reads_the_next_bucket_like_sensibull():
    from app.engine.oi_dashboard import build_from_prepared, prepare_rows
    summary = [_sum(t, "08DEC2026", 1, 1) for t in ("09:15", "11:30", "11:33")]
    strikes = [_k("09:15", "08DEC2026", 25850, 673000, 1669000),
               _k("11:30", "08DEC2026", 25850, 2650000, 3809000),
               _k("11:33", "08DEC2026", 25850, 2673000, 3972000)]
    prep = prepare_rows(summary, strikes)
    d = build_from_prepared("NIFTY 50", prep, to_time=time(11, 30), open_baseline=True, candle_end=True)
    row = d["strikes"][0]
    assert d["end_time"] == "11:30" and row["put_oi"] == 3972000 and row["call_oi"] == 2673000
    assert row["put_chg"] == 3972000 - 1669000          # base = 09:15 open reading
    # live edge: no bucket after 11:33 -> 11:33 itself
    d2 = build_from_prepared("NIFTY 50", prep, to_time=time(11, 33), open_baseline=True, candle_end=True)
    assert d2["strikes"][0]["put_oi"] == 3972000
    # user window 11:30 -> 11:33: start reads the end of the 11:30 candle too
    d3 = build_from_prepared("NIFTY 50", prep, to_time=time(11, 33), from_time=time(11, 30), candle_end=True)
    assert d3["strikes"][0]["put_chg"] == 0


# --- Dec 2026 review ---------------------------------------------------------

def _days(rows_by_label, expiry="29DEC2026", base=None, spot=25510.0):
    """{label: {strike: (call, put)}} -> [ExpiryDay]"""
    from app.engine.oi_day import ExpiryDay, Reading
    day = ExpiryDay(expiry, {k: {"call_oi": c, "put_oi": p} for k, (c, p) in base.items()} if base else None)
    day.add([
        Reading(t, _b(t), spot[t] if isinstance(spot, dict) else spot, 0.0, sorted(m),
                [m[k][0] for k in sorted(m)], [m[k][1] for k in sorted(m)])
        for t, m in rows_by_label.items()
    ])
    return [day]


CHAIN = {25400.0: (100, 900), 25450.0: (200, 800), 25500.0: (300, 700), 25550.0: (400, 600), 25600.0: (900, 100)}


def _scaled(f):
    return {k: (c * f, p * f) for k, (c, p) in CHAIN.items()}


def test_previous_day_pcr_is_the_same_in_every_window():
    # Live page, 23 Dec 2026: 0.77 on "Full Day" but 0.79 on "Last 15 mins".
    from app.engine.oi_dashboard import build_from_prepared
    base = {k: (c, p * 2) for k, (c, p) in CHAIN.items()}
    days = _days({"09:15": _scaled(2), "12:00": _scaled(3), "15:40": _scaled(4)}, base=base)
    want = round(sum(p for _, p in base.values()) / sum(c for c, _ in base.values()), 2)
    for kw in ({}, {"from_time": time(12, 0)}, {"to_time": time(12, 0)}, {"to_time": time(9, 15)}):
        d = build_from_prepared("NIFTY 50", days, open_baseline=True, candle_end=True, **kw)
        assert d["totals"]["prev_pcr"] == want, kw


def test_previous_day_pcr_is_unknown_without_a_previous_close():
    from app.engine.oi_dashboard import build_from_prepared
    d = build_from_prepared("NIFTY 50", _days({"09:15": _scaled(2), "12:00": _scaled(3)}), open_baseline=True)
    assert d["baseline"] == "open" and d["totals"]["prev_pcr"] is None


def test_missing_spot_uses_the_last_known_one_for_atm():
    # A reading stored right after a restart has spot 0: ATM became the lowest
    # strike (16500 with NIFTY at 25,526) and "5 strikes" showed a single one.
    from app.engine.oi_dashboard import build_from_prepared
    days = _days({"15:21": CHAIN, "15:40": CHAIN}, spot={"15:21": 25510.0, "15:40": 0.0})
    d = build_from_prepared("NIFTY 50", days, strike_count=1)
    assert d["atm_strike"] == 25500 and d["spot"] == 25510.0
    assert [s["strike"] for s in d["strikes"]] == [25450, 25500, 25550]


def test_window_labels_are_the_times_the_user_picked():
    # OI "at 10:00" is read at the end of the 10:00 candle (the 10:03 bucket),
    # but the start label must stay 10:00, like the end label does.
    from app.engine.oi_dashboard import build_from_prepared
    days = _days({t: _scaled(i + 1) for i, t in enumerate(("09:15", "10:00", "10:03", "11:00", "11:03"))})
    d = build_from_prepared("NIFTY 50", days, from_time=time(10, 0), to_time=time(11, 0), candle_end=True)
    assert (d["start_time"], d["end_time"]) == ("10:00", "11:00")
    row = d["strikes"][0]
    assert row["call_oi"] == 500 and row["call_chg"] == 200      # 11:03 reading minus 10:03 reading


def test_live_chain_is_the_window_end_only_when_the_window_reaches_now():
    from app.engine.oi_dashboard import build_from_prepared
    from app.engine.oi_day import Reading
    days = _days({"09:15": CHAIN, "10:12": _scaled(2), "10:15": _scaled(3)})
    m = _scaled(5)
    live = {"29DEC2026": Reading("10:15", "2026-12-23T10:17:20+05:30", 25580.0, 0.0, sorted(m),
                                 [m[k][0] for k in sorted(m)], [m[k][1] for k in sorted(m)])}
    kw = dict(open_baseline=True, candle_end=True, live=live)
    now = build_from_prepared("NIFTY 50", days, to_time=time(10, 18), **kw)
    assert now["live"] and now["as_of"] == "2026-12-23T10:17:20+05:30" and now["end_time"] == "10:15"
    assert now["strikes"][0]["call_oi"] == 500 and now["strikes"][0]["call_chg"] == 400   # since 09:15
    assert now["spot"] == 25580.0 and now["atm_strike"] == 25600
    past = build_from_prepared("NIFTY 50", days, to_time=time(10, 12), **kw)
    assert not past["live"] and past["strikes"][0]["call_oi"] == 300
    # "last few minutes": the start is the stored reading of the same bucket
    last = build_from_prepared("NIFTY 50", days, from_time=time(10, 12), to_time=time(10, 15), **kw)
    assert last["strikes"][0]["call_chg"] == 200


def test_live_chain_older_than_a_stored_reading_is_ignored():
    from app.engine.oi_dashboard import build_from_prepared
    from app.engine.oi_day import Reading
    days = _days({"09:15": CHAIN, "10:18": _scaled(3)})
    live = {"29DEC2026": Reading("10:15", "x", 1.0, 0.0, [25400.0], [1.0], [1.0])}
    d = build_from_prepared("NIFTY 50", days, live=live)
    assert not d["live"] and d["end_time"] == "10:18"


def test_expiry_without_a_current_reading_is_left_out_of_the_sum():
    # An expiry fetched once in the morning must not be added to 15:40 totals.
    from app.engine.oi_dashboard import build_from_prepared
    near = _days({"09:15": CHAIN, "10:21": _scaled(2), "15:36": _scaled(3)})
    far = _days({"10:21": _scaled(10)}, expiry="05JAN2027")
    d = build_from_prepared("NIFTY 50", near + far)
    assert d["expiries_used"] == ["29DEC2026"] and d["strikes"][0]["call_oi"] == 300
    both = build_from_prepared("NIFTY 50", near + far, to_time=time(10, 21))
    assert both["expiries_used"] == ["29DEC2026", "05JAN2027"] and both["strikes"][0]["call_oi"] == 1200


def test_window_ending_before_the_first_reading_has_no_data():
    # It used to show the newest reading of the day instead.
    from app.engine.oi_dashboard import build_from_prepared
    days = _days({"10:00": CHAIN, "15:36": _scaled(2)})
    assert build_from_prepared("NIFTY 50", days, to_time=time(9, 30))["has_data"] is False


def test_fast_max_pain_matches_the_definition():
    import random
    from app.engine.oi_dashboard import _max_pain
    rnd = random.Random(3)
    for _ in range(200):
        ks = sorted(rnd.sample(range(24000, 27000, 50), rnd.randint(1, 40)))
        oi = {float(k): (float(rnd.randint(0, 500)), float(rnd.randint(0, 500))) for k in ks}
        ks = sorted(oi)
        pain = {e: sum((e - k) * oi[k][0] for k in ks if k < e) + sum((k - e) * oi[k][1] for k in ks if k > e) for e in ks}
        assert pain[_max_pain(ks, oi)] == min(pain.values())
