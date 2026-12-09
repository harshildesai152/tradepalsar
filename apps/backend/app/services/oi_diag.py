"""TEMPORARY read-only diagnostic (Dec 2026): when were NIFTY's 12:00 / 14:00 buckets read?

Logs, once per boot, each NIFTY 50 bucket's stored spot + totals and the
collection ledger (finished_at, status, note) around 11:54-12:09 and
13:39-14:12, to see how far a bucket's data lags its label. Reads only.
"""
from __future__ import annotations

import asyncio
import logging

logger = logging.getLogger("oi_diag")


async def run_once(app, orch, index: str = "NIFTY 50", delay_s: float = 45.0) -> None:
    await asyncio.sleep(delay_s)
    try:
        from sqlalchemy import select

        from app.core.timeframes import IST
        from app.db import models
        from app.db.repository import latest_index_oi_date
        from app.db.session import get_sessionmaker

        td = await latest_index_oi_date(index)

        def keep(t):
            return "11:54" <= t <= "12:09" or "13:39" <= t <= "14:12"

        sm = get_sessionmaker()
        async with sm() as s:
            summ = (await s.execute(
                select(models.IndexOISummary5m)
                .where(models.IndexOISummary5m.index_name == index,
                       models.IndexOISummary5m.trade_date == td)
                .order_by(models.IndexOISummary5m.bucket)
            )).scalars().all()
            led = (await s.execute(
                select(models.CollectionBucket)
                .where(models.CollectionBucket.trade_date == td,
                       models.CollectionBucket.job == "index_oi",
                       models.CollectionBucket.key == index)
                .order_by(models.CollectionBucket.bucket)
            )).scalars().all()
        for r in summ:
            t = r.bucket.astimezone(IST).strftime("%H:%M")
            if keep(t):
                logger.warning("OIDIAG sum %s spot=%.2f call=%.0f put=%.0f", t, r.spot, r.total_call_oi, r.total_put_oi)
        fmt = lambda d: d.astimezone(IST).strftime("%H:%M:%S") if d else None  # noqa: E731
        for r in led:
            t = r.bucket.astimezone(IST).strftime("%H:%M")
            if keep(t):
                logger.warning("OIDIAG led %s %s start=%s fin=%s rows=%s note=%s", t, r.status,
                               fmt(r.started_at), fmt(r.finished_at), r.rows_stored, r.note)
        missed = [r.bucket.astimezone(IST).strftime("%H:%M") for r in led if r.status != "complete"]
        logger.warning("OIDIAG not-complete buckets today (%d): %s", len(missed), missed[:40])
    except Exception:
        logger.exception("OIDIAG failed")
