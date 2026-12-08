"""The prefix-sum max_pain must pick the same strike as the original O(n^2) loop."""
import random

from app.engine.oi_analytics import StrikeRow, max_pain


def _brute(strikes):
    best_k, best_pain = strikes[0].strike, None
    for e in (s.strike for s in strikes):
        pain = 0.0
        for s in strikes:
            if e > s.strike:
                pain += (e - s.strike) * s.call_oi
            if e < s.strike:
                pain += (s.strike - e) * s.put_oi
        if best_pain is None or pain < best_pain:
            best_pain, best_k = pain, e
    return best_k


def _row(k, c, p):
    return StrikeRow(strike=k, call_oi=c, put_oi=p)


def test_matches_brute_force_on_random_chains():
    rng = random.Random(7)
    for _ in range(300):
        n = rng.randint(1, 300)
        base = rng.choice([500, 24000, 52000, 80000])
        step = rng.choice([0.5, 50, 100])
        strikes = [
            _row(base + i * step, float(rng.randint(0, 5_000_000)), float(rng.randint(0, 5_000_000)))
            for i in range(n)
        ]
        rng.shuffle(strikes)  # callers may pass unsorted chains
        assert max_pain(strikes) == _brute(strikes)


def test_ties_and_edges():
    assert max_pain([]) == 0.0
    assert max_pain([_row(100, 0, 0)]) == 100
    flat = [_row(k, 0, 0) for k in (300, 100, 200)]
    assert max_pain(flat) == _brute(flat) == 300  # all zero: first candidate wins
