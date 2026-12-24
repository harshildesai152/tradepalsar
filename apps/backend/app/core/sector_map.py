"""The one list of F&O stocks and their sectors: data/sector_map.json.

Every page takes a stock's sector from here, so a change in that file reaches
all of them. Do not keep a second list anywhere: Sectorial OI had its own until
Dec 2026 and disagreed with the rest of the site on 63 stocks.

Which of these stocks are shown is decided by the broker's contract file, not by
this list (see angel_one.load_instruments): the exchange adds and drops F&O
stocks every few weeks.

To give a stock another sector, change its "sector" in the JSON file. A new
sector name also goes into SECTOR_ORDER.
"""
from __future__ import annotations

import json
import logging
from functools import lru_cache
from pathlib import Path

logger = logging.getLogger(__name__)

SECTOR_MAP_FILE = Path(__file__).resolve().parents[2] / "data" / "sector_map.json"

# A stock that has F&O contracts but is not in the file yet. It is on the stock
# pages with this label, but never becomes a sector of its own.
UNASSIGNED = "NEW"

# 18, by the owner's choice: the pages are laid out for that many. Defence and
# telecom move on their own, so they stay out of the larger sectors.
SECTOR_ORDER: tuple[str, ...] = (
    "BANKING", "FINANCE", "CAP MARKET",
    "AUTO", "METAL", "CHEMICAL", "ENERGY", "POWER",
    "CAPGOODS", "DEFENCE", "INFRA", "REALTY",
    "FMCG", "DURABLES", "RETAIL",
    "IT", "TELECOM", "PHARMA",
)


@lru_cache(maxsize=1)
def load_sector_map() -> dict[str, dict]:
    """symbol -> {name, company, sector, is_nifty, is_liquid}. Empty if the file is missing."""
    try:
        return json.loads(SECTOR_MAP_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.exception("sector map %s unreadable; no stock has a sector", SECTOR_MAP_FILE)
        return {}


def stock_sectors() -> dict[str, str]:
    """symbol -> sector."""
    return {sym: row["sector"] for sym, row in load_sector_map().items()}


def sector_names() -> list[str]:
    """Every sector in use, in SECTOR_ORDER (one missing there comes last)."""
    used = set(stock_sectors().values())
    return [s for s in SECTOR_ORDER if s in used] + sorted(used.difference(SECTOR_ORDER))
