import asyncio
import os
import sys

backend_dir = os.path.abspath("apps/backend")
sys.path.insert(0, backend_dir)
os.chdir(backend_dir)

from dotenv import load_dotenv
load_dotenv(".env")

from app.db.session import get_sessionmaker
from app.db.models import IndexOISummary5m
from sqlalchemy import select

async def check():
    sm = get_sessionmaker()
    async with sm() as session:
        rows = (await session.execute(
            select(IndexOISummary5m.bucket, IndexOISummary5m.trade_date, IndexOISummary5m.expiry)
            .where(IndexOISummary5m.index_name == "NIFTY 50")
            .order_by(IndexOISummary5m.bucket)
            .limit(20)
        )).all()
        print(f"Total sample rows found: {len(rows)}")
        for r in rows:
            print("Bucket:", r.bucket, "Type:", type(r.bucket), "TradeDate:", r.trade_date, "Expiry:", r.expiry)

if __name__ == "__main__":
    asyncio.run(check())
