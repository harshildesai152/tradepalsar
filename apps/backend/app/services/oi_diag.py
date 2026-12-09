"""TEMPORARY read-only diagnostic (Dec 2026): NIFTY 12:00->14:00 OI change vs Sensibull.

Logs, once per boot, per-bucket strike coverage and totals for NIFTY 50's
nearest expiry around 11:45-14:15 so gaps (missing strikes, zero sides) that
distort window changes can be seen. Reads only; remove after the fix.
"""
from __future__ import annotations

import asyncio
import logging
from collections import defaultdict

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
        sm = get_sessionmaker()
        async with sm() as s:
            rows = (await s.execute(
                select(models.IndexOIStrike5m.bucket, models.IndexOIStrike5m.expiry,
                       models.IndexOIStrike5m.strike, models.IndexOIStrike5m.call_oi,
                       models.IndexOIStrike5m.put_oi)
                .where(models.IndexOIStrike5m.index_name == index,
                       models.IndexOIStrike5m.trade_date == td)
            )).all()
        by = defaultdict(dict)
        for b, e, k, c, p in rows:
            by[(b.astimezone(IST).strftime("%H:%M"), e)][k] = (c, p)
        keys = sorted(by)
        for t, e in keys:
            if not ("11:45" <= t <= "14:15"):
                continue
            d = by[(t, e)]
            zc = sum(1 for c, p in d.values() if c <= 0)
            zp = sum(1 for c, p in d.values() if p <= 0)
            logger.warning("OIDIAG %s %s n=%d zero_call=%d zero_put=%d call=%.0f put=%.0f lo=%s hi=%s",
                           t, e, len(d), zc, zp, sum(c for c, _ in d.values()), sum(p for _, p in d.values()),
                           min(d) if d else None, max(d) if d else None)
        # 12:00 -> 14:00 per-strike: largest movers, and strikes in one bucket only
        for e in sorted({e for _, e in keys}):
            a, b = by.get(("12:00", e), {}), by.get(("14:00", e), {})
            if not a or not b:
                continue
            common = set(a) & set(b)
            dc = sum(b[k][0] - a[k][0] for k in common)
            dp = sum(b[k][1] - a[k][1] for k in common)
            logger.warning("OIDIAG win %s common=%d only12=%d only14=%d dcall=%.0f dput=%.0f",
                           e, len(common), len(set(a) - set(b)), len(set(b) - set(a)), dc, dp)
            movers = sorted(common, key=lambda k: -abs(b[k][1] - a[k][1]))[:6]
            logger.warning("OIDIAG put movers %s", [(k, round(a[k][1]), round(b[k][1])) for k in movers])
            zeros = [(k, a[k], b[k]) for k in common if (a[k][0] <= 0) != (b[k][0] <= 0) or (a[k][1] <= 0) != (b[k][1] <= 0)]
            logger.warning("OIDIAG side-zero flips %d: %s", len(zeros), zeros[:6])
    except Exception:
        logger.exception("OIDIAG failed")
