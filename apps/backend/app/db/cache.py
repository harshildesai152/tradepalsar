"""Optional Redis cache for the OI history endpoint.

The /api/oi-analytics/{index}/history response is index-scoped (not user-scoped),
so ONE cached entry can serve every user. Caching it in Redis means repeat reads —
the 100k-user case — never touch the DB or (worse) trigger the slow Angel live-fetch
fallback.

Graceful by design: Redis is entirely optional. If `redis_url` is empty, or the
client fails to connect, or any op raises, we log once and fall through to compute —
a Redis outage must never make the history endpoint fail or slow down. Every
operation is wrapped in a hard timeout so even a blackholed host degrades in a
couple of seconds, never hangs the request.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from app.core.config import get_settings

logger = logging.getLogger(__name__)

# Strips redis://user:pass@ from exception messages so a connection error that
# embeds the URL never leaks credentials into the log.
import re as _re

_URL_USERINFO_RE = _re.compile(r"(redis(?:s)?://)([^/@\s]+@)")


def _scrub(text: str) -> str:
    return _URL_USERINFO_RE.sub(r"\1<redacted>@", text)

_client: Any = None          # redis.asyncio client, created lazily
_warned: bool = False        # log a Redis failure only once, not per request
_active: bool = False        # True once a Redis op has succeed this process; drives MISS logging

# Hard cap on any single Redis operation. A slower local Redis (e.g. the Windows
# 5.0 build) occasionally takes >1s on first connect, so this is generous enough
# to succeed against a healthy server while still degrading fast on a dead one.
_OP_TIMEOUT = 4.0


def _get_client():
    """Return the shared redis.asyncio client, or None if Redis is disabled."""
    global _client
    url = get_settings().redis_url
    if not url:
        return None
    if _client is None:
        try:
            import redis.asyncio as redis_async

            # NOTE: no socket_connect_timeout/socket_timeout here. On Windows the
            # native Redis 5.0 build fails to connect when a socket_connect_timeout
            # is set (even 2s), while the same connect succeeds with no timeout.
            # Instead _run() bounds the WHOLE operation with asyncio.wait_for, which
            # gives the same degradation guarantee without disturbing redis-py's
            # connection internals.
            #
            # protocol=2 (RESP2): newer redis-py (>=8) defaults to RESP3, which
            # Redis <=6 (incl. the common Windows 5.0 build) can't answer (no
            # HELLO 3 / CLIENT SETINFO), so we MUST pin protocol=2 there. But
            # redis-py 4.x/5.x has NO `protocol` kwarg on its connection class --
            # passing it raises TypeError at the first command -- and RESP2 is
            # already its default. Detect support and omit the kwarg when absent.
            try:
                from redis.asyncio.connection import AbstractConnection as _Conn
                from inspect import signature as _sig

                _protocol_ok = "protocol" in _sig(_Conn.__init__).parameters
            except Exception:
                _protocol_ok = False

            if _protocol_ok:
                _client = redis_async.from_url(url, decode_responses=True, protocol=2)
            else:
                _client = redis_async.from_url(url, decode_responses=True)
        except Exception as exc:
            _warn_once("redis client setup failed; OI history cache disabled", exc)
            return None
    return _client


async def _run(client_op):
    """Run a redis coroutine under a hard timeout.

    On failure/timeout the client is closed and reset so a broken or half-open
    connection is rebuilt (or re-noticed) on the next call instead of failing
    forever. Returns the op's result, or None when it failed. The first failure
    logs the real exception type + message so a misconfig is diagnosable, not
    hidden behind a generic "degraded" line.
    """
    global _client, _active
    try:
        result = await asyncio.wait_for(client_op, timeout=_OP_TIMEOUT)
        _active = True
        return result
    except Exception as exc:
        _warn_once("Redis op failed; cache degraded until next call", exc)
        _active = False
        if _client is not None:
            await _close_client(_client)
            _client = None
        return None


async def _close_client(client: Any) -> None:
    """Close a redis client across redis-py versions (aclose on >=8, close on 4.x)."""
    close = getattr(client, "aclose", None) or getattr(client, "close", None)
    if close is None:
        return
    try:
        result = close()
        if asyncio.iscoroutine(result):
            await result
    except Exception:
        pass


def _warn_once(msg: str, exc: Exception | None = None) -> None:
    """Log a Redis failure only once (_warned), including a real exception."""
    global _warned
    if not _warned:
        _warned = True
        if exc is not None:
            logger.warning("%s -- %s: %s", msg, type(exc).__name__, _scrub(str(exc)))
        else:
            logger.warning(msg)


async def ping_oi_history_cache() -> tuple[bool, str]:
    """Check Redis connectivity once at startup.

    Returns (ok, detail): ok=False when Redis is disabled, unreachable, or the
    import is missing -- nothing here raises, so startup never fails because of
    Redis. detail is a short human string for the startup log.
    """
    url = get_settings().redis_url
    if not url:
        return False, "REDIS_URL not set -- OI history cache disabled (history will compute fresh; collector still fills the DB)"
    # Diagnosability: show the URL (credentials scrubbed) and which client we
    # built, so startup failures are self-explanatory instead of a bare "degraded".
    logger.info("Redis URL: %s", _scrub(url))
    client = _get_client()
    if client is None:
        return False, "could not create redis client -- cache disabled"
    logger.info("Redis client type: %s", type(client).__name__)

    # First connect on the Windows-local Redis 5.0 build is slow (~2s), and
    # under startup load it can exceed _run's 4s budget and produce a false
    # "unreachable". Startup is the one place a couple extra seconds is fine, so
    # retry the ping once before declaring Redis down.
    for attempt in range(2):
        pong = await _run(client.ping())
        if pong is True:
            return True, "Redis connected -- OI history responses served from cache"
    return False, "Redis unreachable at startup -- degraded to compute (history still works, just uncached)"


def oi_history_cache_active() -> bool:
    """True once a Redis op has succeeded in this process.

    Lets the history route log a truthful MISS (Redis up, value absent), as
    opposed to a misleading one when Redis is disabled/unreachable.
    """
    return _active


async def get_oi_history(key: str) -> dict | None:
    """Return the cached history payload for `key`, or None on miss / Redis down."""
    client = _get_client()
    if client is None:
        return None
    raw = await _run(client.get(key))
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except Exception:
        _warn_once("Redis returned unparseable payload; treating as miss")
        return None


async def set_oi_history(key: str, value: dict, ttl: int) -> None:
    """Store a computed history payload under `key` with the given TTL (seconds)."""
    client = _get_client()
    if client is None:
        return
    await _run(client.set(key, json.dumps(value), ex=ttl))


# --- per-bucket cache -------------------------------------------------------
# Whole-payload caching (get/set_oi_history above) keys on the ENTIRE request,
# including the current bucket. So a request at 11:37 has a different key from
# one at 11:34 and misses completely -- re-reading the whole day from Postgres
# even though only one new 5-min bucket appeared.
#
# Bucket-level entries fix that. One key per (index, date, expiry, bucket), so a
# later request reuses every bucket it already has and pays only for the new
# ones. Buckets are immutable once the market moves past them, which is what
# makes this safe to cache for a long TTL.


def bucket_key(index: str, trade_date: str, expiry: str, bucket_iso: str, *, strikes: bool) -> str:
    """Key for one cached bucket. Strike rows are a separate keyspace so a
    summary-only request never pays to transfer them."""
    kind = "s" if strikes else "m"
    return f"oi_bucket:{kind}:{index}:{trade_date}:{expiry}:{bucket_iso}"


async def get_buckets(keys: list[str]) -> dict[str, dict]:
    """Fetch many buckets in ONE round-trip. Missing keys are simply absent.

    MGET rather than a loop of GETs: with ~76 buckets a day, per-key round-trips
    would cost more than the Postgres query this is meant to avoid.
    """
    if not keys:
        return {}
    client = _get_client()
    if client is None:
        return {}
    raw = await _run(client.mget(keys))
    if not raw:
        return {}
    out: dict[str, dict] = {}
    for key, value in zip(keys, raw):
        if value is None:
            continue
        try:
            out[key] = json.loads(value)
        except Exception:
            _warn_once("Redis returned an unparseable bucket; treating as miss")
    return out


async def set_buckets(entries: dict[str, dict], ttl: int) -> None:
    """Store many buckets in ONE pipelined round-trip."""
    if not entries:
        return
    client = _get_client()
    if client is None:
        return

    async def _do() -> None:
        pipe = client.pipeline(transaction=False)
        for key, value in entries.items():
            pipe.set(key, json.dumps(value), ex=ttl)
        await pipe.execute()

    await _run(_do())


async def invalidate_buckets(index: str, trade_date: str) -> int:
    """Drop every cached bucket for one index/day (used after a backfill)."""
    client = _get_client()
    if client is None:
        return 0

    async def _do() -> int:
        deleted = 0
        for kind in ("m", "s"):
            async for k in client.scan_iter(match=f"oi_bucket:{kind}:{index}:{trade_date}:*"):
                await client.delete(k)
                deleted += 1
        return deleted

    return await _run(_do()) or 0


def snapshot_key(index: str) -> str:
    """Key for one index's latest resolved chain snapshot."""
    return f"oi_snapshot:{index}"


async def get_snapshot(index: str) -> dict | None:
    client = _get_client()
    if client is None:
        return None
    raw = await _run(client.get(snapshot_key(index)))
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except Exception:
        _warn_once("Redis returned an unparseable snapshot; treating as miss")
        return None


async def set_snapshot(index: str, value: dict, ttl: int) -> None:
    client = _get_client()
    if client is None:
        return
    await _run(client.set(snapshot_key(index), json.dumps(value), ex=ttl))


async def invalidate_oi_history(index: str, expiry: str) -> int:
    """Delete cached history entries for `index` that reference `expiry`.

    Used by the background OI backfill after it persists a previously-missing
    expiry, so the next request doesn't serve a stale cached response that
    omitted it. Scans only the `oi_history:{index}:*` key space (small). Returns
    the number of keys deleted; 0 when Redis is disabled or nothing matched.
    """
    client = _get_client()
    if client is None:
        return 0
    prefix = f"oi_history:{index}:"

    async def _do() -> int:
        deleted = 0
        async for k in client.scan_iter(match=prefix + "*"):
            if expiry in k:
                await client.delete(k)
                deleted += 1
        return deleted

    n = await _run(_do())
    if n:
        logger.info(
            "OI backfill: invalidated %d Redis cache key(s) for %s %s", n, index, expiry
        )
    return n or 0


async def aclose_oi_history_cache() -> None:
    """Close the Redis client on app shutdown (no-op if never opened)."""
    global _client
    if _client is not None:
        await _close_client(_client)
        _client = None