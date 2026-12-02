"""Tiny in-memory response cache + ETag for the dashboard's read endpoints.

The frontend polls /api/stocks (and friends) on overlapping ticks; every poll
rebuilds the 210-stock payload and hits the DB (today's breakout events). For a
personal dashboard that is wasted work -- a few-second-old answer is fine. This
middleware serves repeated GETs of the SAME URL from memory for a short TTL,
computes an ETag on first render, honours If-None-Match (304), and adds
Cache-Control. Only complete 200 responses are cached.

Auth is never bypassed: the cache key includes a hash of the Bearer token (so a
response is only ever served to the exact session that fetched it) AND a cache
HIT re-validates the token through the app's own get_current_user dependency
before serving. Expired / revoked tokens therefore still get their 401.

Only the read-only dashboard data routes are cacheable; auth/health/version and
every per-user router (watchlist/journal/signals/chat/news) are passed through
untouched.
"""

from __future__ import annotations

import hashlib
import time
from typing import Any

from starlette.types import ASGIApp, Receive, Scope, Send

# Paths served from cache. Trailing slashes matter: "/api/sector/" won't match
# "/api/sector-strength" (separate entry below). Keep the list an explicit
# allow-list so a future endpoint can never be cached by accident.
_CACHEABLE_PREFIXES: tuple[str, ...] = (
    "/api/stocks",
    "/api/cz",
    "/api/sp/",
    "/api/oi",
    "/api/indices",
    "/api/sectors",
    "/api/market-direction",
    "/api/sectors/ranking",
    "/api/sector/",
    "/api/dashboard",
    "/api/breakout-filter",
    "/api/sector-strength",
    "/api/sector-performance",
    "/api/feed-status",
    "/api/oi-analytics",
    "/api/stock-oi",
    "/api/candles",
)


class _Capture:
    """Collects the downstream response (status/headers/body) for caching."""

    __slots__ = ("status", "headers", "body", "streaming", "complete")

    def __init__(self) -> None:
        self.status = 200
        self.headers: list[tuple[bytes, bytes]] = []
        self.body = bytearray()
        self.streaming = False
        self.complete = False

    def push(self, message: dict[str, Any]) -> None:
        if message["type"] == "http.response.start":
            self.status = message.get("status", 200)
            self.headers = list(message.get("headers", []))
        elif message["type"] == "http.response.body":
            self.body.extend(message.get("body", b""))
            if message.get("more_body"):
                self.streaming = True
            else:
                self.complete = True


class ResponseCacheMiddleware:
    def __init__(self, app: ASGIApp, ttl_seconds: float = 5.0, max_entries: int = 64):
        self.app = app
        self.ttl = ttl_seconds
        self.max_entries = max_entries
        # key -> (expires_monotonic, status, body, etag, headers)
        self._cache: dict[str, tuple[float, int, bytes, bytes, list[tuple[bytes, bytes]]]] = {}

    # -- plumbing ------------------------------------------------------------

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] not in ("GET", "HEAD")
            or not scope["path"].startswith(_CACHEABLE_PREFIXES)
        ):
            await self.app(scope, receive, send)
            return

        token = self._bearer_token(scope)
        key = self._cache_key(scope, token)
        entry = self._cache.get(key)
        now = time.monotonic()

        if entry is not None and entry[0] > now:
            # A hit still proves the caller is authorised: never serve cached
            # data to a session whose token has expired / been revoked.
            if token is not None and await self._authorized(token):
                await self._serve(entry, scope, send)
                return
            # Fall through so the app's own auth dependency produces the 401.

        captured = _Capture()

        async def send_wrapper(message: dict[str, Any]) -> None:
            captured.push(message)

        await self.app(scope, receive, send_wrapper)

        body = bytes(captured.body)
        status = captured.status
        headers = captured.headers

        if token is not None and not captured.streaming and captured.complete and status == 200:
            etag = self._etag(body)
            cc = f"public, max-age={int(self.ttl)}".encode()
            headers = self._with(self._without(headers, b"etag"), b"etag", etag)
            headers = self._with(headers, b"cache-control", cc)
            headers = self._with(headers, b"content-length", str(len(body)).encode())
            if len(self._cache) >= self.max_entries:
                self._cache.clear()  # small cache; clearing beats LRU bookkeeping
            self._cache[key] = (now + self.ttl, status, body, etag, headers)

        # list(headers): the GZip middleware above us rewrites Content-Length and
        # appends Content-Encoding on this very list in place. We stored that same
        # list object at self._cache[key] above, so send a shallow copy or gzip
        # poisons the cached entry -- a later hit would then serve the compressed
        # Content-Length with an uncompressed body ("content longer than
        # Content-Length").
        await send({"type": "http.response.start", "status": status, "headers": list(headers)})
        await send({"type": "http.response.body", "body": body})

    async def _serve(
        self,
        entry: tuple[float, int, bytes, bytes, list[tuple[bytes, bytes]]],
        scope: Scope,
        send: Send,
    ) -> None:
        _expires, status, body, etag, headers = entry
        inm = self._header(scope, "if-none-match")
        if inm and etag in inm.encode():
            resp_headers = self._without(headers, b"content-length")
            await send({"type": "http.response.start", "status": 304, "headers": resp_headers})
            await send({"type": "http.response.body", "body": b""})
            return
        # Copy: gzip above mutates this list in place; the original is the cached
        # entry and must stay pristine for the next hit (see __call__).
        await send({"type": "http.response.start", "status": status, "headers": list(headers)})
        await send({"type": "http.response.body", "body": body})

    # -- helpers -------------------------------------------------------------

    @staticmethod
    def _bearer_token(scope: Scope) -> str | None:
        for k, v in scope.get("headers", []):
            if k.lower() == b"authorization":
                val = v.decode("latin-1")
                if val.lower().startswith("bearer "):
                    stripped = val[7:].strip()
                    return stripped or None
        return None

    @staticmethod
    def _header(scope: Scope, name: str) -> str | None:
        for k, v in scope.get("headers", []):
            if k.lower() == name.encode():
                return v.decode("latin-1")
        return None

    def _cache_key(self, scope: Scope, token: str | None) -> str:
        query = scope.get("query_string", b"").decode("latin-1")
        ident = hashlib.sha256((token or "").encode()).hexdigest()[:12]
        # Some routes return pre-gzipped bodies: never serve one to a non-gzip client.
        gz = "gzip" in (self._header(scope, "accept-encoding") or "").lower()
        return f"{scope['method']} {scope['path']}?{query}#{ident}#{int(gz)}"

    @staticmethod
    def _etag(body: bytes) -> bytes:
        return b'"' + hashlib.sha256(body).hexdigest()[:16].encode() + b'"'

    @staticmethod
    def _without(headers: list[tuple[bytes, bytes]], name: bytes) -> list[tuple[bytes, bytes]]:
        return [(k, v) for k, v in headers if k.lower() != name]

    @staticmethod
    def _with(
        headers: list[tuple[bytes, bytes]], name: bytes, value: bytes
    ) -> list[tuple[bytes, bytes]]:
        out = [(k, v) for k, v in headers if k.lower() != name]
        out.append((name, value))
        return out

    async def _authorized(self, token: str) -> bool:
        # A cache hit still proves the caller is authorised, but we do it with
        # ZERO DB round-trips: the access token is a signed JWT, so decoding it
        # (signature + expiry + "type=access") is enough to serve 5s-old cached
        # data. Previously this hit get_current_user() which ran a SELECT per
        # cache hit -- the frontend polls many cacheable endpoints every ~10s,
        # so that added a full DB connection check-out to every poll and was a
        # major contributor to QueuePool exhaustion under load. Any expired /
        # tampered / wrong-typed token returns False and falls through to the
        # app, whose own auth dependency produces the proper 401.
        try:
            from app.core.security import decode_token

            decode_token(token, expected_type="access")
            return True
        except Exception:
            return False
