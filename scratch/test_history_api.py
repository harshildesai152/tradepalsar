import asyncio
import os
import sys
from datetime import time

backend_dir = os.path.abspath("apps/backend")
sys.path.insert(0, backend_dir)
os.chdir(backend_dir)

from dotenv import load_dotenv
load_dotenv(".env")

from app.db.repository import load_index_oi_history

async def test_history():
    print("Testing load_index_oi_history for NIFTY 50 with time range 09:30 to 09:40...")
    res = await load_index_oi_history(
        "NIFTY 50",
        trade_date=None,
        from_time=time(9, 30),
        to_time=time(9, 40),
        include_strikes=True
    )
    print("Trade date returned:", res.get("trade_date"))
    print("From time:", res.get("from"))
    print("To time:", res.get("to"))
    print("Count of buckets returned:", res.get("count"))
    summary = res.get("summary", [])
    print("Buckets found:")
    for b in summary:
        print("  Bucket:", b.get("bucket"), "Spot:", b.get("spot"), "PCR:", b.get("pcr_oi"))
    
    strikes = res.get("strikes", [])
    print(f"Total strike rows returned: {len(strikes)}")

if __name__ == "__main__":
    asyncio.run(test_history())
