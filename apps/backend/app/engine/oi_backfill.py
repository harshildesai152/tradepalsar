"""Non-blocking OI history backfill (safety net, not primary collection).

The history endpoint must NEVER block the user's HTTP request on a live Angel
One fetch. Historically, when a requested expiry had no rows in PostgreSQL, the
route called `fetch_option_chain_multi` synchronously for every missing expiry
-- a 26-40s serial fetch inside the request path.

This module moves that work to the background:

  USER -> History API -> PostgreSQL/Redis -> immediate response (available data)
                                        \\-> enqueue (index, expiry) job
                                             -> fetch from Angel (budget-gated)
                                             -> persist to PostgreSQL
                                             -> invalidate the Redis history cache

Deduplication / cooldown:
  * `_inflight` set holds every (index, expiry) currently being fetched.
  * `_cooldown` records the monotonic timestamp of the last fetch per key, so a
    recently-fetched expiry is not refetched for COOLDOWN_SECONDS.
  * `enqueue_missing` is synchronous with no awaits between the check and the
    `_inflight.add`, so it runs atomically on the event loop -- 100 concurrent
    requests for the same missing (index, expiry) schedule exactly ONE job.

Rate-limit safety:
  * The fetch goes through the same `fetch_option_chain_multi` path (which uses
    the account pool), so no Angel rate limits are bypassed.
  * The job first waits (bounded) for REST headroom via `wait_for_rest_budget()` so
    a busy budget delays the job instead of dropping it.
  * On a rate-limit error the cooldown is cleared so the job can be re-scheduled.

This is a fallback only. The full-expiry collector (`collect_full_oi_history`)
remains the primary mechanism that keeps the DB warm during market hours.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from time import monotonic

from datetime import date as _date

from app.core.timeframes import IST, floor_to_bucket

logger = logging.getLogger(__name__)

# Minimum gap between refetches of the same (index, expiry). Long enough to stop
# a hot expiry from hammering Angel, short enough that data stays reasonably fresh.
COOLDOWN_SECONDS = 120

_inflight: set[tuple[str, str]] = set()
_cooldown: dict[tuple[str, str], float] = {}

# Per-day cache of the valid expiries per index, warmed in the BACKGROUND so the
# history route never blocks an HTTP request on an Angel scrip-master download.
# The route reads this cache; if it's cold it proceeds unfiltered (safe: DB reads
# are index-scoped and backfill fetches are per-index) and triggers a background
# warm instead of awaiting Angel.
_valid_expiries: dict[tuple[str, str], set] = {}
_valid_warming: set = set()


def warm_valid_expiries(app, index: str) -> None:
    """Kick off a background refresh of the valid-expiry cache for `index`.

    Non-blocking: returns immediately. Idempotent per (index, day); skips if the
    cache is already warm for today or a warm is already in flight.
    """
    key = (index, _date.today().isoformat())
    if key in _valid_expiries or key in _valid_warming:
        return
    _valid_warming.add(key)
    if not hasattr(app.state, "tasks"):
        app.state.tasks = []
    app.state.tasks.append(asyncio.create_task(_warm_valid(app, key)))


async def _warm_valid(app, key: tuple[str, str]) -> None:
    index, _ = key
    try:
        source = app.state.data_source
        exps = await source.get_available_expiries(index)
        _valid_expiries[key] = set(exps)
    except Exception:
        _valid_expiries.pop(key, None)
    finally:
        _valid_warming.discard(key)


def get_valid_expiries(index: str) -> set | None:
    """Valid expiries for `index` today, or None if the cache isn't warm yet."""
    return _valid_expiries.get((index, _date.today().isoformat()))


async def _invalidate_bucket_cache(index: str, bucket) -> None:
    """Clear per-bucket Redis keys for the day a backfill just touched."""
    try:
        from app.core.timeframes import IST
        from app.db.cache import invalidate_buckets

        await invalidate_buckets(index, bucket.astimezone(IST).date().isoformat())
    except Exception:
        logger.exception("bucket cache invalidation failed for %s", index)


async def fetch_and_persist(app, index: str, expiries: list[str]) -> dict | None:
    """Synchronously fetch the given expiries from Angel, persist them to the DB,
    and invalidate the Redis history cache for them.

    Used by the /history route when the DB has NO rows for a requested expiry, so
    the response can include freshly-fetched data instead of an empty result. This
    is the "if data is not in the DB, fetch it from Angel, store it, and show it"
    path. Returns the fetched chain dict, or None if Angel returned nothing (e.g.
    market closed / no live chain for that expiry).

    Budget-safe: it goes through the same fetch_option_chain_multi (shared REST
    gate), so no Angel rate limits are bypassed.
    """
    source = app.state.data_source
    orch = app.state.orchestrator
    try:
        spot = orch.indices.get(index, {}).get("ltp", 0.0)
        chain = await source.fetch_option_chain_multi(
            index, expiries, strikes_around=None, spot=spot
        )
        if not chain or not chain.get("strikes_by_expiry"):
            logger.info("OI fetch-and-persist: no chain data for %s %s", index, expiries)
            return None

        orch.update_oi_analytics(index, chain)

        from datetime import datetime

        from app.core.timeframes import IST

        now = datetime.now(IST)
        bucket = floor_to_bucket(now)
        from app.db import repository

        n = await repository.save_index_oi_5m(bucket, dict(orch.state.oi_analytics))
        logger.info(
            "OI fetch-and-persist: persisted %d rows incl %s %s @ %s",
            n, index, expiries, bucket.strftime("%H:%M"),
        )

        # Invalidate the Redis history cache for each fetched expiry so the next
        # request recomputes from the (now populated) DB instead of a stale empty
        # or partial cached payload.
        try:
            from app.db.cache import invalidate_oi_history

            for exp in expiries:
                await invalidate_oi_history(index, exp)
            # Also drop the per-bucket keys, or a freshly backfilled expiry
            # stays invisible behind cache entries written before it existed.
            await _invalidate_bucket_cache(index, bucket)
        except Exception:
            logger.exception("OI fetch-and-persist: Redis invalidation failed for %s %s", index, expiries)

        return chain
    except Exception as e:
        if getattr(e, "status_code", None) == 429 or "rate" in str(e).lower():
            logger.warning("OI fetch-and-persist: rate-limited for %s %s; deferring", index, expiries)
            return None
        logger.exception("OI fetch-and-persist failed for %s %s", index, expiries)
        return None


def enqueue_missing(app, index: str, missing: list[str]) -> int:
    """Schedule a background fetch for each missing expiry (dedup + cooldown).

    Synchronous and non-blocking: never awaits Angel inside the HTTP request.
    Returns how many NEW jobs were scheduled (0 if all were already in flight or
    fetched too recently). Jobs are registered on ``app.state.tasks`` so they are
    cancelled cleanly on shutdown like every other background task.
    """
    from app.core.app_settings import is_update_all_expiries_enabled

    scheduled = 0
    update_all = is_update_all_expiries_enabled()

    for expiry in missing:
        # When update_all_expiries is OFF, skip background fetches for non-nearest expiries
        if not update_all:
            valid_set = get_valid_expiries(index)
            if valid_set:
                from app.services.oi_expiries import _expiry_sort_key
                today = _date.today()
                future = sorted([e for e in valid_set if _expiry_sort_key(e).date() >= today], key=_expiry_sort_key)
                if future and expiry != future[0]:
                    logger.info("OI backfill: skipping non-nearest expiry %s for %s (update_all_expiries=OFF)", expiry, index)
                    continue

        key = (index, expiry)
        now = monotonic()
        if key in _inflight:
            continue  # already being fetched (dedup: 50 requests -> 1 job)
        if now - _cooldown.get(key, 0.0) < COOLDOWN_SECONDS:
            continue  # fetched recently; don't hammer Angel again
        _inflight.add(key)
        if not hasattr(app.state, "tasks"):
            app.state.tasks = []
        app.state.tasks.append(asyncio.create_task(_fetch_one(app, key)))
        scheduled += 1
    if scheduled:
        logger.info(
            "OI backfill: scheduled %d missing-expiry fetch job(s) for %s: %s",
            scheduled, index, missing,
        )
    return scheduled



async def _fetch_one(app, key: tuple[str, str]) -> None:
    """Fetch one missing expiry from Angel, persist it, invalidate Redis cache.

    Runs entirely in the background, outside any HTTP request.
    """
    index, expiry = key
    source = app.state.data_source
    orch = app.state.orchestrator
    try:
        # Respect the shared Angel REST budget -- never bypass rate limits. If
        # the budget is low, defer (leave the cooldown clear) so a later request
        # re-schedules this job instead of hammering a nearly-spent budget.
        # Wait (bounded) for headroom rather than deferring: the gate queues
        # calls, so going ahead only delays them; deferring lost the backfill.
        if hasattr(source, "wait_for_rest_budget"):
            await source.wait_for_rest_budget(max_wait=60.0)

        spot = orch.indices.get(index, {}).get("ltp", 0.0)
        chain = await source.fetch_option_chain_multi(
            index, [expiry], strikes_around=None, spot=spot
        )
        if not chain or not chain.get("strikes_by_expiry"):
            logger.warning("OI backfill: no chain data for %s %s", index, expiry)
            return

        # Fold the fetched expiry into the orchestrator's per-expiry state and
        # persist the whole dict on the current 3-min bucket (same upsert the
        # collector uses -- overlap is harmless, fresher rows win).
        orch.update_oi_analytics(index, chain)
        now = datetime.now(IST)
        bucket = floor_to_bucket(now)
        from app.db import repository

        n = await repository.save_index_oi_5m(bucket, dict(orch.state.oi_analytics))
        logger.info(
            "OI backfill: persisted %d index-OI rows incl %s %s @ %s",
            n, index, expiry, bucket.strftime("%H:%M"),
        )

        # Invalidate the Redis history cache for this index+expiry so the next
        # request doesn't serve a stale response that omitted the now-fetched
        # expiry.
        try:
            from app.db.cache import invalidate_oi_history

            await invalidate_oi_history(index, expiry)
            await _invalidate_bucket_cache(index, bucket)
        except Exception:
            logger.exception("OI backfill: Redis invalidation failed for %s %s", index, expiry)

        _cooldown[key] = monotonic()
    except Exception as e:
        # Rate-limited: clear cooldown so a later request can re-schedule; never
        # fail a user request because of this (we're already outside the request).
        if getattr(e, "status_code", None) == 429 or "rate" in str(e).lower():
            logger.warning("OI backfill: rate-limited for %s %s; deferring", index, expiry)
            return
        logger.exception("OI backfill failed for %s %s", index, expiry)
        _cooldown[key] = monotonic()
    finally:
        _inflight.discard(key)

