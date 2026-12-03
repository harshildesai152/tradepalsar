# Sectorial OI Analytics — Trade Pulsar Backend

## Overview
This module provides real-time and historical Open Interest (OI) analytics aggregated across the 15 NSE sector indices:
`IT, INFRA, POWER, AUTO, REALTY, METAL, FMCG, TELECOM, CHEMICAL, ENERGY, BANK, CEMENT, PHARMA, CONSUMER, TEXTILE`.

## Units and source (Dec 2026 fix)
* Per-stock OI is stored in `stock_option_oi`, one row per (symbol, 3-min bucket),
  in **shares** (Angel `opnInterest` = quantity, same as Sensibull), summed over the
  **full** nearest-expiry chain, with the per-strike detail in `strikes` (JSON).
* A sector value = sum over its stocks of `OI shares x spot` (one price per stock,
  so the % is OI change only). Sector % = sum of changes / sum of previous-day OI.
* Build-up / unwinding are per strike vs the previous day's close (baseline table
  `stock_option_oi_baseline.strikes`), never summed bucket by bucket.
* Bias: LONG if put% - call% >= 1 pp and sector price >= +0.15 %; SHORT if
  <= -1 pp and price <= -0.15 %; else NEUTRAL. Code: `app/engine/sector_oi_calc.py`.

## Endpoints
All endpoints accept query parameters:
- `date`: `YYYY-MM-DD` IST (defaults to today in IST)
- `from`: `HH:MM` (default `09:15`)
- `to`: `HH:MM` (default and maximum `15:30`)
- `expiries`: Comma-separated list of expiry dates (`YYYY-MM-DD,YYYY-MM-DD`)

1. **`GET /api/sectorial-oi`** - 15 sector objects: `putPrev/putCur/callPrev/callCur`
   (₹ notional), `putPct/callPct`, `priceChgPct`, `bias`, `stocks`, `asOf`.
2. **`GET /api/sectorial-oi/detail?sector=IT`** - build-up / unwinding (unwinding negative);
   `putPrev + putBuildup + putUnwinding` = current.
3. **`GET /api/sectorial-oi/intraday?sector=IT`** - net change per 3-min bucket; buckets with
   no snapshot are `null` (drawn as gaps). Last point = detail net.
4. **`GET /api/sectorial-oi/mapping`** - the stock -> sector map in use
   (`STOCK_SECTOR_MAP` in `app/services/sectorial_oi_service.py`).

Stock level: `GET /api/stock-oi`, `/api/stock-series`, and the debug dump
`GET /api/stock-oi/strikes?symbol=TCS&at=15:03`. Raw Angel check:
`python -m scripts.dump_stock_oi TCS --sensibull 12300000 7488000`.

## Data Collection & Resilience
- Collector: `refresh_stock_option_oi` in `app/main.py`, one sweep per 3-min bucket
  (09:15-15:30 IST), ~12k option tokens in batches of 50 + spot/futures quotes.
- Write checks: a symbol is saved only if >= 98 % of its tokens came back; a total that
  jumps > 25 % vs the last saved bucket is held until the next sweep confirms it;
  (symbol, bucket) is unique so retries replace rows.
- Baseline: the EOD job (16:00) stores each stock's last snapshot per strike; startup and
  the 09:20 prune back-fill it from yesterday's rows if the EOD job was missed.
- Pre-fix rows (no `strikes`) are purged at startup so charts never mix units.

## Running Tests
Run the mock-free integration test suite:
```bash
python scripts/test_sectorial_oi.py
```
