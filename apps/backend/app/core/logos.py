"""Stock logo URLs.

Angel One's data has no company logos, so we attach a logo URL per NSE symbol.

To stay well under logo.dev's monthly request cap, the browser NEVER calls
logo.dev directly. Instead each stock's `logo.url` points at our own cached
proxy (`/api/logo/{symbol}`), which fetches from logo.dev ONCE, stores the bytes
in the DB, and serves that cache forever after (surviving redeploys). So
lifetime logo.dev usage is ~one request per symbol -- a rounding error against
the quota -- no matter how many users load the dashboard how many times.

  - `url`      : our cached proxy `/api/logo/<SYMBOL>` (relative to the API).
  - `fallback` : a generated initials badge (ui-avatars) that ALWAYS renders,
                 theme-matched. The proxy 302s to it for missing logos, and the
                 frontend can also use it directly on an <img> error.
"""
from __future__ import annotations

from urllib.parse import quote

# Badge styling tuned to the dashboard's dark surface.
_BADGE_BG = "1a2333"
_BADGE_FG = "ffffff"


def fallback_badge_url(symbol: str, size: int = 64) -> str:
    """A generated initials badge that always renders (no dependency on the
    symbol existing in any logo database)."""
    name = quote(symbol)
    return (
        f"https://ui-avatars.com/api/?name={name}&size={size}"
        f"&background={_BADGE_BG}&color={_BADGE_FG}&bold=true&format=png"
    )


def logo_dev_source_url(symbol: str, token: str, size: int = 128) -> str:
    """The upstream logo.dev URL the PROXY fetches from (server-side, once).
    Never sent to the browser -- keeps the token off the client.

    `fallback=404` makes logo.dev return HTTP 404 for tickers it has no logo for
    (instead of a generic monogram placeholder), so the proxy can cleanly tell a
    real logo from a miss and negative-cache the miss.
    """
    return (
        f"https://img.logo.dev/ticker/{quote(symbol)}.NS"
        f"?token={token}&size={size}&retina=true&fallback=404"
    )


_INDEX_LOGOS: dict[str, str] = {
    # NSE broad (blue badges)
    "NIFTY 50":            "/static/NIFTY_50.png",
    "NIFTY NEXT 50":       "/static/NIFTY_NEXT_50.png",
    "NIFTY 100":           "/static/NIFTY_100.png",
    "NIFTY 200":           "/static/NIFTY_200.png",
    "NIFTY 500":           "/static/NIFTY_500.png",
    "NIFTY MIDCAP 50":     "/static/NIFTY_MIDCAP_50.png",
    "NIFTY MIDCAP 100":    "/static/NIFTY_MIDCAP_100.png",
    "NIFTY MIDCAP 150":    "/static/NIFTY_MIDCAP_150.png",
    "MIDCPNIFTY":          "/static/MIDCPNIFTY.png",
    "NIFTY SMLCAP 50":     "/static/NIFTY_SMLCAP_50.png",
    "NIFTY SMLCAP 100":    "/static/NIFTY_SMLCAP_100.png",
    "NIFTY SMLCAP 250":    "/static/NIFTY_SMLCAP_250.png",
    "NIFTY MIDSML 400":    "/static/NIFTY_MIDSML_400.png",
    "INDIA VIX":           "/static/INDIA_VIX.png",
    # NSE sectoral (blue badges)
    "BANK NIFTY":          "/static/BANK_NIFTY.png",
    "NIFTY PSU BANK":      "/static/NIFTY_PSU_BANK.png",
    "NIFTY PVT BANK":      "/static/NIFTY_PVT_BANK.png",
    "FIN NIFTY":           "/static/FIN_NIFTY.png",
    "NIFTY IT":            "/static/NIFTY_IT.png",
    "NIFTY AUTO":          "/static/NIFTY_AUTO.png",
    "NIFTY PHARMA":        "/static/NIFTY_PHARMA.png",
    "NIFTY FMCG":          "/static/NIFTY_FMCG.png",
    "NIFTY METAL":         "/static/NIFTY_METAL.png",
    "NIFTY ENERGY":        "/static/NIFTY_ENERGY.png",
    "NIFTY REALTY":        "/static/NIFTY_REALTY.png",
    "NIFTY INFRA":         "/static/NIFTY_INFRA.png",
    "NIFTY MEDIA":         "/static/NIFTY_MEDIA.png",
    "NIFTY PSE":           "/static/NIFTY_PSE.png",
    "NIFTY CPSE":          "/static/NIFTY_CPSE.png",
    "NIFTY COMMODITIES":   "/static/NIFTY_COMMODITIES.png",
    "NIFTY CONSUMPTION":   "/static/NIFTY_CONSUMPTION.png",
    "NIFTY MNC":           "/static/NIFTY_MNC.png",
    "NIFTY SERV SECTOR":   "/static/NIFTY_SERV_SECTOR.png",
    # BSE (red/maroon badges)
    "SENSEX":                              "/static/SENSEX.png",
    "SENSEX 50":                           "/static/SENSEX_50.png",
    "SENSEX NEXT 50":                      "/static/SENSEX_NEXT_50.png",
    "BANKEX":                              "/static/BANKEX.png",
    "S&P BSE LARGECAP":                    "/static/BSE_LARGECAP.png",
    "S&P BSE 150 MIDCAP INDEX":            "/static/BSE_150_MIDCAP.png",
    "S&P BSE MIDCAP SELECT INDEX":         "/static/BSE_MIDCAP_SELECT.png",
    "S&P BSE SMALLCAP SELECT INDEX":       "/static/BSE_SMALLCAP_SELECT.png",
    "S&P BSE 250 LARGEMIDCAP INDEX":       "/static/BSE_250_LARGEMID.png",
    "S&P BSE 400 MIDSMALLCAP INDEX":       "/static/BSE_400_MIDSML.png",
    "S&P BSE TELECOM":                     "/static/BSE_TELECOM.png",
    "S&P BSE CONSUMER DURABLES":           "/static/BSE_CONSUMER_DURABLES.png",
    "S&P BSE CAPITAL GOODS":               "/static/BSE_CAPITAL_GOODS.png",
    "S&P BSE HEALTHCARE":                  "/static/BSE_HEALTHCARE.png",
    "S&P BSE INFORMATION TECHNOLOGY":      "/static/BSE_IT.png",
}


def index_logo(name: str) -> str | None:
    """Logo URL for an index name, or None if not mapped."""
    return _INDEX_LOGOS.get(name)


def logo_for(symbol: str, size: int = 64) -> dict[str, str]:
    """Return {url, fallback} for a symbol.

    `url` is our cached proxy path (browser hits us, not logo.dev). `fallback`
    is the always-render badge. Both are plain strings the frontend drops into
    <img>. The proxy itself decides real-logo-vs-badge and does all caching.
    """
    sym = symbol.upper()
    return {"url": f"/api/logo/{sym}", "fallback": fallback_badge_url(sym, size)}
