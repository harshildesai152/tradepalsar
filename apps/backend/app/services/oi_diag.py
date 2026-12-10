"""TEMPORARY read-only diagnostic (Dec 2026): NIFTY 25850 previous close vs Sensibull.

Logs, once per boot, yesterday's last stored rows, the official prev-close
stored for today, the prev-close the read path uses, and today's rows for
NIFTY 50 25850 (nearest expiry). Reads only; remove after the fix.
"""
from __future__ import annotations

import asyncio
import logging

logger = logging.getLogger("oi_diag")


async def run_once(app, orch, index: str = "NIFTY 50", strike: float = 25850.0, delay_s: float = 45.0) -> None:
    await asyncio.sleep(delay_s)
    try:
        from datetime import datetime

        from sqlalchemy import select

        from app.core.timeframes import IST
        from app.db import models
        from app.db.repository import load_index_prev_close_oi, load_official_prev_close
        from app.db.session import get_sessionmaker

        today = datetime.now(IST).date()
        sm = get_sessionmaker()
        async with sm() as s:
            rows = (await s.execute(
                select(models.IndexOIStrike5m)
                .where(models.IndexOIStrike5m.index_name == index,
                       models.IndexOIStrike5m.strike == strike,
                       models.IndexOIStrike5m.trade_date >= today.replace(day=max(1, today.day - 4)))
                .order_by(models.IndexOIStrike5m.bucket)
            )).scalars().all()
        exps = sorted({r.expiry for r in rows})
        for r in rows:
            t = r.bucket.astimezone(IST)
            hm = t.strftime("%H:%M")
            if (t.date() < today and hm >= "15:24") or (t.date() == today and (hm <= "09:24" or "11:24" <= hm <= "11:36")):
                logger.warning("OIDIAG row %s %s exp=%s call=%.0f put=%.0f cchg=%.0f pchg=%.0f", t.date(), hm,
                               r.expiry, r.call_oi, r.put_oi, r.call_oi_change, r.put_oi_change)
        for e in exps:
            off = await load_official_prev_close(index, e, today)
            o = (off or {}).get("strikes", {}).get(strike)
            pc = await load_index_prev_close_oi(index, e, today)
            p = (pc or {}).get("strikes", {}).get(strike)
            logger.warning("OIDIAG prevclose exp=%s official=%s (day=%s) used=%s source=%s bucket=%s", e, o,
                           (off or {}).get("day"), p, (pc or {}).get("source"), (pc or {}).get("bucket"))
    except Exception:
        logger.exception("OIDIAG failed")
