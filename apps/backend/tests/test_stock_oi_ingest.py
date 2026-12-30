"""Ingestion: OI stays in shares, incomplete sweeps are dropped, jumps are held."""
from datetime import datetime

from app.services.stock_oi_ingest import aggregate_quotes, bucket_of, complete_only, screen_jumps

META = {
    "1": {"symbol": "TCS", "strike": 2500.0, "type": "CE", "lot": 175},
    "2": {"symbol": "TCS", "strike": 2500.0, "type": "PE", "lot": 175},
    "3": {"symbol": "TCS", "strike": 2600.0, "type": "CE", "lot": 175},
}


def test_oi_is_raw_shares_not_lot_times_premium():
    q = [
        {"symbolToken": "1", "opnInterest": 700000, "ltp": 40.0},
        {"symbolToken": "2", "opnInterest": 525000, "ltp": 30.0},
        {"symbolToken": "3", "opnInterest": 350000, "ltp": 12.0},
        {"symbolToken": "3", "opnInterest": 350000, "ltp": 12.0},  # duplicate quote
    ]
    r = aggregate_quotes(META, q)["TCS"]
    assert r["call_oi"] == 1_050_000 and r["put_oi"] == 525_000     # shares, dup counted once
    assert r["call_val"] == 700000 * 40 + 350000 * 12               # ₹ premium, NO lot multiply
    assert r["strikes"]["2500"] == [700000, 525000, 40.0, 30.0]
    assert (r["expected"], r["received"]) == (3, 3)


def test_contracts_unit_multiplies_by_lot_once():
    r = aggregate_quotes(META, [{"symbolToken": "1", "opnInterest": 4000, "ltp": 1}], "contracts")["TCS"]
    assert r["call_oi"] == 4000 * 175


def test_incomplete_symbol_is_dropped_not_saved_low():
    agg = aggregate_quotes(META, [{"symbolToken": "1", "opnInterest": 10, "ltp": 1}])
    kept, dropped = complete_only(agg, 0.98)
    assert kept == {} and dropped == ["TCS"]


def test_jump_is_held_until_confirmed():
    last, pending = {"TCS": 1000.0}, {}
    acc, flagged = screen_jumps({"TCS": {"call_oi": 2000, "put_oi": 0}}, last, pending, 25)
    assert acc == {} and flagged == ["TCS"]
    acc, flagged = screen_jumps({"TCS": {"call_oi": 2050, "put_oi": 0}}, last, pending, 25)
    assert "TCS" in acc and not flagged


def test_bucket_grid_anchored_at_open_and_capped_at_close():
    f = lambda h, m: bucket_of(datetime(2026, 12, 3, h, m, 40), 3).strftime("%H:%M")
    assert f(9, 15) == "09:15" and f(9, 17) == "09:15" and f(9, 18) == "09:18"
    assert f(15, 5) == "15:03" and f(15, 32) == "15:30" and f(15, 52) == "15:45"
