import asyncio
import os
import sys
from datetime import date

backend_dir = os.path.abspath("apps/backend")
sys.path.insert(0, backend_dir)
os.chdir(backend_dir)

from dotenv import load_dotenv
load_dotenv(".env")

from app.db.session import get_sessionmaker
from app.db.models import IndexOISummary5m, IndexOIStrike5m, AppLog
from sqlalchemy import select, func, text

async def check():
    sm = get_sessionmaker()
    today = date(2026, 10, 5)
    async with sm() as session:
        print("=== IndexOISummary5m (NIFTY 50) Buckets Today ===")
        res = await session.execute(
            select(IndexOISummary5m)
            .where(IndexOISummary5m.trade_date == today, IndexOISummary5m.index_name == "NIFTY 50")
            .order_by(IndexOISummary5m.bucket)
        )
        summaries = res.scalars().all()
        print(f"Total NIFTY 50 Summary rows: {len(summaries)}")
        for s in summaries:
            ist_time = s.bucket.astimezone().strftime("%Y-%m-%d %H:%M:%S %z") if s.bucket.tzinfo else s.bucket
            print(f"UTC: {s.bucket} | IST: {ist_time} | Expiry: {s.expiry} | Spot: {s.spot} | CallOI: {s.total_call_oi} | PutOI: {s.total_put_oi}")

        print("\n=== All Index Summaries for Bucket 09:42 IST (04:12 UTC) Today ===")
        from datetime import datetime, timezone
        target_bucket = datetime(2026, 10, 5, 4, 12, 0, tzinfo=timezone.utc)
        res_42 = await session.execute(
            select(IndexOISummary5m)
            .where(IndexOISummary5m.trade_date == today, IndexOISummary5m.bucket == target_bucket)
        )
        rows_42 = res_42.scalars().all()
        print(f"Total rows for 09:42 IST: {len(rows_42)}")
        for r in rows_42:
            print(f"Index: {r.index_name} | Expiry: {r.expiry} | Spot: {r.spot}")

if __name__ == "__main__":
    asyncio.run(check())

