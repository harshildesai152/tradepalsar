import asyncio
import os
import sys
from datetime import datetime

backend_dir = os.path.abspath("apps/backend")
sys.path.insert(0, backend_dir)
os.chdir(backend_dir)

from dotenv import load_dotenv
load_dotenv(".env")

from app.core.timeframes import IST
from app.data.angel_one import AngelOneDataSource
from app.engine.orchestrator import Orchestrator
from app.db import repository

async def test_persist():
    print("1. Initializing Orchestrator & AngelOneDataSource...")
    orch = Orchestrator()
    ds = AngelOneDataSource()
    
    print("2. Fetching available expiries for NIFTY 50...")
    expiries = await ds.get_available_expiries("NIFTY 50")
    print(f"   Expiries: {expiries[:4] if expiries else 'None'}")
    
    if expiries:
        selected_expiries = expiries[:2]
        print(f"3. Fetching option chain multi for {selected_expiries}...")
        chain = await ds.fetch_option_chain_multi("NIFTY 50", selected_expiries, spot=23400.0)
        print(f"   Fetched chain expiries: {list(chain.get('strikes_by_expiry', {}).keys())}")
        
        orch.update_oi_analytics("NIFTY 50", chain)
        print("   Updated orchestrator state.oi_analytics.")
        print("   state.oi_analytics keys:", list(orch.state.oi_analytics.keys()))
        
        now = datetime.now(IST)
        bucket = now.replace(minute=(now.minute // 3) * 3, second=0, microsecond=0)
        print(f"4. Saving to DB for bucket {bucket}...")
        n = await repository.save_index_oi_5m(bucket, dict(orch.state.oi_analytics))
        print(f"   Persisted {n} strike rows to database!")
    
    await ds.close()
    
    print("\n5. Checking DB contents for today...")
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy import text
    db_url = os.getenv("DATABASE_URL")
    engine = create_async_engine(db_url)
    async with engine.connect() as conn:
        res = await conn.execute(text("SELECT COUNT(*) FROM index_oi_summary_5m WHERE trade_date = CURRENT_DATE;"))
        count_summary = res.scalar()
        res2 = await conn.execute(text("SELECT COUNT(*) FROM index_oi_strike_5m WHERE trade_date = CURRENT_DATE;"))
        count_strikes = res2.scalar()
        print(f"   Today index_oi_summary_5m count: {count_summary}")
        print(f"   Today index_oi_strike_5m count: {count_strikes}")
    await engine.dispose()

if __name__ == "__main__":
    asyncio.run(test_persist())
