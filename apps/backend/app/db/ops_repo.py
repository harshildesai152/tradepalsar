"""Persistence for the Angel collection ledger (request log, buckets, retries).

Kept apart from repository.py: these tables describe HOW data was collected,
not the market data itself. Every function is best-effort -- a ledger write
failure is logged and never breaks a collection.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

from sqlalchemy import delete, func, select

from app.core.timeframes import IST
from app.db import models
from app.db.repository import _upsert_stmt
from app.db.session import get_sessionmaker

logger = logging.getLogger(__name__)

FAILED_FETCH_MAX = 2000  # bounded queue: oldest pending rows are dropped past this
_STATUS_RANK = {"missed": 0, "partial": 1, "complete": 2}


async def save_request_log(rows: list[dict]) -> int:
    """Upsert per-minute aggregates from the router (adds to existing counts)."""
    if not rows:
        return 0
    sm = get_sessionmaker()
    async with sm() as session:
        for r in rows:
            stmt, idx = _upsert_stmt(models.AngelRequestLog, ["minute", "account", "endpoint", "status"])
            stmt = stmt.values(**r)
            stmt = stmt.on_conflict_do_update(
                index_elements=idx,
                set_={"count": models.AngelRequestLog.count + stmt.excluded.count,
                      "p95_ms": stmt.excluded.p95_ms},
            )
            await session.execute(stmt)
        await session.commit()
    return len(rows)


async def get_bucket(job: str, key: str, bucket: datetime):
    sm = get_sessionmaker()
    async with sm() as session:
        return (await session.execute(
            select(models.CollectionBucket).where(
                models.CollectionBucket.job == job,
                models.CollectionBucket.key == key,
                models.CollectionBucket.bucket == bucket,
            )
        )).scalar_one_or_none()


async def newer_complete_exists(job: str, key: str, bucket: datetime, collected_at: datetime) -> bool:
    """True when this bucket already holds a complete write collected later
    than `collected_at` -- an older response must not overwrite it."""
    try:
        row = await get_bucket(job, key, bucket)
    except Exception:
        logger.debug("ledger read failed", exc_info=True)
        return False
    if not (row and row.status == "complete" and row.finished_at):
        return False
    try:
        return row.finished_at > collected_at
    except TypeError:  # SQLite returns naive datetimes
        return row.finished_at > collected_at.replace(tzinfo=None)


async def record_bucket(
    job: str,
    key: str,
    bucket: datetime,
    status: str,
    rows_stored: int = 0,
    started_at: datetime | None = None,
    finished_at: datetime | None = None,
    note: str = "",
) -> None:
    """Upsert one ledger row. A better status never gets downgraded
    (complete > partial > missed), so a late 'missed' can't erase a success."""
    try:
        existing = await get_bucket(job, key, bucket)
        if existing and _STATUS_RANK.get(existing.status, 0) > _STATUS_RANK.get(status, 0):
            return
        values = dict(
            trade_date=bucket.astimezone(IST).date(),
            job=job, key=key[:48], bucket=bucket, status=status,
            rows_stored=int(rows_stored), started_at=started_at,
            finished_at=finished_at or datetime.now(IST), note=note[:200],
        )
        sm = get_sessionmaker()
        async with sm() as session:
            stmt, idx = _upsert_stmt(models.CollectionBucket, ["job", "key", "bucket"])
            stmt = stmt.values(**values).on_conflict_do_update(
                index_elements=idx,
                set_={k: values[k] for k in ("status", "rows_stored", "started_at", "finished_at", "note")},
            )
            await session.execute(stmt)
            await session.commit()
    except Exception:
        logger.warning("collection ledger write failed for %s/%s @ %s", job, key, bucket, exc_info=True)


async def record_complete(job: str, keys: list[str], bucket: datetime, rows_stored: int = 1) -> None:
    """record_bucket(..., "complete") for many keys of one bucket in ONE statement.

    "complete" is the top status, so nothing can be downgraded and no row has to
    be read first. The stock-OI sweep used to do a read + a write + a commit per
    stock, 200+ round trips per pass.
    """
    if not keys:
        return
    now = datetime.now(IST)
    try:
        sm = get_sessionmaker()
        async with sm() as session:
            stmt, idx = _upsert_stmt(models.CollectionBucket, ["job", "key", "bucket"])
            stmt = stmt.values([
                dict(trade_date=bucket.astimezone(IST).date(), job=job, key=k[:48], bucket=bucket,
                     status="complete", rows_stored=int(rows_stored), started_at=None,
                     finished_at=now, note="")
                for k in dict.fromkeys(keys)
            ])
            stmt = stmt.on_conflict_do_update(
                index_elements=idx,
                set_={k: getattr(stmt.excluded, k)
                      for k in ("status", "rows_stored", "started_at", "finished_at", "note")},
            )
            await session.execute(stmt)
            await session.commit()
    except Exception:
        logger.warning("collection ledger write failed for %s (%d keys) @ %s", job, len(keys), bucket, exc_info=True)


async def recent_keys(job: str, day: date, limit: int = 10) -> list[str]:
    """Keys (symbols) `job` wrote on `day`, oldest last write first.

    Used to restore the Stock OI focus tier after a restart, so a stock that
    was being collected every minute keeps being collected.
    """
    sm = get_sessionmaker()
    async with sm() as session:
        last = func.max(models.CollectionBucket.bucket)
        rows = (await session.execute(
            select(models.CollectionBucket.key, last)
            .where(models.CollectionBucket.job == job, models.CollectionBucket.trade_date == day)
            .group_by(models.CollectionBucket.key)
            .order_by(last.desc())
            .limit(limit)
        )).all()
    return [k for k, _ in reversed(rows)]


async def bucket_summary(day: date) -> dict:
    """Counts per job x status for `day`, plus the missed/partial rows."""
    sm = get_sessionmaker()
    async with sm() as session:
        counts = (await session.execute(
            select(models.CollectionBucket.job, models.CollectionBucket.status, func.count())
            .where(models.CollectionBucket.trade_date == day)
            .group_by(models.CollectionBucket.job, models.CollectionBucket.status)
        )).all()
        gaps = (await session.execute(
            select(models.CollectionBucket)
            .where(models.CollectionBucket.trade_date == day,
                   models.CollectionBucket.status != "complete")
            .order_by(models.CollectionBucket.bucket.desc()).limit(200)
        )).scalars().all()
    by_job: dict[str, dict[str, int]] = {}
    for job, status, n in counts:
        by_job.setdefault(job, {})[status] = int(n)
    return {
        "date": day.isoformat(),
        "jobs": by_job,
        "gaps": [
            {"job": g.job, "key": g.key, "bucket": g.bucket.astimezone(IST).strftime("%H:%M"),
             "status": g.status, "note": g.note}
            for g in gaps
        ],
    }


async def request_log_summary(since: datetime) -> list[dict]:
    """Calls per account x endpoint x status since `since` (from the log)."""
    sm = get_sessionmaker()
    async with sm() as session:
        rows = (await session.execute(
            select(models.AngelRequestLog.account, models.AngelRequestLog.endpoint,
                   models.AngelRequestLog.status, func.sum(models.AngelRequestLog.count))
            .where(models.AngelRequestLog.minute >= since)
            .group_by(models.AngelRequestLog.account, models.AngelRequestLog.endpoint,
                      models.AngelRequestLog.status)
        )).all()
    return [{"account": a, "endpoint": e, "status": s, "count": int(n or 0)} for a, e, s, n in rows]


async def add_failed_fetch(kind: str, symbol: str, frm: datetime, to: datetime, error: str) -> None:
    try:
        sm = get_sessionmaker()
        async with sm() as session:
            stmt, idx = _upsert_stmt(models.FailedFetch, ["kind", "symbol", "from_dt", "to_dt"])
            values = dict(created_at=datetime.now(IST), kind=kind, symbol=symbol,
                          from_dt=frm, to_dt=to, attempts=0, last_error=error[:200], done=False)
            stmt = stmt.values(**values).on_conflict_do_update(
                index_elements=idx, set_={"last_error": values["last_error"], "done": False},
            )
            await session.execute(stmt)
            await session.commit()
    except Exception:
        logger.warning("failed-fetch enqueue failed for %s", symbol, exc_info=True)


async def pending_failed_fetches(kind: str, max_attempts: int, limit: int = 50) -> list:
    sm = get_sessionmaker()
    async with sm() as session:
        return (await session.execute(
            select(models.FailedFetch)
            .where(models.FailedFetch.kind == kind, models.FailedFetch.done.is_(False),
                   models.FailedFetch.attempts < max_attempts)
            .order_by(models.FailedFetch.created_at).limit(limit)
        )).scalars().all()


async def update_failed_fetch(row_id: int, *, done: bool, error: str = "") -> None:
    sm = get_sessionmaker()
    async with sm() as session:
        row = await session.get(models.FailedFetch, row_id)
        if row is None:
            return
        row.attempts = (row.attempts or 0) + 1
        row.done = done
        if error:
            row.last_error = error[:200]
        await session.commit()


async def failed_fetch_counts() -> dict:
    sm = get_sessionmaker()
    async with sm() as session:
        rows = (await session.execute(
            select(models.FailedFetch.done, func.count()).group_by(models.FailedFetch.done)
        )).all()
    return {("done" if d else "pending"): int(n) for d, n in rows}


async def prune(now: datetime | None = None) -> None:
    """Retention: request log 14 days, ledger 30 days, retry queue bounded."""
    now = now or datetime.now(IST)
    sm = get_sessionmaker()
    try:
        async with sm() as session:
            await session.execute(delete(models.AngelRequestLog).where(
                models.AngelRequestLog.minute < now - timedelta(days=14)))
            await session.execute(delete(models.CollectionBucket).where(
                models.CollectionBucket.trade_date < (now - timedelta(days=30)).date()))
            await session.execute(delete(models.FailedFetch).where(
                models.FailedFetch.done.is_(True),
                models.FailedFetch.created_at < now - timedelta(days=2)))
            pending = (await session.execute(
                select(models.FailedFetch.id).where(models.FailedFetch.done.is_(False))
                .order_by(models.FailedFetch.created_at.desc()).offset(FAILED_FETCH_MAX)
            )).scalars().all()
            if pending:
                await session.execute(delete(models.FailedFetch).where(models.FailedFetch.id.in_(pending)))
            await session.commit()
    except Exception:
        logger.warning("ops ledger prune failed", exc_info=True)


async def freshness(now: datetime | None = None) -> dict:
    """Seconds since the newest stored row per page dataset (today)."""
    now = now or datetime.now(IST)
    today = now.date()
    out: dict[str, float | None] = {}
    sm = get_sessionmaker()
    async with sm() as session:
        for name, model, col in (
            ("candles", models.Candle1m, models.Candle1m.start),
            ("index_oi", models.IndexOIStrike5m, models.IndexOIStrike5m.bucket),
            ("stock_oi", models.StockOptionOI, models.StockOptionOI.bucket),
        ):
            try:
                ts = (await session.execute(
                    select(func.max(col)).where(model.trade_date == today)
                )).scalar()
                out[name] = round((now - ts).total_seconds(), 0) if ts else None
            except Exception:
                out[name] = None
    return out
