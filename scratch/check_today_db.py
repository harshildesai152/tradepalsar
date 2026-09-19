import asyncio
import os
import sys
from datetime import date, time

backend_dir = os.path.abspath("apps/backend")
sys.path.insert(0, backend_dir)
os.chdir(backend_dir)

from dotenv import load_dotenv
load_dotenv(".env")

from app.db.session import get_sessionmaker
from app.db.models import IndexOISummary5m, IndexOIStrike5m
from app.db.repository import load_index_oi_history
from app.core.timeframes import IST
from sqlalchemy import select, func

async def check():
    today = date(2026, 9, 18)
    sm = get_sessionmaker()
    async with sm() as session:
        # 1. Query all summary buckets for today
        summaries = (await session.execute(
            select(IndexOISummary5m)
            .where(IndexOISummary5m.trade_date == today)
            .order_by(IndexOISummary5m.index_name, IndexOISummary5m.bucket)
        )).scalars().all()

        print(f"--- TODAY ({today}) DB SUMMARY BUCKETS ---")
        print(f"Total IndexOISummary5m rows: {len(summaries)}")
        
        buckets_by_index = {}
        for s in summaries:
            ist_time = s.bucket.astimezone(IST).strftime("%H:%M")
            buckets_by_index.setdefault(s.index_name, []).append((ist_time, s.expiry, s.spot, s.pcr_oi))

        for idx_name, b_list in buckets_by_index.items():
            print(f"\nIndex: {idx_name} (Total rows: {len(b_list)})")
            unique_times = sorted(set(t[0] for t in b_list))
            print(f"Unique IST bucket times ({len(unique_times)}): {', '.join(unique_times)}")

        # 2. Check for duplicates in IndexOISummary5m (index_name, bucket, expiry)
        dup_summary = (await session.execute(
            select(
                IndexOISummary5m.index_name,
                IndexOISummary5m.bucket,
                IndexOISummary5m.expiry,
                func.count().label("cnt")
            )
            .where(IndexOISummary5m.trade_date == today)
            .group_by(IndexOISummary5m.index_name, IndexOISummary5m.bucket, IndexOISummary5m.expiry)
            .having(func.count() > 1)
        )).all()
        print(f"\nDuplicate Summary Rows for today: {len(dup_summary)}")
        for d in dup_summary:
            print("  DUPLICATE SUMMARY:", d)

        # 3. Check for duplicates in IndexOIStrike5m (index_name, bucket, expiry, strike)
        dup_strikes = (await session.execute(
            select(
                IndexOIStrike5m.index_name,
                IndexOIStrike5m.bucket,
                IndexOIStrike5m.expiry,
                IndexOIStrike5m.strike,
                func.count().label("cnt")
            )
            .where(IndexOIStrike5m.trade_date == today)
            .group_by(IndexOIStrike5m.index_name, IndexOIStrike5m.bucket, IndexOIStrike5m.expiry, IndexOIStrike5m.strike)
            .having(func.count() > 1)
        )).all()
        print(f"Duplicate Strike Rows for today: {len(dup_strikes)}")
        for d in dup_strikes:
            print("  DUPLICATE STRIKE:", d)

        # 4. Check strike sample data for NIFTY 50 at 09:15 vs 09:18 vs 09:21 vs 10:36
        nifty_strikes = (await session.execute(
            select(IndexOIStrike5m)
            .where(IndexOIStrike5m.index_name == "NIFTY 50", IndexOIStrike5m.trade_date == today)
            .order_by(IndexOIStrike5m.bucket, IndexOIStrike5m.strike)
            .limit(10)
        )).scalars().all()
        print(f"\nSample Strike Rows for NIFTY 50 on {today}: {len(nifty_strikes)}")
        for ns in nifty_strikes:
            b_ist = ns.bucket.astimezone(IST).strftime("%H:%M")
            print(f"  [{b_ist}] Expiry: {ns.expiry} Strike: {ns.strike} CE_OI: {ns.call_oi} PE_OI: {ns.put_oi} CE_Chg: {ns.call_oi_change} PE_Chg: {ns.put_oi_change}")

    # 5. Test history API endpoint function for 09:15 to 10:36
    print("\n--- TESTING load_index_oi_history from 09:15 to 10:36 ---")
    res = await load_index_oi_history("NIFTY 50", trade_date=today, from_time=time(9, 15), to_time=time(10, 36), include_strikes=True)
    print("Trade date:", res.get("trade_date"))
    print("Buckets count:", res.get("count"))
    res_summary = res.get("summary", [])
    returned_times = [s["bucket"].split("T")[1][:5] if "T" in s["bucket"] else s["bucket"][:5] for s in res_summary]
    print(f"Returned bucket times ({len(returned_times)}): {returned_times}")
    print(f"Total strike rows returned: {len(res.get('strikes', []))}")

if __name__ == "__main__":
    asyncio.run(check())
