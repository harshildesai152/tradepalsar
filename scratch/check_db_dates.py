import asyncio
import os
import sys

backend_dir = os.path.abspath("apps/backend")
sys.path.insert(0, backend_dir)
os.chdir(backend_dir)

from dotenv import load_dotenv
load_dotenv(".env")

from app.db.session import get_sessionmaker
from app.db.models import IndexOISummary5m, IndexOIStrike5m
from sqlalchemy import select, func

async def check():
    sm = get_sessionmaker()
    async with sm() as session:
        dates_summary = (await session.execute(
            select(IndexOISummary5m.trade_date, func.count().label("cnt"))
            .group_by(IndexOISummary5m.trade_date)
            .order_by(IndexOISummary5m.trade_date.desc())
        )).all()
        print("Summary trade_dates in DB:", dates_summary)

        dates_strikes = (await session.execute(
            select(IndexOIStrike5m.trade_date, func.count().label("cnt"))
            .group_by(IndexOIStrike5m.trade_date)
            .order_by(IndexOIStrike5m.trade_date.desc())
        )).all()
        print("Strike trade_dates in DB:", dates_strikes)

if __name__ == "__main__":
    asyncio.run(check())
