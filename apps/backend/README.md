# DOGE Trading Dashboard — Backend

Backend for the intraday F&O Trading Dashboard described in the strategy docs
(Parts 1–4 + Part 4B Bearish CZ). Built with **FastAPI**, fed by **Angel One
SmartAPI**, scheduled to the **IST market clock**.

It implements the four strategy stages as independent, individually-tested
engines:

| Part | Module | What it does |
|------|--------|--------------|
| 1 | `engine/sector_scope.py` | Market direction, sector strength, ranked stocks |
| 2 | `engine/sp_engine.py` + `sp_math.py` | Strength-of-Price ranking (5M lock → 1H final), Overall Top-30 with NIFTY / NON-NIFTY / NON-NIFTY-LIQUID tabs |
| 3 | `engine/breakout_filter.py` | 1H zone breakout (10:15–11:00), ranked by breakout **time**. Direction-aware (bullish breakout / bearish breakdown) |
| 4 / 4B | `engine/cz_engine.py` | Consolidation Zone (rolling-base, CZ1→CZn chaining). Direction-aware: bullish closes **above** base high (BREAKOUT), bearish closes **below** base low (BREAKDOWN) |

The Breakout Filter and the CZ engine are **independent subsystems** — a stock
can appear in both; they share no state.

## Quick start (replay mode — no broker creds needed)

```bash
cd backend
python -m venv .venv && . .venv/Scripts/activate    # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

# Generate the sample recorded day (reproduces the docs' examples).
python data/generate_replay.py

# Run in replay mode.
set REPLAY_MODE=true            # PowerShell: $env:REPLAY_MODE="true"
uvicorn app.main:app --reload --reload-dir app
```

Then drive the pipeline manually (replay has no wall clock):

```bash
curl -X POST -H "Authorization: Bearer $ADMIN_TOKEN" localhost:8000/api/admin/run/sector_scope
curl -X POST -H "Authorization: Bearer $ADMIN_TOKEN" localhost:8000/api/admin/run/sp_initial
curl -X POST -H "Authorization: Bearer $ADMIN_TOKEN" localhost:8000/api/admin/run/sp_final
curl -X POST -H "Authorization: Bearer $ADMIN_TOKEN" localhost:8000/api/admin/run/breakout
curl -X POST -H "Authorization: Bearer $ADMIN_TOKEN" localhost:8000/api/admin/run/cz

curl localhost:8000/api/sectors/ranking
curl localhost:8000/api/sp/overall
curl localhost:8000/api/breakout-filter
curl localhost:8000/api/cz
```

## Live mode (Angel One SmartAPI)

1. Create a SmartAPI app at <https://smartapi.angelbroking.com/> and enable TOTP.
2. Copy `.env.example` → `.env` and fill in `ANGEL_*` credentials.
3. Copy `data/sector_map.example.json` → `data/sector_map.json` and list your
   F&O universe (symbol → sector + index membership). Angel's scrip master has
   no sector tags, so this mapping is the source of truth for sectors.
4. Set `REPLAY_MODE=false` and run `uvicorn app.main:app`.

The scheduler then fires automatically on the IST clock: 5M rank at 09:20,
observations at 09:25/09:30/09:45, 1H final rank at 10:15, breakout scan
10:15–11:00, CZ scan from 11:15.

## API surface

| Method | Path | Part |
|--------|------|------|
| GET | `/api/health` | — |
| GET | `/api/market-direction` | 1 |
| GET | `/api/sectors/ranking` | 1 |
| GET | `/api/sector/{sector}/stocks` | 1 |
| GET | `/api/sp/sector/{sector}` | 2 |
| GET | `/api/sp/overall` | 2 |
| GET | `/api/sp/overall/{tab}` | 2 (tab = NIFTY / NON_NIFTY / NON_NIFTY_LIQUID) |
| GET | `/api/breakout-filter` | 3 |
| GET | `/api/cz`, `/api/cz/sector/{sector}`, `/api/cz/{symbol}` | 4 |
| POST | `/api/admin/run/{step}` | replay/manual trigger (admin users only) |
| WS | `/ws` | push updates after each scheduled job |

## Tests

```bash
pytest -q     # 45 tests; verify SP/CZ/breakout vs the docs' worked examples
```

Covered worked examples: MCX SP (75/67/90/60/91), OFSS 1H zone (73%), the SP
rounding rule, bearish SUN PHARMA SP, GJPROP CZ range (1.13%), the four
TATACONSUMER CZ cases, bearish SUN PHARMA CZ (3.32% range, breakdown < ₹1,165),
time-based breakout ranking (INFY → OFSS → VEDL), persistence round-trips, and
**live market setups** (VEDL / LICI / NATIONALUM, 29 Jun 2026) — the LICI
multi-candle "CZ1 CONTINUE" case caught a real chronological-breakout bug.

## Persistence (Neon Postgres)

The engine is in-memory and authoritative for live serving; the database is a
**write-behind** store (a slow/failed DB write never blocks the engine).

- **DB:** Neon serverless Postgres via async SQLAlchemy + asyncpg. Provider-
  agnostic — local dev uses SQLite by just changing `DATABASE_URL`.
- **Tables:** `instruments`, `candle_1m`, `sector_scope_snapshot`,
  `sp_ranking`, `breakout_event`, `cz_event`, `app_log`.
- **Retention:** only `candle_1m` expires — a daily 16:00 IST job deletes
  candles older than `CANDLE_RETENTION_DAYS` (default 14). Signal tables are
  kept indefinitely (they're the trade-decision history).
- **Rehydration:** on startup the engine reloads today's candles from the DB,
  so a mid-session restart rebuilds in-memory state.
- **Toggle:** set `PERSISTENCE_ENABLED=false` for a pure in-memory run (tests
  do this); `PERSIST_CANDLES=false` keeps signals but skips raw candles.

Connection string note: Neon gives `postgresql://...?sslmode=require`. For this
backend use the asyncpg form — `postgresql+asyncpg://...?ssl=require` — and
prefer the **pooler** host. Put it in `.env` (git-ignored), never in code.

## Deploy on Render

The repo includes `render.yaml` (a Blueprint). Easiest path:

1. Render → **New** → **Blueprint** → pick the `tradepalsar` repo → it reads
   `render.yaml` and pre-fills everything.
2. When prompted, set the **secret** env vars (marked `sync:false`):
   - `DATABASE_URL` = your Neon **pooler** URL in asyncpg form:
     `postgresql+asyncpg://USER:PASS@ep-...-pooler.REGION.aws.neon.tech/neondb?ssl=require`
   - Angel One vars only if/when you flip `REPLAY_MODE=false`.
3. Deploy. Health check is `/api/health`.

Or fill the web-service form manually:

| Field | Value |
|-------|-------|
| Language | Python 3 |
| Branch | `main` |
| **Root Directory** | `backend` |
| **Build Command** | `pip install -r requirements.txt` |
| **Start Command** | `uvicorn app.main:app --host 0.0.0.0 --port $PORT` |
| Health Check Path | `/api/health` |
| Instance Type | Free (see caveat) |

**⚠️ Free-tier caveat — keep-alive required.** Render Free spins the service
down after 15 min with no inbound HTTP, which would stop the market-hours
scheduler from firing. Add a free external cron (e.g. cron-job.org or
UptimeRobot) to GET `https://<your-app>.onrender.com/api/health` every ~10
minutes during market hours (≈ 03:30–10:15 UTC = 09:00–15:45 IST, Mon–Fri).
For reliable live trading, upgrade to the **Starter** plan (always-on) instead.

First deploy runs `REPLAY_MODE=true` (the recorded sample day) so you can
verify the full stack on Render + Neon with no broker credentials.

## Architecture

```
data source (Angel One | Replay)
        │  1-minute candles + market data
        ▼
   Orchestrator ──── SymbolCandleBook per symbol
        │            (cumulative SP candles + 1H buckets)
        ├── run_sector_scope()   Part 1
        ├── run_sp(finalized)    Part 2
        ├── run_breakout_filter()Part 3  (independent)
        └── run_cz()             Part 4/4B (independent)
        │
        ▼  cached EngineState
   FastAPI REST + WebSocket
        ▲
   APScheduler (IST cron) drives the run_* calls
```

Everything is in-memory and rebuilt each trading day. Persistence (SQLAlchemy +
SQLite) is configured via `DATABASE_URL` for when you want to durably store the
day's events — wire it into the orchestrator's `_touch()` hook.
