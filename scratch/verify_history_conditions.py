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
    target_date = date(2026, 9, 17)
    sm = get_sessionmaker()
    async with sm() as session:
        # Condition 1: Check all buckets stored in DB for target_date
        summaries = (await session.execute(
            select(IndexOISummary5m)
            .where(IndexOISummary5m.trade_date == target_date)
            .order_by(IndexOISummary5m.index_name, IndexOISummary5m.bucket)
        )).scalars().all()

        print(f"=== DB CHECK FOR TRADING SESSION {target_date} ===")
        print(f"Total Summary Rows: {len(summaries)}")

        buckets_by_index = {}
        for s in summaries:
            ist_time = s.bucket.astimezone(IST).strftime("%H:%M")
            buckets_by_index.setdefault(s.index_name, []).append((ist_time, s.expiry, s.spot, s.pcr_oi))

        for idx_name, b_list in buckets_by_index.items():
            print(f"\nIndex: {idx_name} (Total summary rows: {len(b_list)})")
            unique_times = sorted(set(t[0] for t in b_list))
            print(f"Unique IST bucket times ({len(unique_times)}): {', '.join(unique_times)}")

        # Condition 2: Check for ANY duplicate rows
        dup_summary = (await session.execute(
            select(
                IndexOISummary5m.index_name,
                IndexOISummary5m.bucket,
                IndexOISummary5m.expiry,
                func.count().label("cnt")
            )
            .where(IndexOISummary5m.trade_date == target_date)
            .group_by(IndexOISummary5m.index_name, IndexOISummary5m.bucket, IndexOISummary5m.expiry)
            .having(func.count() > 1)
        )).all()

        dup_strikes = (await session.execute(
            select(
                IndexOIStrike5m.index_name,
                IndexOIStrike5m.bucket,
                IndexOIStrike5m.expiry,
                IndexOIStrike5m.strike,
                func.count().label("cnt")
            )
            .where(IndexOIStrike5m.trade_date == target_date)
            .group_by(IndexOIStrike5m.index_name, IndexOIStrike5m.bucket, IndexOIStrike5m.expiry, IndexOIStrike5m.strike)
            .having(func.count() > 1)
        )).all()

        print(f"\nDuplicate Summary Rows: {len(dup_summary)}")
        print(f"Duplicate Strike Rows: {len(dup_strikes)}")
        assert len(dup_summary) == 0, "Found duplicate summary rows!"
        assert len(dup_strikes) == 0, "Found duplicate strike rows!"
        print("-> CONFIRMED NO DUPLICATE DATA IN DB!")

        # Condition 3: Check genuine strike price data values for NIFTY 50
        strikes_sample = (await session.execute(
            select(IndexOIStrike5m)
            .where(IndexOIStrike5m.index_name == "NIFTY 50", IndexOIStrike5m.trade_date == target_date)
            .order_by(IndexOIStrike5m.bucket, IndexOIStrike5m.strike)
            .limit(10)
        )).scalars().all()
        print(f"\nSample Strike Rows for NIFTY 50 (Genuine Angel One market data):")
        for st in strikes_sample:
            b_ist = st.bucket.astimezone(IST).strftime("%H:%M")
            print(f"  [{b_ist}] Strike {st.strike}: CE_OI={st.call_oi}, PE_OI={st.put_oi}, CE_LTP={st.call_ltp}, PE_LTP={st.put_ltp}")

        # Condition 4: Test history API function with from_time and to_time range
        print("\n=== TESTING HISTORY API RANGE QUERY (09:30 to 10:00) ===")
        res_range = await load_index_oi_history("NIFTY 50", trade_date=target_date, from_time=time(9, 30), to_time=time(10, 0), include_strikes=True)
        print("Returned trade_date:", res_range.get("trade_date"))
        print("From:", res_range.get("from"))
        print("To:", res_range.get("to"))
        print("Summary buckets count in range:", res_range.get("count"))
        summary_in_range = res_range.get("summary", [])
        times_in_range = [s["bucket"].split("T")[1][:5] if "T" in s["bucket"] else s["bucket"][:5] for s in summary_in_range]
        print(f"Returned bucket times IST: {times_in_range}")
        print(f"Total strike price rows returned for range: {len(res_range.get('strikes', []))}")

if __name__ == "__main__":
    asyncio.run(check())
