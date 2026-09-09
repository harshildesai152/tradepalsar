"""Beta engine -- static beta lookup for Indian F&O universe.

Provides per-symbol beta values used by position sizing and RS scoring.
Intraday regression is omitted for now (see ponytail comment on get_beta).
"""
from __future__ import annotations

# ---------------------------------------------------------------------------
# Static beta table -- ~120 NSE F&O stocks, grouped by sector.
# Sources: 3-year weekly regression against NIFTY 50 (approximate).
# Anchor points: TATAMOTORS=1.60, SBIN=1.35, TCS=0.70, HINDALCO=1.65,
#   DLF=1.78, ITC=0.65, SUNPHARMA=0.80, BAJFINANCE=1.30, RELIANCE=0.90, LT=1.10
# ---------------------------------------------------------------------------
BETA_SEED: dict[str, float] = {
    # --- Banking (PSU + Private) ----------------------------------------
    "SBIN":         1.35,
    "HDFCBANK":     0.90,
    "ICICIBANK":    1.00,
    "AXISBANK":     1.15,
    "KOTAKBANK":    0.90,
    "BANKBARODA":   1.40,
    "PNB":          1.55,
    "CANBK":        1.45,
    "UNIONBANK":    1.50,
    "FEDERALBNK":   1.10,
    "INDUSINDBK":   1.30,
    "IDFCFIRSTB":   1.45,
    "BANDHANBNK":   1.50,
    "AUBANK":       1.25,
    "RBLBANK":      1.65,

    # --- IT ----------------------------------------------------------------
    "TCS":          0.70,
    "INFY":         0.72,
    "WIPRO":        0.80,
    "HCLTECH":      0.82,
    "TECHM":        0.95,
    "LTIM":         0.88,
    "MPHASIS":      0.85,
    "PERSISTENT":   0.90,
    "COFORGE":      0.95,
    "LTTS":         0.88,
    "OFSS":         0.75,

    # --- Auto --------------------------------------------------------------
    "TATAMOTORS":   1.60,
    "MARUTI":       0.95,
    "M&M":          1.10,
    "BAJAJ-AUTO":   0.95,
    "HEROMOTOCO":   0.90,
    "TVSMOTOR":     1.20,
    "EICHERMOT":    1.00,
    "ASHOKLEY":     1.40,
    "BALKRISIND":   1.30,
    "MOTHERSON":    1.45,
    "BOSCHLTD":     0.88,
    "TIINDIA":      1.25,
    "EXIDEIND":     1.15,

    # --- Metal -------------------------------------------------------------
    "HINDALCO":     1.65,
    "TATASTEEL":    1.70,
    "JSWSTEEL":     1.60,
    "SAIL":         1.75,
    "COALINDIA":    1.15,
    "VEDL":         1.70,
    "NMDC":         1.45,
    "NATIONALUM":   1.55,
    "HINDCOPPER":   1.78,
    "APLAPOLLO":    1.30,

    # --- Realty ------------------------------------------------------------
    "DLF":          1.78,
    "GODREJPROP":   1.75,
    "OBEROIRLTY":   1.70,
    "PRESTIGE":     1.65,
    "PHOENIXLTD":   1.72,
    "BRIGADE":      1.68,
    "SOBHA":        1.60,

    # --- FMCG --------------------------------------------------------------
    "ITC":          0.65,
    "HINDUNILVR":   0.65,
    "NESTLEIND":    0.62,
    "BRITANNIA":    0.68,
    "DABUR":        0.70,
    "MARICO":       0.72,
    "COLPAL":       0.68,
    "GODREJCP":     0.75,
    "EMAMILTD":     0.80,
    "TATACONSUM":   0.78,
    "VBL":          0.82,
    "MCDOWELL-N":   0.85,

    # --- Pharma ------------------------------------------------------------
    "SUNPHARMA":    0.80,
    "DRREDDY":      0.85,
    "CIPLA":        0.88,
    "DIVISLAB":     0.80,
    "TORNTPHARM":   0.85,
    "LUPIN":        0.95,
    "ALKEM":        0.85,
    "IPCALAB":      0.95,
    "BIOCON":       1.10,
    "AUROPHARMA":   1.10,
    "GRANULES":     1.20,
    "ABBOTINDIA":   0.75,
    "ZYDUSLIFE":    0.90,

    # --- Finance / NBFC ----------------------------------------------------
    "BAJFINANCE":   1.30,
    "BAJAJFINSV":   1.20,
    "CHOLAFIN":     1.25,
    "MUTHOOTFIN":   1.10,
    "MANAPPURAM":   1.30,
    "SHRIRAMFIN":   1.25,
    "M&MFIN":       1.35,
    "RECLTD":       1.20,
    "PFC":          1.15,
    "LICHSGFIN":    1.25,
    "CANFINHOME":   1.30,

    # --- Energy ------------------------------------------------------------
    "RELIANCE":     0.90,
    "ONGC":         1.10,
    "BPCL":         1.20,
    "IOC":          1.10,
    "HINDPETRO":    1.25,
    "GAIL":         1.00,
    "PETRONET":     0.88,
    "OIL":          1.05,
    "IGL":          0.90,
    "MGL":          0.85,
    "GUJARATGAS":   1.00,

    # --- Infra / Capital Goods ---------------------------------------------
    "LT":           1.10,
    "ADANIPORTS":   1.20,
    "ADANIENT":     1.35,
    "GMRINFRA":     1.35,
    "IRB":          1.20,
    "KEC":          1.30,
    "POWERINDIA":   1.25,
    "CESC":         1.10,
    "NTPC":         0.95,
    "POWERGRID":    0.90,
    "TATAPOWER":    1.10,
    "NHPC":         1.00,
    "APOLLOHOSP":   1.00,
    "IRCTC":        1.10,
    "PIIND":        1.05,
    "UPL":          1.25,
}

DEFAULT_BETA: float = 1.0


def get_static_beta(symbol: str) -> float:
    """Return the static beta for *symbol*, falling back to DEFAULT_BETA."""
    return BETA_SEED.get(symbol, DEFAULT_BETA)


def get_beta(symbol: str) -> float:
    """Return the effective beta for *symbol*.

    Currently delegates to the static table.

    # ponytail: intraday regression (rolling 60-min returns vs NIFTY) would be
    # more accurate but requires a second SymbolCandleBook for NIFTY that isn't
    # tracked here. Add when the orchestrator exposes a NIFTY book; signature
    # becomes get_beta(symbol, nifty_book, stock_book) -> float.
    """
    return get_static_beta(symbol)
