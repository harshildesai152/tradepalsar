"""Shared NSE HTTP client.

NSE's public JSON APIs sit behind Akamai and need a primed browser-like
session (cookies from the homepage) before they return data. They also
negotiate content-encoding, and if we advertise an encoding we cannot
decode (``br``/``zstd`` without the matching library installed) httpx
hands back the raw compressed bytes and ``resp.json()`` blows up with
``'utf-8' codec can't decode byte 0xf0 in position 0``.

Two rules keep that from happening:

1. Never set ``Accept-Encoding`` by hand. httpx advertises exactly the
   encodings it can actually decode, so the server never sends one we
   cannot read.
2. Still keep a manual decode fallback, in case a proxy rewrites the
   header on the way out.

Cookies are cached process-wide for ``_COOKIE_TTL`` so a burst of calls
primes the session once instead of once per request.

NSE refuses whole ranges of server addresses for hours at a time (HTTP 403 on
every call; seen on Render since 21 Dec 2026). Asking again at once has never
helped and adds to the refusal, so after one every caller gets None until
``retry_in()`` is over: 5 minutes at first, up to 30.
"""
from __future__ import annotations

import gzip
import json
import logging
import time
import zlib
from typing import Any

import httpx

logger = logging.getLogger(__name__)

# NSE's site lives on nseindia.in now; nseindia.com answers 301 to it.
NSE_BASE = "https://www.nseindia.in"

# Browser-ish headers. Deliberately no Accept-Encoding — see module docstring.
BASE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Connection": "keep-alive",
    "Referer": f"{NSE_BASE}/",
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-origin",
}

_COOKIE_TTL = 600.0  # 10 min — NSE session cookies live well past this
_cookie_jar: httpx.Cookies | None = None
_cookie_expires: float = 0.0

_REFUSED = (401, 403, 429)
_WAIT_FIRST, _WAIT_MAX = 300.0, 1800.0
_refusals = 0
_quiet_until = 0.0


def retry_in() -> float:
    """Seconds until NSE may be asked again; 0 when it may be asked now."""
    return max(0.0, _quiet_until - time.monotonic())


def _note_refusal(status: int, url: str) -> None:
    global _refusals, _quiet_until
    wait = min(_WAIT_FIRST * 2 ** min(_refusals, 5), _WAIT_MAX)
    _refusals += 1
    _quiet_until = time.monotonic() + wait
    logger.warning("NSE refused %s (HTTP %s); next try in %d min", url, status, wait // 60)


def _note_answer() -> None:
    global _refusals, _quiet_until
    if _refusals:
        logger.info("NSE answers again after %d refusals", _refusals)
    _refusals, _quiet_until = 0, 0.0


def _decode_body(resp: httpx.Response) -> str:
    """Return the response body as text, undoing compression httpx missed."""
    try:
        text = resp.text
        # A correctly decoded JSON body starts with '{' or '[' once stripped.
        if text[:1] in ("{", "["):
            return text
    except Exception:
        text = ""

    raw = resp.content
    enc = (resp.headers.get("content-encoding") or "").lower()

    candidates = []
    if "br" in enc:
        candidates.append("br")
    if "zstd" in enc:
        candidates.append("zstd")
    if "gzip" in enc:
        candidates.append("gzip")
    if "deflate" in enc:
        candidates.append("deflate")
    # If the header lied, try everything anyway.
    candidates += ["br", "zstd", "gzip", "deflate"]

    for how in candidates:
        try:
            if how == "br":
                try:
                    import brotli  # type: ignore
                except ImportError:
                    import brotlicffi as brotli  # type: ignore
                out = brotli.decompress(raw)
            elif how == "zstd":
                import zstandard  # type: ignore
                out = zstandard.ZstdDecompressor().decompress(raw)
            elif how == "gzip":
                out = gzip.decompress(raw)
            else:
                out = zlib.decompress(raw, -zlib.MAX_WBITS)
            decoded = out.decode("utf-8", errors="replace")
            if decoded[:1] in ("{", "["):
                return decoded
        except Exception:
            continue

    return text


async def _prime(client: httpx.AsyncClient) -> bool:
    """Hit the NSE homepage so Akamai hands us session cookies.

    True when the session is new, False when kept cookies were used.
    """
    global _cookie_jar, _cookie_expires
    now = time.monotonic()
    if _cookie_jar is not None and _cookie_expires > now:
        client.cookies.update(_cookie_jar)
        return False
    try:
        resp = await client.get(NSE_BASE, headers=BASE_HEADERS)
        logger.info(
            "NSE prime: status=%s cookies=%s", resp.status_code, list(client.cookies.keys())
        )
        if resp.status_code == 200:
            _cookie_jar = httpx.Cookies(client.cookies)
            _cookie_expires = now + _COOKIE_TTL
    except Exception as exc:  # pragma: no cover - network
        logger.warning("NSE prime failed: %s", exc)
    return True


def invalidate_session() -> None:
    """Drop cached cookies so the next call re-primes (used on a 401/403)."""
    global _cookie_jar, _cookie_expires
    _cookie_jar = None
    _cookie_expires = 0.0


async def fetch_json(
    path: str,
    *,
    referer: str | None = None,
    timeout: float = 15.0,
    retries: int = 1,
) -> Any | None:
    """GET an NSE JSON endpoint. Returns parsed JSON, or None on failure.

    ``path`` may be an absolute URL or a path like ``/api/marketStatus``.
    None without a request while NSE is refusing us, see ``retry_in``.
    """
    if retry_in() > 0:
        return None
    url = path if path.startswith("http") else f"{NSE_BASE}{path}"
    headers = dict(BASE_HEADERS)
    if referer:
        headers["Referer"] = referer

    for attempt in range(retries + 1):
        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
                new_session = await _prime(client)
                resp = await client.get(url, headers=headers)
                if resp.status_code in _REFUSED and new_session:
                    invalidate_session()
                    _note_refusal(resp.status_code, url)
                    return None
                if resp.status_code != 200:
                    logger.warning("NSE %s -> HTTP %s", url, resp.status_code)
                    invalidate_session()
                    continue
                body = _decode_body(resp)
                try:
                    parsed = json.loads(body)
                    _note_answer()
                    return parsed
                except json.JSONDecodeError:
                    logger.warning(
                        "NSE %s: body not JSON (enc=%s, first 80 bytes=%r)",
                        url,
                        resp.headers.get("content-encoding"),
                        resp.content[:80],
                    )
                    invalidate_session()
                    continue
        except Exception as exc:  # pragma: no cover - network
            logger.warning("NSE %s attempt %s failed: %s", url, attempt + 1, exc)
            invalidate_session()

    return None
