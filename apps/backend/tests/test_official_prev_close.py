"""Sanity gate for the official previous-day OI baseline (Dec 2026)."""
from app.engine.oi_prev_close import closing_bucket, official_prev_close_usable


def _chain(vals):
    return {float(k): {"call_oi": c, "put_oi": p} for k, (c, p) in vals.items()}


def test_rejects_empty_and_mostly_zero():
    assert not official_prev_close_usable({})
    # BFO answers AB1012 for every contract -> all zeros
    assert not official_prev_close_usable(_chain({100: (0, 0), 200: (0, 0), 300: (5, 0)}))


def test_accepts_close_to_stored():
    official = _chain({100: (1_272_000, 500), 200: (900, 2_000_000)})
    stored = _chain({100: (1_296_000, 520), 200: (950, 2_050_000)})
    assert official_prev_close_usable(official, stored)


def test_rejects_far_from_stored():
    official = _chain({100: (100, 100), 200: (100, 100)})
    stored = _chain({100: (1_000, 1_000), 200: (1_000, 1_000)})
    assert not official_prev_close_usable(official, stored)


def test_no_stored_only_checks_coverage():
    assert official_prev_close_usable(_chain({100: (10, 0), 200: (0, 10)}))


def test_partial_stored_close_does_not_reject_the_official_one():
    """22 Dec 2026: our BANK NIFTY close held 151 of 229 strikes, so the right one looked "too far off"."""
    official = _chain({k: (1_000, 2_000) for k in range(100, 330)})
    stored = _chain({k: (1_010, 1_990 if k % 2 else 0) for k in range(100, 250)})
    assert official_prev_close_usable(official, stored)
    assert not official_prev_close_usable(_chain({k: (100, 2_000) for k in range(100, 330)}), stored)


def test_closing_bucket_skips_a_half_filled_last_one():
    assert closing_bucket([("15:40", 151), ("15:39", 229), ("15:36", 229)]) == "15:39"
    assert closing_bucket([("15:40", 229), ("15:36", 228)]) == "15:40"
    assert closing_bucket([("15:40", 220), ("15:36", 229)]) == "15:40"   # a few strikes short is still the close
    assert closing_bucket([]) is None
