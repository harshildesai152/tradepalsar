"""Index OI changes are re-measured against the previous session's stored close."""
from app.engine.oi_prev_close import base_totals, rebase_history, rebase_strikes

BASE = {25700.0: {"call_oi": 100.0, "put_oi": 200.0}, 25750.0: {"call_oi": 300.0, "put_oi": 50.0},
        25850.0: {"call_oi": 10.0, "put_oi": 10.0}}


def test_strike_rules():
    rows = [
        {"strike": 25750.0, "call_oi": 400.0, "put_oi": 40.0},   # in base
        {"strike": 25800.0, "call_oi": 70.0, "put_oi": 60.0},    # inside range, missing: unknown
        {"strike": 26000.0, "call_oi": 5.0, "put_oi": 0.0},      # listed today: prev 0
    ]
    rebase_strikes(rows, BASE)
    assert (rows[0]["call_oi_change"], rows[0]["put_oi_change"]) == (100.0, -10.0)
    assert (rows[1]["call_oi_change"], rows[1]["put_oi_change"]) == (0.0, 0.0)
    assert (rows[2]["call_oi_change"], rows[2]["put_oi_change"]) == (5.0, 0.0)


def test_history_prev_total_is_yesterdays_total_and_idempotent():
    b = "2026-12-04T11:27:00+05:30"
    strikes = [
        {"bucket": b, "expiry": "08DEC2026", "strike": k, "call_oi": v["call_oi"] * 2, "put_oi": v["put_oi"] * 3,
         "call_oi_change": 1.0, "put_oi_change": 1.0}  # wrong stored (WS-%) changes
        for k, v in BASE.items()
    ]
    summary = [{"bucket": b, "expiry": "08DEC2026", "total_call_oi": 820.0, "total_put_oi": 780.0,
                "total_call_oi_change": 2.0, "total_put_oi_change": -1.0}]
    for _ in range(2):  # running twice gives the same answer
        rebase_history(summary, strikes, {"08DEC2026": BASE})
        prev_call = summary[0]["total_call_oi"] - summary[0]["total_call_oi_change"]
        prev_put = summary[0]["total_put_oi"] - summary[0]["total_put_oi_change"]
        assert (prev_call, prev_put) == base_totals(BASE) == (410.0, 260.0)


def test_summary_without_strikes_uses_base_total():
    s = [{"bucket": "x", "expiry": "E", "total_call_oi": 500.0, "total_put_oi": 300.0}]
    rebase_history(s, [], {"E": BASE})
    assert (s[0]["total_call_oi_change"], s[0]["total_put_oi_change"]) == (90.0, 40.0)


def test_expiry_without_baseline_is_left_as_stored():
    s = [{"bucket": "x", "expiry": "OTHER", "total_call_oi": 5.0, "total_put_oi": 5.0,
          "total_call_oi_change": 1.0, "total_put_oi_change": 2.0}]
    rebase_history(s, [], {"E": BASE})
    assert s[0]["total_call_oi_change"] == 1.0 and s[0]["total_put_oi_change"] == 2.0
