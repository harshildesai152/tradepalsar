# Sectorial OI Analytics — Trade Pulsar Backend

## Overview
This module provides real-time and historical Open Interest (OI) analytics aggregated across NSE sectors. Only the sectors in `STOCK_OI_SECTORS` (default `IT,PHARMA,AUTO,METAL`, or `ALL`) are collected and returned, because one Angel account cannot refresh every F&O stock's full chain in time. The full list is:
`IT, INFRA, POWER, AUTO, REALTY, METAL, FMCG, TELECOM, CHEMICAL, ENERGY, BANK, CEMENT, PHARMA, CONSUMER, TEXTILE`.

## Units and source (Dec 2026 fix)
* Per-stock OI is stored in `stock_option_oi`, one row per (symbol, 3-min bucket),
  in **shares** (Angel `opnInterest` = quantity, same as Sensibull), summed over the
  **full** nearest-expiry chain, with the per-strike detail in `strikes` (JSON).
* A sector value = sum over its stocks of their OI in **shares** (exactly what the
  Stock OI page shows per stock). Sector % = sum of changes / sum of previous-day OI.
  (Until Dec 2026 each stock was multiplied by its spot, giving "₹ notional" figures
  such as ₹11,613 Cr for PHARMA; removed.) Spot is used only for the sector price change.
* Build-up / unwinding are per strike vs the previous day's close (baseline table
  `stock_option_oi_baseline.strikes`), never summed bucket by bucket.
* The previous close comes from **NSE's official F&O bhavcopy** (one file per day,
  ~18:00 IST, `app/services/nse_bhavcopy.py`), the same base Sensibull and NSE's
  option chain use. Our own post-close snapshot (closing pass from 15:45) is only
  the fallback until the file is applied (cron 18:20-22:20 and 08:35/08:55, plus
  at startup for the last two sessions). `stock_option_oi_baseline.source` says
  which one is stored (`nse_bhavcopy` / `angel_close`).
* The previous close is used only if it was captured on the **previous trading
  session** (weekends and NSE holidays skipped). A missed close (Dec 4 2026) used
  to make the next day silently compare against an older close; now the first
  snapshot of the day is used and the API reports `baselineSource: "first_snapshot"`.
* Bias: LONG if put% - call% >= 1 pp and sector price >= +0.15 %; SHORT if
  <= -1 pp and price <= -0.15 %; else NEUTRAL. Code: `app/engine/sector_oi_calc.py`.

## Endpoints
All endpoints accept query parameters:
- `date`: `YYYY-MM-DD` IST (defaults to the newest session: today from 09:15 on; on a
  weekend, a holiday or before the open the last one. A date without trading gives the session before it)
- `from`: `HH:MM` (default `09:15`)
- `to`: `HH:MM` (default and maximum `15:30`)
- `expiries`: Comma-separated list of expiry dates (`YYYY-MM-DD,YYYY-MM-DD`)

1. **`GET /api/sectorial-oi`** - one object per enabled sector: `putPrev/putCur/callPrev/callCur`
   (shares), `putPct/callPct`, `priceChgPct`, `bias`, `stocks`, `asOf`.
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
- Collector: `refresh_stock_option_oi` in `app/main.py`: sweeps the stocks of
  `STOCK_OI_SECTORS` (09:15-15:30 IST) in batches of 50 tokens + spot/futures quotes.
  Stocks opened on the Stock OI page are refreshed every minute by the focus tier
  whatever their sector.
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
