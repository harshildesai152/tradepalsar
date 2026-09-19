import asyncio
import os
import sys

backend_dir = os.path.abspath("apps/backend")
sys.path.insert(0, backend_dir)
os.chdir(backend_dir)

from dotenv import load_dotenv
load_dotenv(".env")

from app.data.angel_one import AngelOneDataSource

async def test_angel():
    print("Initializing AngelOneDataSource...")
    ds = AngelOneDataSource()
    print("Loading instruments...")
    try:
        insts = await ds.load_instruments()
        print(f"Loaded {len(insts)} instruments.")
    except Exception as e:
        print(f"Error loading instruments: {e}")
        import traceback
        traceback.print_exc()

    print("\nFetching available expiries for NIFTY 50...")
    try:
        expiries = await ds.get_available_expiries("NIFTY 50")
        print(f"Expiries for NIFTY 50: {expiries}")
    except Exception as e:
        print(f"Error getting expiries: {e}")
        import traceback
        traceback.print_exc()

    print("\nFetching option chain for NIFTY 50...")
    try:
        chain = await ds.fetch_option_chain("NIFTY 50", spot=23400.0)
        print("Option chain result summary:")
        print("Expiry:", chain.get("expiry"))
        print("Spot:", chain.get("spot"))
        print("Strikes count:", len(chain.get("strikes", [])))
        if chain.get("strikes"):
            print("First strike:", chain["strikes"][0])
    except Exception as e:
        print(f"Error fetching option chain: {e}")
        import traceback
        traceback.print_exc()

    await ds.close()

if __name__ == "__main__":
    asyncio.run(test_angel())
