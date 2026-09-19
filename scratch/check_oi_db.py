import asyncio
import os
import sys
from dotenv import load_dotenv

load_dotenv("apps/backend/.env")

from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text

async def check():
    db_url = os.getenv("DATABASE_URL")
    print(f"Connecting to {db_url}...")
    engine = create_async_engine(db_url)
    async with engine.connect() as conn:
        res = await conn.execute(text("SELECT DISTINCT trade_date FROM index_oi_summary_5m ORDER BY trade_date DESC;"))
        rows = res.fetchall()
        print("IndexOISummary5m distinct trade_dates:")
        for r in rows:
            print(" -", r[0])
            
        res2 = await conn.execute(text("SELECT COUNT(*) FROM index_oi_summary_5m WHERE trade_date = CURRENT_DATE;"))
        count_today = res2.scalar()
        print(f"Count of index_oi_summary_5m for today: {count_today}")

        res3 = await conn.execute(text("SELECT COUNT(*) FROM index_oi_summary_5m;"))
        count_total = res3.scalar()
        print(f"Total rows in index_oi_summary_5m: {count_total}")
    await engine.dispose()

if __name__ == "__main__":
    asyncio.run(check())
