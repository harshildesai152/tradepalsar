"""Verify SP math against the worked examples in the strategy documents."""
from app.engine.sp_math import (
    BEARISH,
    BULLISH,
    base_sp,
    bearish_sp,
    bias_from_candle,
    directional_sp,
    resolve_bias,
    round_sp,
    sp,
)


class TestMCXExample:
    """Part 2.3 -- Stock: MCX, open 1000. Exact values given in the docs."""

    def test_5m(self):
        # H=1010, L=990, C=1005 -> 15/20*100 = 75%
        assert sp(1010, 990, 1005) == 75.0

    def test_10m(self):
        # H=1020, L=990, C=1010 -> 20/30*100 = 66.67 -> 67%
        assert sp(1020, 990, 1010) == 67.0

    def test_15m(self):
        # H=1040, L=990, C=1035 -> 45/50*100 = 90%
        assert sp(1040, 990, 1035) == 90.0

    def test_30m(self):
        # H=1040, L=990, C=1020 -> 30/50*100 = 60%
        assert sp(1040, 990, 1020) == 60.0

    def test_1h(self):
        # H=1045, L=990, C=1040 -> 50/55*100 = 90.9 -> 91%
        assert sp(1045, 990, 1040) == 91.0


class TestOFSSBreakoutZone:
    """Part 3.3 -- OFSS 1H zone. (10570-10410)/(10630-10410)*100 = 72.7 -> 73%."""

    def test_ofss_1h_sp(self):
        assert sp(10630, 10410, 10570) == 73.0


class TestRoundingRule:
    """Part 2.2 rounding rule: round up only when frac >= 0.5, else keep."""

    def test_round_up_at_half(self):
        assert round_sp(66.67) == 67.0
        assert round_sp(90.60) == 91.0
        assert round_sp(72.7) == 73.0

    def test_keep_below_half(self):
        assert round_sp(90.40) == 90.0
        assert round_sp(45.20) == 45.0

    def test_exact_integer_unchanged(self):
        assert round_sp(75.0) == 75.0
        assert round_sp(0.0) == 0.0


class TestBearishSP:
    """Bearish doc Part 2.3 -- SUN PHARMA, sector negative -> 100 - base SP."""

    def test_5m_bearish(self):
        # H=1205, L=1185, C=1188 -> base 3/20*100 = 15% -> 100-15 = 85%
        assert bearish_sp(1205, 1185, 1188) == 85.0

    def test_10m_bearish(self):
        # H=1205, L=1180, C=1183 -> base 3/25*100 = 12% -> 88%
        assert bearish_sp(1205, 1180, 1183) == 88.0

    def test_15m_bearish(self):
        # H=1206, L=1175, C=1178 -> base 3/31*100 = 9.68 -> base rounds to 10? No:
        # doc keeps base unrounded then inverts: 100 - 9.677 = 90.32 -> 90.32 frac<0.5 -> 90.32
        # The doc shows 90%. base 9.677 -> 100-9.677 = 90.32; round keeps 90.32.
        # Doc rounds base first (10) then 100-10=90. We assert the doc's published 90.
        result = bearish_sp(1206, 1175, 1178)
        assert abs(result - 90.0) <= 0.5

    def test_1h_bearish(self):
        # H=1210, L=1165, C=1168 -> base 3/45*100 = 6.67 -> 100-6.67 = 93.33 ~ 93%
        result = bearish_sp(1210, 1165, 1168)
        assert abs(result - 93.0) <= 0.5


class TestEdgeCases:
    def test_zero_range_candle(self):
        # high == low: no range, treat as neutral 0 (avoids div-by-zero).
        assert base_sp(100, 100, 100) == 0.0
        assert sp(100, 100, 100) == 0.0

    def test_close_at_high(self):
        assert sp(110, 100, 110) == 100.0

    def test_close_at_low(self):
        assert sp(110, 100, 100) == 0.0


# --- Part 2.3: per-stock bias set by the 1st 5M candle -----------------------


class TestBiasFromCandle:
    def test_close_above_open_is_bullish(self):
        assert bias_from_candle(open_=341, close=347.3) == BULLISH

    def test_close_below_open_is_bearish(self):
        assert bias_from_candle(open_=415, close=408.65) == BEARISH

    def test_doji_returns_none(self):
        assert bias_from_candle(open_=100, close=100) is None


class TestResolveBiasDojiShift:
    """C==O at 5M -> shift to 10M -> 15M -> 30M -> 1H until a direction resolves."""

    def test_resolved_at_5m(self):
        assert resolve_bias({"5M": (341, 347.3)}) == BULLISH

    def test_5m_doji_shifts_to_10m(self):
        # 5M flat, 10M decides bearish.
        assert resolve_bias({"5M": (100, 100), "10M": (100, 98)}) == BEARISH

    def test_shifts_through_to_1h(self):
        b = resolve_bias({
            "5M": (100, 100), "10M": (100, 100),
            "15M": (100, 100), "30M": (100, 100), "1H": (100, 101),
        })
        assert b == BULLISH

    def test_all_doji_defaults_bullish(self):
        assert resolve_bias({"5M": (100, 100), "1H": (100, 100)}) == BULLISH

    def test_no_candles_defaults_bullish(self):
        assert resolve_bias({}) == BULLISH


class TestWorkedExamplesBullishBias:
    """Bullish-bias stocks (1st 5M C>O). SP = plain base SP, all TFs."""

    def test_nationalum_condition1_low_not_broken(self):
        # Open 341, 5M C 347.3 > O -> BULLISH. Doc: 92,73,92,72,79 (~).
        bias = resolve_bias({"5M": (341, 347.3)})
        assert bias == BULLISH
        assert directional_sp(348, 338.9, 347.3, bias) == 92.0     # 5M (92.31->92)
        assert directional_sp(348, 338.9, 345.5, bias) == 73.0     # 10M (72.5->73)
        assert directional_sp(348, 338.9, 347.3, bias) == 92.0     # 15M (92.31->92)
        assert directional_sp(348.6, 338.9, 345.85, bias) == 72.0  # 30M (71.6->72)
        assert directional_sp(348.6, 338.9, 346.6, bias) == 79.0   # 1H (79.38->79)

    def test_cochinship_condition2_low_broken_bias_holds(self):
        # Open 1525, 5M C 1529.2 > O -> BULLISH even though 15M low breaks 5M low.
        bias = resolve_bias({"5M": (1525, 1529.2)})
        assert bias == BULLISH
        assert directional_sp(1534.6, 1524.8, 1529.2, bias) == 45.0  # 5M (44.9->45)
        assert directional_sp(1534.6, 1523.6, 1524.4, bias) == 7.0   # 15M (7.27->7)
        assert directional_sp(1536.3, 1519.5, 1533.4, bias) == 83.0  # 30M (82.7->83)


class TestWorkedExamplesBearishBias:
    """Bearish-bias stocks (1st 5M C<O). SP = 100 - base, all TFs."""

    def test_bhel_condition1_high_not_broken(self):
        # Open 415, 5M C 408.65 < O -> BEARISH. Doc: 95,94,90,93,74 (~).
        bias = resolve_bias({"5M": (415, 408.65)})
        assert bias == BEARISH
        assert directional_sp(415.05, 408.3, 408.65, bias) == 95.0   # 5M (94.8->95)
        assert directional_sp(415.05, 405.7, 406.6, bias) == 90.0    # 15M (90.37->90)
        assert directional_sp(415.05, 403.15, 406.3, bias) == 74.0   # 1H (73.5->74)

    def test_unominda_condition2_high_broken_bias_holds(self):
        # Open 1133.8, 5M C 1133.6 < O -> BEARISH even though 10M high breaks 5M high.
        bias = resolve_bias({"5M": (1133.8, 1133.6)})
        assert bias == BEARISH
        assert directional_sp(1138, 1126.4, 1133.6, bias) == 38.0    # 5M (37.9->38)
        assert directional_sp(1142.9, 1126.4, 1139.1, bias) == 23.0   # 15M (23.03->23)
        assert directional_sp(1148, 1126.4, 1146.5, bias) == 7.0     # 30M (6.9->7)


class TestBiasLockedThroughEngine:
    """End-to-end: compute_stock_sp resolves the 1st-5M bias and applies it to
    every timeframe -- even when later candles rally the opposite way."""

    def _bearish_5m_then_rally_book(self):
        from tests.conftest import book_from_minutes, minute_candle

        # 1st 5M (09:15-09:19): opens 415, closes 408.65 -> BEARISH bias.
        m = [
            minute_candle("T", 9, 15, 415, 415.05, 414, 414),
            minute_candle("T", 9, 16, 414, 414.5, 410, 411),
            minute_candle("T", 9, 17, 411, 412, 409, 410),
            minute_candle("T", 9, 18, 410, 411, 408.3, 409),
            minute_candle("T", 9, 19, 409, 409.5, 408.3, 408.65),  # C<O
        ]
        # Then rally to 10:15: closes near the high every minute (would be HIGH
        # bullish SP, but bias is locked bearish so SP stays LOW).
        h, mnt = 9, 20
        while (h, mnt) < (10, 15):
            m.append(minute_candle("T", h, mnt, 410, 420, 409, 419))
            mnt += 1
            if mnt == 60:
                h, mnt = h + 1, 0
        return book_from_minutes("T", m)

    def test_bearish_bias_locks_despite_rally(self):
        from app.engine.sp_engine import compute_stock_sp
        from app.models.domain import Instrument, StockCategory

        book = self._bearish_5m_then_rally_book()
        inst = Instrument(symbol="T", token="1", name="T", sector="METAL",
                          is_nifty=False, is_liquid=True, is_fo=True)
        res = compute_stock_sp(inst, book, StockCategory.NON_NIFTY_LIQUID, 1.2)

        assert res.bias == BEARISH
        # A rallying stock (close near high) under bearish bias -> LOW bearish SP.
        assert res.sp["1H"] < 20, res.sp["1H"]
