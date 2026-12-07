"""STOCK_OI_SECTORS: the sweep and the Sectorial OI page cover only these sectors."""
from app.engine.sector_oi_calc import SECTORS
from app.services.sectorial_oi_service import STOCK_SECTOR_MAP, enabled_sectors, sweep_symbols


def test_default_style_list_keeps_sectors_order_and_ignores_unknown():
    assert enabled_sectors("pharma, IT ,XYZ") == ["IT", "PHARMA"]


def test_all_or_empty_or_nothing_valid_means_every_sector():
    for v in ("ALL", "", "nope"):
        assert enabled_sectors(v) == list(SECTORS)
    assert sweep_symbols("ALL") is None


def test_sweep_symbols_are_exactly_the_enabled_sectors_stocks():
    syms = sweep_symbols("IT,PHARMA")
    assert syms and all(STOCK_SECTOR_MAP[s] in {"IT", "PHARMA"} for s in syms)
    assert "TCS" in syms and "SUNPHARMA" in syms and "HDFCBANK" not in syms
