"""NSE/BSE index definitions (Angel One spot tokens).

Angel exposes index spot values under special tokens (NSE 99926xxx, BSE
99919xxx). Every token here is taken VERBATIM from Angel's live scrip master
(OpenAPIScripMaster.json) -- do NOT hand-edit a token without re-verifying it
against that file, because a wrong-but-valid token silently returns a DIFFERENT
index's data (getMarketData won't error).

`sector` links a sector index to the sector key in sector_map.json so the UI can
show the real index move next to the computed sector strength. `sector=None`
marks a broad-market / thematic index with no sector-strength counterpart.

To regenerate/verify: download the scrip master and filter tokens starting with
'99926' (NSE) or '99919' (BSE); match on the `name` field.
"""
from __future__ import annotations

# name -> {token, exchange, sector}.
#
# Grouping below is only for readability; order does not matter.
INDICES: dict[str, dict] = {
    # --- NSE broad market ----------------------------------------------------
    "NIFTY 50":            {"token": "99926000", "exchange": "NSE", "sector": None},
    "NIFTY NEXT 50":       {"token": "99926013", "exchange": "NSE", "sector": None},
    "NIFTY 100":           {"token": "99926012", "exchange": "NSE", "sector": None},
    "NIFTY 200":           {"token": "99926033", "exchange": "NSE", "sector": None},
    "NIFTY 500":           {"token": "99926004", "exchange": "NSE", "sector": None},
    "NIFTY MIDCAP 50":     {"token": "99926014", "exchange": "NSE", "sector": None},
    "NIFTY MIDCAP 100":    {"token": "99926011", "exchange": "NSE", "sector": None},
    "NIFTY MIDCAP 150":    {"token": "99926060", "exchange": "NSE", "sector": None},
    "MIDCPNIFTY":          {"token": "99926074", "exchange": "NSE", "sector": None},
    "NIFTY SMLCAP 50":     {"token": "99926061", "exchange": "NSE", "sector": None},
    "NIFTY SMLCAP 100":    {"token": "99926032", "exchange": "NSE", "sector": None},
    "NIFTY SMLCAP 250":    {"token": "99926062", "exchange": "NSE", "sector": None},
    "NIFTY MIDSML 400":    {"token": "99926063", "exchange": "NSE", "sector": None},
    "INDIA VIX":           {"token": "99926017", "exchange": "NSE", "sector": None},

    # --- NSE sectoral (linked to a sector_map.json sector key) ---------------
    "BANK NIFTY":          {"token": "99926009", "exchange": "NSE", "sector": "BANKING"},
    "NIFTY PSU BANK":      {"token": "99926025", "exchange": "NSE", "sector": "BANKING"},
    "NIFTY PVT BANK":      {"token": "99926047", "exchange": "NSE", "sector": "BANKING"},
    "FIN NIFTY":           {"token": "99926037", "exchange": "NSE", "sector": "FINANCE"},
    "NIFTY IT":            {"token": "99926008", "exchange": "NSE", "sector": "IT"},
    "NIFTY AUTO":          {"token": "99926029", "exchange": "NSE", "sector": "AUTO"},
    "NIFTY PHARMA":        {"token": "99926023", "exchange": "NSE", "sector": "PHARMA"},
    "NIFTY FMCG":          {"token": "99926021", "exchange": "NSE", "sector": "FMCG"},
    "NIFTY METAL":         {"token": "99926030", "exchange": "NSE", "sector": "METAL"},
    "NIFTY ENERGY":        {"token": "99926020", "exchange": "NSE", "sector": "ENERGY"},
    "NIFTY REALTY":        {"token": "99926018", "exchange": "NSE", "sector": "REALTY"},
    "NIFTY INFRA":         {"token": "99926019", "exchange": "NSE", "sector": "INFRA"},

    # --- NSE thematic (no sector-strength counterpart) -----------------------
    "NIFTY MEDIA":         {"token": "99926031", "exchange": "NSE", "sector": None},
    "NIFTY PSE":           {"token": "99926024", "exchange": "NSE", "sector": None},
    "NIFTY CPSE":          {"token": "99926041", "exchange": "NSE", "sector": None},
    "NIFTY COMMODITIES":   {"token": "99926035", "exchange": "NSE", "sector": None},
    "NIFTY CONSUMPTION":   {"token": "99926036", "exchange": "NSE", "sector": None},
    "NIFTY MNC":           {"token": "99926022", "exchange": "NSE", "sector": None},
    "NIFTY SERV SECTOR":   {"token": "99926026", "exchange": "NSE", "sector": None},

    # --- BSE broad + sectoral ------------------------------------------------
    # Only BSE indices Angel actually maintains LIVE are listed. Angel serves
    # many BSE index tokens with open==0 and a stale previous close, which
    # yields a garbage ltp/percentChange (e.g. S&P BSE SMALLCAP showed -7% on a
    # flat-to-up day). Those are deliberately EXCLUDED -- a wrong index is worse
    # than a missing one. The kept set below all return a real `open` and a
    # sane % move live. Re-test with a FULL quote before adding any BSE index:
    # if `open` comes back 0, Angel isn't maintaining it and it must stay out.
    "SENSEX":              {"token": "99919000", "exchange": "BSE", "sector": None},
    "SENSEX 50":           {"token": "99919082", "exchange": "BSE", "sector": None},
    "SENSEX NEXT 50":      {"token": "99919083", "exchange": "BSE", "sector": None},
    "BANKEX":              {"token": "99919012", "exchange": "BSE", "sector": "BANKING"},
    # BSE cap indices: use the tokens Angel maintains live. The plain
    # "S&P BSE MIDCAP"/"SMALLCAP"/"100/200/500" tokens return open==0 with a
    # garbage % (verified live: -7% on a flat day), so the SELECT / numbered
    # variants below are used instead -- they carry a real open and sane move.
    "S&P BSE LARGECAP":              {"token": "99919042", "exchange": "BSE", "sector": None},
    "S&P BSE 150 MIDCAP INDEX":      {"token": "99919088", "exchange": "BSE", "sector": None},
    "S&P BSE MIDCAP SELECT INDEX":   {"token": "99919043", "exchange": "BSE", "sector": None},
    "S&P BSE SMALLCAP SELECT INDEX": {"token": "99919044", "exchange": "BSE", "sector": None},
    "S&P BSE 250 LARGEMIDCAP INDEX": {"token": "99919089", "exchange": "BSE", "sector": None},
    "S&P BSE 400 MIDSMALLCAP INDEX": {"token": "99919090", "exchange": "BSE", "sector": None},
    "S&P BSE TELECOM":     {"token": "99919087", "exchange": "BSE", "sector": "TELECOM"},
    "S&P BSE CONSUMER DURABLES": {"token": "99919008", "exchange": "BSE", "sector": "DURABLES"},
    "S&P BSE CAPITAL GOODS":     {"token": "99919007", "exchange": "BSE", "sector": "CAPGOODS"},
    "S&P BSE HEALTHCARE":  {"token": "99919009", "exchange": "BSE", "sector": "PHARMA"},
    # Underlying spot for the FOCIT (BSE IT) index options.
    "S&P BSE INFORMATION TECHNOLOGY": {"token": "99919005", "exchange": "BSE", "sector": "IT"},
}

# Broad indices used to decide overall market direction (Part 1).
DIRECTION_INDICES = ["NIFTY 50", "BANK NIFTY", "FIN NIFTY"]

# token -> name, and per-exchange token lists for batched getMarketData.
TOKEN_TO_INDEX = {v["token"]: name for name, v in INDICES.items()}


def tokens_by_exchange() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for v in INDICES.values():
        out.setdefault(v["exchange"], []).append(v["token"])
    return out
