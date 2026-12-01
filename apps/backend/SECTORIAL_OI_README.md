# Sectorial OI Analytics — Trade Pulsar Backend

## Overview
This module provides real-time and historical Open Interest (OI) analytics aggregated across the 15 NSE sector indices:
`IT, INFRA, POWER, AUTO, REALTY, METAL, FMCG, TELECOM, CHEMICAL, ENERGY, BANK, CEMENT, PHARMA, CONSUMER, TEXTILE`.

## Endpoints
All endpoints accept query parameters:
- `date`: `YYYY-MM-DD` (defaults to current trading date)
- `from`: `HH:MM` (market open default: `09:15`)
- `to`: `HH:MM` (market close default: `15:40`)
- `expiries`: Comma-separated list of expiry dates (`YYYY-MM-DD,YYYY-MM-DD`)

1. **`GET /api/sectorial-oi`**
   Returns an array of 15 sector objects with previous-day total OI and current total OI in INR.
   ```json
   [
     { "sector": "IT", "putPrev": 30000000, "putCur": 31500000, "callPrev": 50000000, "callCur": 49000000 }
   ]
   ```

2. **`GET /api/sectorial-oi/detail?sector=IT`**
   Returns detailed build-up and unwinding breakdown for a single sector in INR.
   `putCur` equals `putPrev + putBuildup + putUnwinding` (where unwinding is stored as a negative number).

3. **`GET /api/sectorial-oi/intraday?sector=IT`**
   Returns 5-minute intraday net OI change series for the specified sector window.

## Data Collection & Resilience
- **Scrip Master**: Automatically downloads daily from Angel One OpenAPI JSON, filtering NFO stock-futures and options mapped to the 15 sectors.
- **Collector**: Runs every 5 minutes during market hours (09:15–15:40 IST), fetching full OI quotes in batches and storing immutable snapshots in `sectorial_oi_snapshots` with idempotent upserts (`UNIQUE(trade_date, ts, token)`).
- **Rate Limits & Resilience**: Central request queue enforces per-endpoint call rates, exponential backoff with jitter on HTTP 429 / rate limit errors, and single-retry re-authentication on token errors.
- **Database & Hosting**: Neon PostgreSQL (Singapore region) persistence with Render Web Service hosting.

## Running Tests
Run the mock-free integration test suite:
```bash
python scripts/test_sectorial_oi.py
```
