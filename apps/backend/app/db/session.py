"""Async SQLAlchemy engine + session factory.

Provider-agnostic: the same code targets Neon Postgres (asyncpg) in production
and SQLite (aiosqlite) locally / in tests, switched purely by DATABASE_URL.
"""

from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def _make_engine() -> AsyncEngine:
    url = get_settings().database_url
    # Neon's pooled endpoint works fine with SQLAlchemy's own pool; keep it
    # modest and recycle connections so idle Neon branches don't drop us.
    kwargs: dict = {"pool_pre_ping": True}
    if url.startswith("postgresql"):
        # Candle writes are batched, so a small pool is plenty. pool_timeout=10
        # fails fast instead of hanging 30s if the pool is momentarily busy.
        #
        # Sized up from 5/10 after prod saw QueuePool exhaustion: the app's
        # scheduler persist writes + background OI/analytics refreshes + the
        # frontend's overlapping cacheable polls hold far more than 15
        # connections at once (a pool timeout surfaced as 500s on /auth/login
        # even though login itself is one tiny query). 10 + 20 = 30 in play is
        # comfortably inside Neon's per-branch connection limit; pool_timeout=30
        # also lets transient write bursts breathe instead of failing fast.
        #
        # Dev/local: use smaller pool, shorter timeout to fail fast if DB is down
        import os
        is_local = "localhost" in url or "127.0.0.1" in url
        if is_local:
            kwargs.update(
                pool_size=5,
                max_overflow=5,
                pool_recycle=180,
                pool_timeout=10,  # fail fast locally
            )
        else:
            kwargs.update(
                pool_size=10,
                max_overflow=20,
                pool_recycle=300,
                pool_timeout=30,
            )
    return create_async_engine(url, **kwargs)


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = _make_engine()
    return _engine


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    global _sessionmaker
    if _sessionmaker is None:
        _sessionmaker = async_sessionmaker(get_engine(), expire_on_commit=False)
    return _sessionmaker


async def init_models() -> None:
    """Create all tables if they don't exist (bootstrap; Alembic for prod migrations).

    Importing models is guarded so re-invocation (e.g. across tests) does not
    attempt to redefine tables on the shared Base.metadata.
    """
    import importlib

    import app.db.models as models_mod  # noqa: F401  -- register mappers once

    importlib.import_module(models_mod.__name__)

    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # create_all never ALTERs an existing table, so additive columns shipped
        # after a table first went live must be backfilled explicitly. Keep this
        # list of idempotent ADD COLUMN IF NOT EXISTS statements for Postgres
        # (prod); on SQLite the fresh create_all already has the column so we
        # skip. This is the lightweight stand-in until Alembic is wired up.
        if engine.dialect.name == "postgresql":
            from sqlalchemy import text

            additive = [
                "ALTER TABLE cz_event ADD COLUMN IF NOT EXISTS last_seen_time TIMESTAMPTZ",
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS is_admin BOOLEAN DEFAULT FALSE",
                # Auth hardening (Dec 2026): session version + login lockout
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 0",
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS failed_logins INTEGER NOT NULL DEFAULT 0",
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS locked_until TIMESTAMPTZ",
                # Subscription plan (Account page). Existing rows become "free",
                # which is accurate: no account has ever been billed.
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS plan VARCHAR(20) DEFAULT 'free'",
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS plan_started_at TIMESTAMPTZ",
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS plan_expires_at TIMESTAMPTZ",
                "UPDATE users SET plan = 'free' WHERE plan IS NULL",
                # Watchlist v2: multi-list support
                "ALTER TABLE watchlist ADD COLUMN IF NOT EXISTS "
                "watchlist_id INTEGER REFERENCES watchlists(id) ON DELETE CASCADE",
                "ALTER TABLE watchlist ADD COLUMN IF NOT EXISTS sort_order INTEGER DEFAULT 0",
                # INR value + expiry for stock option OI (stock + sectorial pages)
                "ALTER TABLE stock_option_oi ADD COLUMN IF NOT EXISTS call_val DOUBLE PRECISION DEFAULT 0",
                "ALTER TABLE stock_option_oi ADD COLUMN IF NOT EXISTS put_val DOUBLE PRECISION DEFAULT 0",
                "ALTER TABLE stock_option_oi ADD COLUMN IF NOT EXISTS expiry DATE",
                "ALTER TABLE stock_option_oi_baseline ADD COLUMN IF NOT EXISTS call_val DOUBLE PRECISION DEFAULT 0",
                "ALTER TABLE stock_option_oi_baseline ADD COLUMN IF NOT EXISTS put_val DOUBLE PRECISION DEFAULT 0",
                "ALTER TABLE stock_option_oi_baseline ADD COLUMN IF NOT EXISTS expiry DATE",
                # Per-strike OI + own spot/futures prices (Dec 2026 OI fix)
                "ALTER TABLE stock_option_oi ADD COLUMN IF NOT EXISTS strikes TEXT",
                "ALTER TABLE stock_option_oi ADD COLUMN IF NOT EXISTS spot DOUBLE PRECISION DEFAULT 0",
                "ALTER TABLE stock_option_oi ADD COLUMN IF NOT EXISTS spot_prev DOUBLE PRECISION DEFAULT 0",
                "ALTER TABLE stock_option_oi ADD COLUMN IF NOT EXISTS fut DOUBLE PRECISION DEFAULT 0",
                "ALTER TABLE stock_option_oi ADD COLUMN IF NOT EXISTS fut_prev DOUBLE PRECISION DEFAULT 0",
                "ALTER TABLE stock_option_oi_baseline ADD COLUMN IF NOT EXISTS strikes TEXT",
                "ALTER TABLE stock_option_oi_baseline ADD COLUMN IF NOT EXISTS source_bucket TIMESTAMPTZ",
                "ALTER TABLE stock_option_oi_baseline ADD COLUMN IF NOT EXISTS source VARCHAR(16)",
                "ALTER TABLE watchlist DROP CONSTRAINT IF EXISTS uq_watchlist_user_symbol",
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_watchlist_entry "
                "ON watchlist(watchlist_id, symbol) WHERE watchlist_id IS NOT NULL",
            ]
            for stmt in additive:
                await conn.execute(text(stmt))
            await _bootstrap_default_watchlists(conn)
        elif engine.dialect.name == "sqlite":
            # Local dev DBs created before the auth hardening lack these columns.
            from sqlalchemy import text

            cols = {r[1] for r in (await conn.execute(text("PRAGMA table_info(users)"))).fetchall()}
            for name, ddl in (
                ("token_version", "INTEGER NOT NULL DEFAULT 0"),
                ("failed_logins", "INTEGER NOT NULL DEFAULT 0"),
                ("locked_until", "DATETIME"),
            ):
                if cols and name not in cols:
                    await conn.execute(text(f"ALTER TABLE users ADD COLUMN {name} {ddl}"))
    logger.info("DB schema ensured (%s)", get_settings().database_url.split("@")[-1])


async def _bootstrap_default_watchlists(conn) -> None:
    """Create a default 'My Watchlist' for users who have legacy entries without watchlist_id."""
    from datetime import datetime, timezone
    from sqlalchemy import text

    rows = (
        await conn.execute(
            text("SELECT DISTINCT user_email FROM watchlist WHERE watchlist_id IS NULL")
        )
    ).fetchall()
    if not rows:
        return

    now = datetime.now(timezone.utc)
    for (email,) in rows:
        existing_id = (
            await conn.execute(
                text("SELECT id FROM watchlists WHERE user_email = :e AND is_default = TRUE"),
                {"e": email},
            )
        ).scalar_one_or_none()

        if existing_id is None:
            await conn.execute(
                text(
                    "INSERT INTO watchlists (user_email, name, is_default, sort_order, created_at) "
                    "VALUES (:e, 'My Watchlist', TRUE, 0, :now)"
                ),
                {"e": email, "now": now},
            )
            existing_id = (
                await conn.execute(
                    text("SELECT id FROM watchlists WHERE user_email = :e AND is_default = TRUE"),
                    {"e": email},
                )
            ).scalar_one()

        await conn.execute(
            text(
                "UPDATE watchlist SET watchlist_id = :wid "
                "WHERE user_email = :e AND watchlist_id IS NULL"
            ),
            {"wid": existing_id, "e": email},
        )

    logger.info("Bootstrapped default watchlists for %d user(s)", len(rows))


async def dispose_engine() -> None:
    global _engine, _sessionmaker
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _sessionmaker = None
