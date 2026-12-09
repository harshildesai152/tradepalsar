"""TEMPORARY read-only diagnostic (Dec 2026): NIFTY 25900 OI vs Angel app.

The page showed 51.6 L put / 37.1 L call at 25900 (15DEC2026) while Angel's
own option chain showed 46.38 L / 33.49 L. This logs, once per boot, what the
database holds for that strike and what the read path hands the page, so the
layer that adds OI can be pinned down. Reads only; remove after the fix.
"""
from __future__ import annotations

import asyncio
import logging
from collections import Counter

logger = logging.getLogger("oi_diag")


async def run_once(app, orch, index: str = "NIFTY 50", strike: float = 25900.0, delay_s: float = 45.0) -> None:
    await asyncio.sleep(delay_s)
    try:
        from sqlalchemy import func, select

        from app.db import models
        from app.db.repository import latest_index_oi_date
        from app.db.session import get_sessionmaker
        from app.core.timeframes import IST

        td = await latest_index_oi_date(index)
        sm = get_sessionmaker()
        async with sm() as s:
            rows = (await s.execute(
                select(models.IndexOIStrike5m)
                .where(models.IndexOIStrike5m.index_name == index,
                       models.IndexOIStrike5m.trade_date == td,
                       models.IndexOIStrike5m.strike == strike)
                .order_by(models.IndexOIStrike5m.bucket)
            )).scalars().all()
            exp_counts = (await s.execute(
                select(models.IndexOIStrike5m.expiry, func.count())
                .where(models.IndexOIStrike5m.index_name == index,
                       models.IndexOIStrike5m.trade_date == td)
                .group_by(models.IndexOIStrike5m.expiry)
            )).all()
        logger.warning("OIDIAG db %s %s strike=%s rows=%d expiries=%s", index, td, strike, len(rows),
                       [(e, n) for e, n in exp_counts])
        for r in rows:
            t = r.bucket.astimezone(IST).strftime("%H:%M:%S")
            if t[:5] in ("09:15", "09:18", "09:21", "12:00", "15:24", "15:27", "15:30", "15:33", "15:36", "15:39", "15:40"):
                logger.warning("OIDIAG db row %s exp=%s call=%.0f put=%.0f cchg=%.0f pchg=%.0f",
                               t, r.expiry, r.call_oi, r.put_oi, r.call_oi_change, r.put_oi_change)
        dup = Counter((r.bucket, r.expiry) for r in rows)
        logger.warning("OIDIAG db duplicate (bucket,expiry) for strike: %s", [str(k) for k, n in dup.items() if n > 1][:5])

        # What the page's read path returns for the same strike.
        from app.services import oi_dashboard as svc
        exps = sorted({r.expiry for r in rows})
        for sel in [exps[:1], exps]:
            day = await svc._load_day(app, orch, index, list(sel), refresh=True)
            sb = day["prep"]["strikes_by"]
            for lab in ("09:18", "15:27", "15:36", "15:40"):
                hits = [x for x in sb.get(lab, []) if x["strike"] == strike]
                logger.warning("OIDIAG read sel=%s %s n=%d call=%s put=%s", sel, lab, len(hits),
                               [round(x["call_oi"]) for x in hits], [round(x["put_oi"]) for x in hits])
    except Exception:
        logger.exception("OIDIAG failed")
