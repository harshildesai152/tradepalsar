"""Generate the full F&O sector_map.json from the Angel scrip master.

Pulls the complete F&O stock universe (NFO FUTSTK underlyings), maps each to its
NSE-EQ token, and assigns a sector + Nifty/liquid flags. Run:

    python data/generate_sector_map.py

Sectors are assigned from the SECTOR table below (hand-curated for the Indian
F&O universe). Any symbol not in the table is flagged UNCLASSIFIED so it can be
reviewed -- it still trades, just lands in a catch-all sector.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import httpx

SCRIP_URL = (
    "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"
)

# NIFTY 50 constituents (for the is_nifty flag / Overall tabs).
NIFTY50 = {
    "RELIANCE", "TCS", "HDFCBANK", "ICICIBANK", "INFY", "SBIN", "BHARTIARTL",
    "ITC", "LT", "KOTAKBANK", "AXISBANK", "HINDUNILVR", "BAJFINANCE", "MARUTI",
    "SUNPHARMA", "M&M", "NTPC", "HCLTECH", "TITAN", "POWERGRID", "TATAMOTORS",
    "TATASTEEL", "ULTRACEMCO", "ASIANPAINT", "NESTLEIND", "BAJAJFINSV", "WIPRO",
    "ONGC", "JSWSTEEL", "ADANIENT", "ADANIPORTS", "COALINDIA", "TECHM", "GRASIM",
    "HINDALCO", "BAJAJ-AUTO", "DRREDDY", "CIPLA", "EICHERMOT", "HEROMOTOCO",
    "BRITANNIA", "INDUSINDBK", "APOLLOHOSP", "BPCL", "DIVISLAB", "HDFCLIFE",
    "SBILIFE", "SHRIRAMFIN", "TRENT", "BEL", "ETERNAL", "JIOFIN", "TATACONSUM",
}

# Sector -> list of F&O symbols. Curated for the NSE F&O universe.
# Groups mirror the sector-wise visual guide (July 2026 edition).
SECTORS: dict[str, list[str]] = {
    # ── Financial ────────────────────────────────────────────────────────────
    "BANK": [
        "HDFCBANK", "ICICIBANK", "SBIN", "KOTAKBANK", "AXISBANK", "INDUSINDBK",
        "BANKBARODA", "PNB", "FEDERALBNK", "IDFCFIRSTB", "AUBANK", "BANDHANBNK",
        "BANKINDIA", "CANBK", "UNIONBANK", "INDIANB", "RBLBANK", "YESBANK",
    ],
    "FINANCE": [
        "BAJFINANCE", "BAJAJFINSV", "SBILIFE", "HDFCLIFE", "SHRIRAMFIN",
        "CHOLAFIN", "MUTHOOTFIN", "LICHSGFIN", "PFC", "RECLTD", "LICI",
        "BAJAJHLDNG", "ABCAPITAL", "ICICIGI", "ICICIPRULI", "HDFCAMC", "SBICARD",
        "JIOFIN", "MFSL", "MANAPPURAM", "LTF", "PNBHOUSING", "POLICYBZR",
        "ANGELONE", "CAMS", "CDSL", "BSE", "MCX", "KFINTECH", "NUVAMA",
        "MOTILALOFS", "IEX", "NAM-INDIA", "SAMMAANCAP", "IRFC", "PAYTM",
    ],
    # ── Industrial, commodity and infrastructure ──────────────────────────────
    "AUTO": [
        "MARUTI", "M&M", "BAJAJ-AUTO", "EICHERMOT", "HEROMOTOCO", "TVSMOTOR",
        "ASHOKLEY", "BOSCHLTD", "MOTHERSON", "BHARATFORG", "EXIDEIND",
        "SONACOMS", "UNOMINDA", "TIINDIA", "FORCEMOT", "TMPV", "HYUNDAI",
    ],
    "METAL": [
        "TATASTEEL", "JSWSTEEL", "HINDALCO", "VEDL", "JINDALSTEL", "SAIL",
        "NATIONALUM", "NMDC", "HINDZINC", "APLAPOLLO", "ADANIENT",
    ],
    "CEMENT": [
        "ULTRACEMCO", "GRASIM", "SHREECEM", "AMBUJACEM", "DALBHARAT",
    ],
    "CHEMICAL": [
        "PIDILITIND", "SRF", "UPL", "PIIND", "SOLARINDS",
    ],
    "ENERGY": [
        "RELIANCE", "ONGC", "BPCL", "IOC", "GAIL", "HINDPETRO", "OIL", "PETRONET",
    ],
    "POWER": [
        "NTPC", "POWERGRID", "TATAPOWER", "ADANIGREEN", "ADANIPOWER",
        "JSWENERGY", "NHPC", "ADANIENSOL", "IREDA", "POWERINDIA",
        "PREMIERENE", "WAAREEENER",
    ],
    "INFRA": [
        "ADANIPORTS", "CONCOR", "COCHINSHIP", "RVNL", "NBCC", "MAZDOCK",
        "BEL", "BDL", "HAL", "BHEL", "COALINDIA", "GMRAIRPORT",
    ],
    "CAPGOODS": [
        "ABB", "SIEMENS", "CGPOWER", "CUMMINSIND", "POLYCAB", "KEI",
        "ASTRAL", "GVT&D", "INOXWIND",
    ],
    # ── Consumer ──────────────────────────────────────────────────────────────
    "FMCG": [
        "HINDUNILVR", "ITC", "NESTLEIND", "BRITANNIA", "TATACONSUM", "DABUR",
        "GODREJCP", "MARICO", "COLPAL", "VBL", "UNITDSPR", "RADICO", "PATANJALI",
    ],
    "CONSUMER": [
        "TITAN", "TRENT", "DMART", "PAGEIND", "KALYANKJIL",
        "HAVELLS", "DIXON", "AMBER", "PGEL", "VOLTAS", "CROMPTON", "BLUESTARCO",
        "ASIANPAINT", "JUBLFOOD", "GODFRYPHLP",
    ],
    # ── Technology and telecom ────────────────────────────────────────────────
    "IT": [
        "TCS", "INFY", "WIPRO", "HCLTECH", "TECHM", "LTM", "PERSISTENT",
        "COFORGE", "OFSS", "MPHASIS", "KPITTECH", "KAYNES",
    ],
    "TELECOM": [
        "BHARTIARTL", "IDEA", "INDUSTOWER",
        "ETERNAL", "SWIGGY", "NYKAA", "NAUKRI", "DELHIVERY", "INDIGO", "INDHOTEL",
    ],
    # ── Healthcare ────────────────────────────────────────────────────────────
    "PHARMA": [
        "SUNPHARMA", "CIPLA", "DRREDDY", "DIVISLAB", "LUPIN",
        "AUROPHARMA", "ALKEM", "ZYDUSLIFE", "MANKIND", "BIOCON", "TORNTPHARM",
        "GLENMARK", "LAURUSLABS",
    ],
    "HEALTHCARE": [
        "APOLLOHOSP", "FORTIS", "MAXHEALTH",
    ],
    # ── Realty ────────────────────────────────────────────────────────────────
    "REALTY": [
        "DLF", "LODHA", "GODREJPROP", "OBEROIRLTY", "PRESTIGE", "PHOENIXLTD",
    ],
    # ── Diversified ───────────────────────────────────────────────────────────
    "CONGLOMERATE": [
        "LT", "SUZLON", "SUPREMEIND", "TATAELXSI", "VMM",
    ],
}


def build():
    resp = httpx.get(SCRIP_URL, timeout=60)
    resp.raise_for_status()
    scrips = resp.json()

    futstk = [
        s for s in scrips
        if s.get("exch_seg") == "NFO" and s.get("instrumenttype") == "FUTSTK"
    ]
    universe = sorted({
        s["name"] for s in futstk
        if not re.match(r"^\d|NSETEST", s.get("name", ""))
    })

    eq_token = {
        s["symbol"][:-3]: s["token"]
        for s in scrips
        if s.get("exch_seg") == "NSE" and s.get("symbol", "").endswith("-EQ")
    }

    # Invert SECTORS -> symbol -> sector (first match wins).
    sym_sector: dict[str, str] = {}
    for sector, syms in SECTORS.items():
        for sym in syms:
            sym_sector.setdefault(sym, sector)

    out: dict[str, dict] = {}
    unclassified = []
    for sym in universe:
        token = eq_token.get(sym)
        if token is None:
            continue  # no cash-equity token (rare) -> skip
        sector = sym_sector.get(sym)
        if sector is None:
            sector = "OTHERS"
            unclassified.append(sym)
        out[sym] = {
            "name": sym,
            "sector": sector,
            "is_nifty": sym in NIFTY50,
            "is_liquid": True,   # all F&O stocks are liquid by definition
        }

    path = Path(__file__).parent / "sector_map.json"
    path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"Wrote {path} with {len(out)} F&O stocks.")
    print(f"Nifty50 tagged: {sum(1 for v in out.values() if v['is_nifty'])}")
    if unclassified:
        print(f"UNCLASSIFIED ({len(unclassified)}) -> sector OTHERS: {unclassified}")


if __name__ == "__main__":
    build()
