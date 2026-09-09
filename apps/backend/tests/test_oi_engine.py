"""Verify OI buildup classification and sector aggregation."""
from app.engine.oi_engine import (
    Buildup,
    aggregate_sector_oi,
    build_stock_oi,
    classify_buildup,
)


class TestClassify:
    def test_long_buildup(self):
        # price up + OI up
        assert classify_buildup(5.0, 1000) is Buildup.LONG_BUILDUP

    def test_short_buildup(self):
        # price down + OI up
        assert classify_buildup(-5.0, 1000) is Buildup.SHORT_BUILDUP

    def test_short_covering(self):
        # price up + OI down
        assert classify_buildup(5.0, -1000) is Buildup.SHORT_COVERING

    def test_long_unwinding(self):
        # price down + OI down
        assert classify_buildup(-5.0, -1000) is Buildup.LONG_UNWINDING

    def test_flat_price_is_neutral(self):
        assert classify_buildup(0.0, 1000) is Buildup.NEUTRAL

    def test_flat_oi_is_neutral(self):
        assert classify_buildup(5.0, 0.0) is Buildup.NEUTRAL


class TestBuildStockOI:
    def test_with_baseline(self):
        s = build_stock_oi("RELIANCE", "ENERGY", ltp=1310, price_change=10,
                           price_change_pct=0.77, oi=4_600_000, prev_oi=4_500_000)
        assert s.oi_change == 100_000
        assert round(s.oi_change_pct, 2) == 2.22
        assert s.buildup is Buildup.LONG_BUILDUP

    def test_no_baseline_is_neutral(self):
        # Without prior-day OI, we must not infer a buildup.
        s = build_stock_oi("X", "IT", ltp=100, price_change=5, price_change_pct=5,
                           oi=1000, prev_oi=0)
        assert s.buildup is Buildup.NEUTRAL
        assert s.oi_change == 0


class TestAggregate:
    def test_sector_rollup(self):
        stocks = [
            build_stock_oi("A", "IT", 100, 5, 5, 1100, 1000),    # long buildup (bull)
            build_stock_oi("B", "IT", 100, -5, -5, 1100, 1000),  # short buildup (bear)
            build_stock_oi("C", "IT", 100, 5, 5, 1100, 1000),    # long buildup (bull)
        ]
        agg = aggregate_sector_oi("IT", stocks)
        assert agg.sector == "IT"
        assert agg.stock_count == 3
        assert agg.bullish_count == 2
        assert agg.bearish_count == 1
        assert agg.dominant_buildup is Buildup.LONG_BUILDUP
        assert agg.total_oi == 3300
        assert agg.total_oi_change == 300

    def test_empty_sector(self):
        agg = aggregate_sector_oi("EMPTY", [])
        assert agg.stock_count == 0
        assert agg.dominant_buildup is Buildup.NEUTRAL
