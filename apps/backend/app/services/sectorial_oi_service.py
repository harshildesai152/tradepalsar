"""Sectorial OI Service: Master Data, Data Collection, Request Queue & Resilience.

Features:
- Instrument & Sector Master download daily from Angel One OpenAPI scrip master.
- Maps stock contracts to the 15 exact sectors:
  IT, INFRA, POWER, AUTO, REALTY, METAL, FMCG, TELECOM, CHEMICAL, ENERGY,
  BANK, CEMENT, PHARMA, CONSUMER, TEXTILE.
- Central request queue with rate limits, jittered backoff on 429, and token retry.
- Periodic 5-minute snapshot collection during market hours (09:15-15:40 IST).
- Upserts into sectorial_oi_snapshots table.
- Stores EOD baseline for closing OI.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import urllib.request
from datetime import date as _date, datetime, time as _time, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.db.models import SectorialOIBaseline, SectorialOISnapshot
from app.db.session import get_engine, get_sessionmaker

logger = logging.getLogger("sectorial_oi")
IST = timezone(timedelta(hours=5, minutes=30))

# 15 Exact Sectors
SECTORS = [
    "IT", "INFRA", "POWER", "AUTO", "REALTY",
    "METAL", "FMCG", "TELECOM", "CHEMICAL", "ENERGY",
    "BANK", "CEMENT", "PHARMA", "CONSUMER", "TEXTILE",
]

# Standard NSE Stock to Sector Mapping
STOCK_SECTOR_MAP: dict[str, str] = {
    # IT
    "TCS": "IT", "INFY": "IT", "WIPRO": "IT", "HCLTECH": "IT", "TECHM": "IT",
    "LTIM": "IT", "MPHASIS": "IT", "COFORGE": "IT", "PERSISTENT": "IT", "LTTS": "IT",
    # INFRA
    "LT": "INFRA", "ADANIPORTS": "INFRA", "GMRINFRA": "INFRA", "IRB": "INFRA",
    "NCC": "INFRA",
    # NTPC / POWERGRID are power utilities (NSE sector: Power); they were filed
    # under INFRA, which left POWER without its two largest names.
    "POWERGRID": "POWER", "NTPC": "POWER",
    # POWER
    "TATAPOWER": "POWER", "ADANIPOWER": "POWER", "ADANIGREEN": "POWER",
    "NHPC": "POWER", "SJVN": "POWER", "TORNTPOWER": "POWER", "JSWENERGY": "POWER",
    # AUTO
    "MARUTI": "AUTO", "TATAMOTORS": "AUTO", "M&M": "AUTO", "BAJAJ-AUTO": "AUTO",
    "EICHERMOT": "AUTO", "TVSMOTOR": "AUTO", "HEROMOTOCO": "AUTO", "ASHOKLEY": "AUTO",
    "BHARATFORG": "AUTO", "BOSCHLTD": "AUTO",
    # REALTY
    "DLF": "REALTY", "GODREJPROP": "REALTY", "OBEROIRLTY": "REALTY",
    "LODHA": "REALTY", "PHNXLMILL": "REALTY", "BRIGADE": "REALTY", "SOBHA": "REALTY",
    # METAL
    "TATASTEEL": "METAL", "JSWSTEEL": "METAL", "HINDALCO": "METAL", "VEDL": "METAL",
    "NMDC": "METAL", "SAIL": "METAL", "JINDALSTEL": "METAL", "NATIONALUM": "METAL",
    # FMCG
    "ITC": "FMCG", "HINDUNILVR": "FMCG", "NESTLEIND": "FMCG", "BRITANNIA": "FMCG",
    "DABUR": "FMCG", "MARICO": "FMCG", "GODREJCP": "FMCG", "COLPAL": "FMCG", "TATACONSUM": "FMCG",
    # TELECOM
    "BHARTIARTL": "TELECOM", "IDEA": "TELECOM", "TATACOMM": "TELECOM", "INDUSTOWER": "TELECOM",
    # CHEMICAL
    "UPL": "CHEMICAL", "PIIND": "CHEMICAL", "SRF": "CHEMICAL", "AARTIIND": "CHEMICAL",
    "DEEPAKNTR": "CHEMICAL", "NAVINFLUOR": "CHEMICAL", "ATUL": "CHEMICAL",
    # ENERGY
    "RELIANCE": "ENERGY", "ONGC": "ENERGY", "BPCL": "ENERGY", "IOC": "ENERGY",
    "HPCL": "ENERGY", "GAIL": "ENERGY", "OIL": "ENERGY", "PETRONET": "ENERGY",
    # BANK
    "HDFCBANK": "BANK", "ICICIBANK": "BANK", "SBIN": "BANK", "AXISBANK": "BANK",
    "KOTAKBANK": "BANK", "INDUSINDBANK": "BANK", "BANKBARODA": "BANK", "PNB": "BANK", "AUBANK": "BANK",
    # CEMENT
    "ULTRACEMCO": "CEMENT", "GRASIM": "CEMENT", "AMBUJACEM": "CEMENT", "ACC": "CEMENT",
    "DALBHARAT": "CEMENT", "SHREECEM": "CEMENT", "RAMCOCEM": "CEMENT",
    # PHARMA
    "SUNPHARMA": "PHARMA", "DRREDDY": "PHARMA", "CIPLA": "PHARMA", "DIVISLAB": "PHARMA",
    "LUPIN": "PHARMA", "AUROPHARMA": "PHARMA", "BIOCON": "PHARMA", "TORNTPHARM": "PHARMA",
    # CONSUMER
    "TITAN": "CONSUMER", "ASIANPAINT": "CONSUMER", "BERGEPAINT": "CONSUMER",
    "HAVELLS": "CONSUMER", "VOLTAS": "CONSUMER", "DIXON": "CONSUMER", "CROMPTON": "CONSUMER",
    # TEXTILE
    "PAGEIND": "TEXTILE", "RAYMOND": "TEXTILE", "TRIDENT": "TEXTILE", "VTL": "TEXTILE",
}

# Extended coverage for the full NFO F&O universe.
STOCK_SECTOR_MAP.update({
    # BANK / financials
    "ABCAPITAL": "BANK", "ANGELONE": "BANK", "BAJAJFINSV": "BANK", "BAJFINANCE": "BANK",
    "BANDHANBNK": "BANK", "BANKINDIA": "BANK", "BSE": "BANK", "CAMS": "BANK",
    "CANBK": "BANK", "CDSL": "BANK", "CHOLAFIN": "BANK", "FEDERALBNK": "BANK",
    "HDFCAMC": "BANK", "HDFCLIFE": "BANK", "ICICIGI": "BANK", "IDFCFIRSTB": "BANK",
    "INDIANB": "BANK", "INDUSINDBK": "BANK", "IRFC": "BANK", "JIOFIN": "BANK",
    "KFINTECH": "BANK", "LICHSGFIN": "BANK", "LICI": "BANK", "LTF": "BANK",
    "MANAPPURAM": "BANK", "MCX": "BANK", "MFSL": "BANK", "MOTILALOFS": "BANK",
    "MUTHOOTFIN": "BANK", "NAM-INDIA": "BANK", "PAYTM": "BANK", "PFC": "BANK",
    "PNBHOUSING": "BANK", "POLICYBZR": "BANK", "RBLBANK": "BANK", "RECLTD": "BANK",
    "SBICARD": "BANK", "SBILIFE": "BANK", "SHRIRAMFIN": "BANK", "UNIONBANK": "BANK",
    "YESBANK": "BANK",
    # POWER
    "ABB": "POWER", "ADANIENSOL": "POWER", "BHEL": "POWER", "CGPOWER": "POWER",
    "CUMMINSIND": "POWER", "GVT&D": "POWER", "IEX": "POWER", "INOXWIND": "POWER",
    "IREDA": "POWER", "PGEL": "POWER", "POWERINDIA": "POWER", "PREMIERENE": "POWER",
    "SIEMENS": "POWER", "SUZLON": "POWER", "WAAREEENER": "POWER",
    # INFRA
    "ADANIENT": "INFRA", "ASTRAL": "INFRA", "BDL": "INFRA", "BEL": "INFRA",
    "COCHINSHIP": "INFRA", "CONCOR": "INFRA", "DELHIVERY": "INFRA", "GMRAIRPORT": "INFRA",
    "HAL": "INFRA", "INDIGO": "INFRA", "MAZDOCK": "INFRA", "NBCC": "INFRA",
    "RVNL": "INFRA",
    # AUTO
    "FORCEMOT": "AUTO", "HYUNDAI": "AUTO", "MOTHERSON": "AUTO", "SONACOMS": "AUTO",
    "TIINDIA": "AUTO", "TMPV": "AUTO", "UNOMINDA": "AUTO",
    # METAL
    "APLAPOLLO": "METAL", "HINDZINC": "METAL",
    # PHARMA
    "ALKEM": "PHARMA", "APOLLOHOSP": "PHARMA", "FORTIS": "PHARMA", "GLENMARK": "PHARMA",
    "LAURUSLABS": "PHARMA", "MANKIND": "PHARMA", "MAXHEALTH": "PHARMA", "ZYDUSLIFE": "PHARMA",
    # IT
    "KPITTECH": "IT", "NAUKRI": "IT", "OFSS": "IT", "TATAELXSI": "IT",
    # FMCG
    "GODFRYPHLP": "FMCG", "PATANJALI": "FMCG", "RADICO": "FMCG", "UNITDSPR": "FMCG",
    "VBL": "FMCG",
    # CONSUMER
    "AMBER": "CONSUMER", "BLUESTARCO": "CONSUMER", "DMART": "CONSUMER", "ETERNAL": "CONSUMER",
    "INDHOTEL": "CONSUMER", "JUBLFOOD": "CONSUMER", "KALYANKJIL": "CONSUMER", "KAYNES": "CONSUMER",
    "KEI": "CONSUMER", "NYKAA": "CONSUMER", "POLYCAB": "CONSUMER", "SUPREMEIND": "CONSUMER",
    "SWIGGY": "CONSUMER", "TRENT": "CONSUMER", "VMM": "CONSUMER",
    # CHEMICAL
    "PIDILITIND": "CHEMICAL", "SOLARINDS": "CHEMICAL",
    # REALTY
    "PHOENIXLTD": "REALTY", "PRESTIGE": "REALTY",
    # ENERGY
    "COALINDIA": "ENERGY", "HINDPETRO": "ENERGY",
    # Paytm/other fintech already BANK above; LTM mapped to BANK.
    "LTM": "BANK",
})


def enabled_sectors(setting: str | None = None) -> list[str]:
    """Sectors the stock-OI sweep collects (STOCK_OI_SECTORS), in SECTORS order.

    "ALL" / empty = every sector. Unknown names are ignored; if nothing valid is
    left, every sector is used rather than collecting nothing.
    """
    if setting is None:
        try:
            from app.core.config import get_settings

            setting = get_settings().stock_oi_sectors
        except Exception:
            setting = "ALL"
    raw = (setting or "").strip().upper()
    if not raw or raw == "ALL":
        return list(SECTORS)
    wanted = {p.strip() for p in raw.split(",") if p.strip()}
    picked = [s for s in SECTORS if s in wanted]
    return picked or list(SECTORS)


def sweep_symbols(setting: str | None = None) -> set[str] | None:
    """Stocks of the enabled sectors, or None (= every F&O stock) when all are enabled."""
    secs = enabled_sectors(setting)
    if len(secs) == len(SECTORS):
        return None
    keep = set(secs)
    return {sym for sym, sec in STOCK_SECTOR_MAP.items() if sec in keep}

SCRIP_MASTER_URL = "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"


class CentralRequestQueue:
    """Central async request queue enforcing per-endpoint rate limits and backoff."""

    def __init__(self, calls_per_second: float = 3.0):
        self.rate_limit = calls_per_second
        self._lock = asyncio.Lock()
        self._last_call = 0.0
        self.last_status: str = "IDLE"
        self.last_error: Optional[str] = None
        self.last_success_ts: Optional[datetime] = None

    async def execute(self, endpoint_name: str, func, *args, max_retries: int = 3, **kwargs):
        for attempt in range(max_retries):
            async with self._lock:
                now = asyncio.get_event_loop().time()
                elapsed = now - self._last_call
                interval = 1.0 / self.rate_limit
                if elapsed < interval:
                    await asyncio.sleep(interval - elapsed)
                self._last_call = asyncio.get_event_loop().time()

            try:
                # Execute target function
                if asyncio.iscoroutinefunction(func):
                    res = await func(*args, **kwargs)
                else:
                    res = func(*args, **kwargs)

                self.last_status = "OK"
                self.last_success_ts = datetime.now(IST)
                return res
            except Exception as ex:
                err_str = str(ex).lower()
                is_rate_limit = "429" in err_str or "rate" in err_str or "access denied" in err_str
                is_token_err = "token" in err_str or "auth" in err_str or "invalid" in err_str

                self.last_status = "ERROR"
                self.last_error = str(ex)
                logger.warning(
                    "[Queue] %s failed (attempt %d/%d): %s",
                    endpoint_name, attempt + 1, max_retries, ex
                )

                if attempt == max_retries - 1:
                    raise

                if is_rate_limit:
                    # Exponential backoff with jitter
                    backoff = (2 ** attempt) + random.uniform(0.1, 1.0)
                    await asyncio.sleep(backoff)
                elif is_token_err:
                    # Attempt single re-auth if pool is available
                    await asyncio.sleep(1.0)
                else:
                    await asyncio.sleep(0.5)


class SectorialOIService:
    """Orchestrates instrument master, periodic data collection, and DB storage."""

    def __init__(self):
        self.queue = CentralRequestQueue(calls_per_second=3.0)
        self.instruments: list[dict] = []
        self.last_snapshot_ts: Optional[datetime] = None
        self.is_running = False
        self._lots: Optional[dict[str, int]] = None
        self._lots_day: Optional[_date] = None

    def get_health(self) -> dict:
        return {
            "status": self.queue.last_status,
            "last_successful_snapshot": self.last_snapshot_ts.isoformat() if self.last_snapshot_ts else None,
            "last_error": self.queue.last_error,
            "tracked_instruments": len(self.instruments),
        }

    async def update_instrument_master(self) -> int:
        """Download OpenAPI Scrip Master JSON and filter NFO stock contracts for 15 sectors."""
        logger.info("Updating instrument master from Angel One...")
        try:
            req = urllib.request.Request(
                SCRIP_MASTER_URL,
                headers={"User-Agent": "Mozilla/5.0"}
            )
            loop = asyncio.get_running_loop()
            raw_bytes = await loop.run_in_executor(None, lambda: urllib.request.urlopen(req, timeout=30).read())
            scrip_data = json.loads(raw_bytes.decode("utf-8"))

            tracked = []
            for item in scrip_data:
                # Keep NFO stock-futures and options
                if item.get("exch_seg") != "NFO":
                    continue
                inst_type = item.get("instrumenttype")
                if inst_type not in ("OPTSTK", "FUTSTK"):
                    continue

                name = item.get("name", "").strip()
                if name not in STOCK_SECTOR_MAP:
                    continue

                sector = STOCK_SECTOR_MAP[name]
                symbol = item.get("symbol", "")
                token = str(item.get("token", ""))
                expiry_str = item.get("expiry", "")
                lotsize = int(item.get("lotsize", 1) or 1)

                side = "CE"
                if symbol.endswith("PE"):
                    side = "PE"
                elif symbol.endswith("CE"):
                    side = "CE"
                else:
                    side = "FUT"

                try:
                    exp_date = datetime.strptime(expiry_str, "%d%b%Y").date()
                except Exception:
                    continue

                tracked.append({
                    "token": token,
                    "symbol": symbol,
                    "name": name,
                    "sector": sector,
                    "expiry": exp_date,
                    "lot_size": lotsize,
                    "side": side,
                })

            self.instruments = tracked
            logger.info("Loaded %d tracked NFO contracts across 15 sectors.", len(self.instruments))
            return len(self.instruments)
        except Exception as e:
            logger.error("Failed to download scrip master: %s", e)
            return len(self.instruments)

    async def record_snapshot(self, snapshots: list[dict]) -> int:
        """Batch upsert snapshots into sectorial_oi_snapshots."""
        if not snapshots:
            return 0

        engine = get_engine()
        is_pg = "postgresql" in str(engine.url)

        # Postgres caps a statement at 32767 bind parameters (~10 per row), so
        # one INSERT for a full ~4k-contract sweep overflows. Chunk it.
        chunk = 500
        async with get_sessionmaker()() as session:
            for start in range(0, len(snapshots), chunk):
                batch = snapshots[start:start + chunk]
                if is_pg:
                    stmt = pg_insert(SectorialOISnapshot).values(batch)
                    stmt = stmt.on_conflict_do_update(
                        index_elements=["trade_date", "ts", "token"],
                        set_={
                            "oi": stmt.excluded.oi,
                            "ltp": stmt.excluded.ltp,
                        }
                    )
                else:
                    stmt = sqlite_insert(SectorialOISnapshot).values(batch)
                    stmt = stmt.on_conflict_do_update(
                        index_elements=["trade_date", "ts", "token"],
                        set_={
                            "oi": stmt.excluded.oi,
                            "ltp": stmt.excluded.ltp,
                        }
                    )
                await session.execute(stmt)
            await session.commit()
            self.last_snapshot_ts = datetime.now(IST)
            return len(snapshots)

    async def _lot_sizes(self, source: Any) -> dict[str, int]:
        """token -> lot size from the already-cached NFO scrip master (no extra download)."""
        today = datetime.now(IST).date()
        if self._lots is not None and self._lots_day == today:
            return self._lots
        lots: dict[str, int] = {}
        try:
            scrips = await source._get_scrip_master()
        except Exception:
            return self._lots or {}
        for item in scrips:
            if item.get("exch_seg") == "NFO" and item.get("instrumenttype") == "OPTSTK":
                try:
                    lots[str(item.get("token"))] = int(item.get("lotsize") or 1)
                except (TypeError, ValueError):
                    continue
        self._lots = lots
        self._lots_day = today
        return lots

    async def collect_once(
        self, source: Any, spots_raw: dict, strikes_around: int = 5
    ) -> int:
        """One 5-min sweep: nearest-expiry OPTSTK chain, ATM +/- N, per-contract OI."""
        chains = getattr(source, "_stk_opt_chains", None)
        if not chains and hasattr(source, "_ensure_stock_option_index"):
            await source._ensure_stock_option_index()
            chains = getattr(source, "_stk_opt_chains", None)
        if not chains:
            return 0

        sym_sector = dict(STOCK_SECTOR_MAP)
        for inst in (getattr(source, "_instruments", None) or []):
            sec = (getattr(inst, "sector", "") or "").upper()
            if sec in SECTORS:
                sym_sector[getattr(inst, "symbol", "")] = sec

        lots = await self._lot_sizes(source)
        tok_meta: dict[str, dict] = {}
        for symbol, chain in chains.items():
            sector = sym_sector.get(symbol)
            spot = float((spots_raw.get(symbol) or {}).get("ltp") or 0)
            if not sector or not spot:
                continue
            rows = chain.get("rows") or []
            strikes = sorted({r["strike"] for r in rows})
            if not strikes:
                continue
            atm = min(strikes, key=lambda k: abs(k - spot))
            idx = strikes.index(atm)
            keep = set(strikes[max(0, idx - strikes_around): idx + strikes_around + 1])
            try:
                expiry = datetime.strptime(str(chain.get("expiry", "")).upper(), "%d%b%Y").date()
            except ValueError:
                continue
            for row in rows:
                if row["strike"] not in keep:
                    continue
                token = str(row.get("token") or "")
                if not token:
                    continue
                tok_meta[token] = {
                    "token": token,
                    "symbol": symbol,
                    "sector": sector,
                    "expiry": expiry,
                    "side": "PE" if row.get("type") == "PE" else "CE",
                    "lot_size": lots.get(token, 1),
                }

        tokens = list(tok_meta)
        if not tokens:
            return 0

        ts = datetime.now(IST).replace(second=0, microsecond=0)
        snapshots: list[dict] = []
        for start in range(0, len(tokens), 50):
            batch = tokens[start:start + 50]
            try:
                md = await source._market_data(mode="FULL", exchange_tokens={"NFO": batch})
            except Exception as exc:
                logger.warning("[Sectorial] quote batch failed: %r", exc)
                continue
            for quote in ((md.get("data") or {}).get("fetched") or []):
                meta = tok_meta.get(str(quote.get("symbolToken")))
                if not meta:
                    continue
                snapshots.append({
                    "trade_date": ts.date(),
                    "ts": ts,
                    "token": meta["token"],
                    "symbol": meta["symbol"],
                    "sector": meta["sector"],
                    "expiry": meta["expiry"],
                    "side": meta["side"],
                    "oi": float(quote.get("opnInterest", 0) or 0),
                    "lot_size": meta["lot_size"],
                    "ltp": float(quote.get("ltp", 0) or 0),
                })
        return await self.record_snapshot(snapshots)

    async def run_collector(
        self, source: Any, get_spots: Any, interval: float = 300.0
    ) -> None:
        """Background loop: snapshot every 5 min in session, EOD baseline after close."""
        from app.core.timeframes import MARKET_CLOSE, MARKET_OPEN, is_trading_day

        self.is_running = True
        await asyncio.sleep(75 + random.uniform(0, 10))
        last_baseline: Optional[_date] = None
        while True:
            try:
                now = datetime.now(IST)
                if is_trading_day(now.date()) and MARKET_OPEN <= now.time() <= MARKET_CLOSE:
                    # Wait (bounded) for REST headroom instead of skipping the
                    # cycle -- a skipped cycle is a missing 5-min point.
                    if hasattr(source, "wait_for_rest_budget"):
                        await source.wait_for_rest_budget(max_wait=90.0)
                    stored = await self.collect_once(source, get_spots() or {})
                    logger.info("[Sectorial] stored %d rows at %s", stored, now.strftime("%H:%M"))
                elif (
                    is_trading_day(now.date())
                    and now.time() > MARKET_CLOSE
                    and last_baseline != now.date()
                ):
                    stored = await self.save_eod_baseline(now.date())
                    if stored:
                        last_baseline = now.date()
                        logger.info("[Sectorial] EOD baseline saved for %d contracts", stored)
            except Exception:
                logger.exception("[Sectorial] collector cycle failed")
            await asyncio.sleep(interval)

    async def save_eod_baseline(self, trade_date: _date) -> int:
        """Store end-of-day closing OI per contract as baseline."""
        async with get_sessionmaker()() as session:
            # Query the latest snapshot for each token on trade_date
            stmt = select(SectorialOISnapshot).where(SectorialOISnapshot.trade_date == trade_date)
            res = await session.execute(stmt)
            rows = res.scalars().all()
            if not rows:
                return 0

            latest_by_token: dict[str, SectorialOISnapshot] = {}
            for r in rows:
                if r.token not in latest_by_token or r.ts > latest_by_token[r.token].ts:
                    latest_by_token[r.token] = r

            baseline_rows = [
                {
                    "trade_date": trade_date,
                    "token": snap.token,
                    "symbol": snap.symbol,
                    "expiry": snap.expiry,
                    "side": snap.side,
                    "oi": snap.oi,
                    "lot_size": snap.lot_size,
                    "ltp": snap.ltp,
                }
                for snap in latest_by_token.values()
            ]

            engine = get_engine()
            is_pg = "postgresql" in str(engine.url)
            chunk = 500
            for start in range(0, len(baseline_rows), chunk):
                batch = baseline_rows[start:start + chunk]
                if is_pg:
                    stmt_upsert = pg_insert(SectorialOIBaseline).values(batch)
                    stmt_upsert = stmt_upsert.on_conflict_do_update(
                        index_elements=["trade_date", "token"],
                        set_={"oi": stmt_upsert.excluded.oi, "ltp": stmt_upsert.excluded.ltp}
                    )
                else:
                    stmt_upsert = sqlite_insert(SectorialOIBaseline).values(batch)
                    stmt_upsert = stmt_upsert.on_conflict_do_update(
                        index_elements=["trade_date", "token"],
                        set_={"oi": stmt_upsert.excluded.oi, "ltp": stmt_upsert.excluded.ltp}
                    )

                await session.execute(stmt_upsert)
            await session.commit()
            logger.info("Saved EOD baseline for %d tokens on %s", len(baseline_rows), trade_date)
            return len(baseline_rows)


sectorial_service = SectorialOIService()
