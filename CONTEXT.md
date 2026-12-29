# TradePalsar — Agent Context

Intraday F&O cockpit for the Indian market (NSE). Ranks sectors by live strength,
drills into stocks, and layers proprietary **SP** (Strength-of-Price) and **CZ**
(Consolidation Zone) math on top to time entries.

**The SP and CZ calculations are the product.** Everything else — signals, OI
analytics, journal, watchlist — exists to make those numbers trustworthy and fast
to act on.

> Code is the source of truth. This file is a map, not a spec. Engine docstrings in
> `apps/backend/app/engine/*.py` are accurate and authoritative — read them.
> The original client strategy specs live in `docs/` (PDF/DOCX).

---

## Layout

```
apps/backend    FastAPI + Python 3.11+, async SQLAlchemy    → Render
apps/frontend   Next.js 16.2.9, React 19, Tailwind v4       → Vercel
docs/           Original client strategy specs (source of truth for the math)
scratch/        Ad-hoc DB/Angel debug scripts (not part of the app)
render.yaml     Render blueprint — documents every prod env var
```

Run locally (two terminals, from repo root):

```bash
cd apps/backend  && uvicorn app.main:app --reload --reload-dir app --port 8000
cd apps/frontend && npm run dev          # proxies /api and /ws → 127.0.0.1:8000 :ngrok http 3000  
```

---

## The math (Parts 1–4)

Implemented in `app/engine/`, unit-tested in `apps/backend/tests/`.

**Part 1 — Sector Scope** (`sector_scope.py`)
Market direction = majority of indices positive → BULLISH else BEARISH. Sector
strength = avg % change of its F&O stocks. Stocks ranked DESC when bullish,
ASC when bearish.

**Part 2 — SP / Strength-of-Price** (`sp_math.py`, `sp_engine.py`)
```
base SP    = (Close − Low) / (High − Low) × 100
bearish SP = 100 − base SP        (when the selected sector is negative)
rounding   = frac ≥ 0.5 rounds UP, else DOWN
```
Three ranking rules, in order:
1. Rank set by the **1st 5M SP at 09:20**, then LOCKED.
2. After the **1H closes at 10:15**, re-rank by 1H SP → **FINAL**.
3. 10M/15M/30M SP are recorded for observation only — they never re-rank.

SP "first" candles are **cumulative from the open**, not rolling:
5M = 09:15–09:20, 10M = 09:15–09:25, 15M = 09:15–09:30, 30M = 09:15–09:45,
1H = 09:15–10:15. See `aggregator.py`.
Exact values come from `sp_live.py`: the 09:15-to-now candle IS the day candle,
so it is read from the exchange's own day open/high/low in every SNAP tick
(+ LTP as close), snapshotted at each 5M close; broker 1-min candles win when a
reconcile made the whole window exact. About a minute after each close
`services/sp_official.py` reads every stock's official 1-min candles (Upstox's open
candle API, else what Angel gave us) and `engine/sp_official.py` LOCKS that close for
the day: no repair, restart or other source changes it after that. LONG = (C−L)/(H−L)×100, SHORT =
(H−C)/(H−L)×100, each rounded half-up to a whole number.

Also produces an Overall Top-30 across sectors with NIFTY / NON-NIFTY /
NON-NIFTY-LIQUID tabs (10 each).

**Part 3 — 1H Breakout Filter** (`breakout_filter.py`)
Zone = high/low of 09:15–10:15. Breakout = any **1-minute close > zone high**,
Breakdown = any **1-minute close < zone low**, any time after 10:15 (no upper
cutoff). Only a stock's **first** event of the day counts. Ranked by event
**time** per direction — earliest is rank 1; SP is shown for reference only.

**Part 4 — Consolidation Zone** (`cz_engine.py`)
Starts 11:15. Inside condition: `new.high < base.high AND new.low > base.low`,
walking the day's six 1H candles. CZ forms on an inside candle and continues
while candles stay inside the same base. **Direction-neutral, every stock, any
sector:** the first 1-minute close strictly **above the base high** is a
BREAKOUT, strictly **below the base low** a BREAKDOWN (sector bullish/bearish is
not an input). The scan runs to 15:30, so breaks after the 6th candle (15:15)
count. A minute (and so an hour) is judged only once it is complete. Hour
highs/lows come from the broker's minutes or, for new day extremes, from the
exchange's own day high/low at each hour close (`day_marks`, stored as
`czmarks:DATE`); tick-built candles fill the rest. A shown break is withdrawn only
when the broker's candle for that minute closed inside the zone. The break's 1H candle becomes the new base and the counter advances
(CZ1 → CZ2 → …). A non-inside candle with no active CZ just becomes the new base.
Fully deterministic — unit-tested against the documented TATACONSUMER cases.

**Other engines:** `oi_engine` (futures OI buildup: price↑OI↑ = LONG_BUILDUP,
price↓OI↑ = SHORT_BUILDUP, price↑OI↓ = SHORT_COVERING, price↓OI↓ = LONG_UNWINDING),
`oi_analytics` (PCR / max-pain / ATM over option chains), `mpi_engine` (Market
Participation Index, weighted components minus fakeout/consolidation penalties),
`dmpe_engine` (Directional Movement Potential, 0–100 over 10 factors),
`technical_engine` (VWAP/ATR/volume/RS), `beta_engine` (static beta table),
`oi_backfill` (background OI history fill — API-layer, not an engine step).

`orchestrator.py` is the hub: it ingests candles and drives every engine.

---

## Backend

`app/main.py` builds the app: `ResponseCacheMiddleware` (5s TTL) → GZip → CORS,
and every datetime in every response is rendered in IST by `ISTJSONResponse`.

**Data source is swapped in exactly one place** — `_make_data_source()`:
`REPLAY_MODE=true` → `ReplayDataSource` (JSON file), else `AngelOneDataSource`
(live). The engines depend only on the 5-method `DataSource` protocol in
`app/data/base.py` and never import Angel directly. There are **no `replay_mode`
checks anywhere in `app/engine/`, `app/api/`, or `app/db/`.**

### Angel REST calls: one funnel, multi-account failover

`app/data/angel_pool.py` (`AngelAccountPool`) is **the** chokepoint for every
Angel REST call. Callers hand it a callable — `pool.execute("op", lambda c:
c.getMarketData(...))` — and it owns, in one place:

- **Rate gating** — per-account 0.34s spacing (~2.9 req/s) + a 180 req/min token
  bucket. Angel rejects *everything* once overlapping bursts push past ~300/min.
- **Throttle detection in all three shapes** Angel uses: an `AB1021` dict, a
  plain-text "exceeding access rate" body the SDK can't parse, or an exception
  message. Missing any one shape is what previously let a throttle be read
  downstream as "no data" while every loop kept hammering.
- **Multi-account failover** — Angel throttles *per account*, so a second login
  is a second independent budget. On a throttle the active account is parked for
  `ANGEL_ACCOUNT_COOLDOWN_SECONDS` (default 60) and the pool switches to the
  next healthy one, **sticky** until that one throttles too. Each account has its
  own gate; a shared one would throttle both at the single-account rate.
- **Session recovery** — `AG8001`/Invalid Token triggers one re-login and retry,
  classified distinctly from a throttle (re-login, don't fail over).

Configure a second account by setting all four of `ANGEL_API_KEY_2`,
`ANGEL_CLIENT_ID_2`, `ANGEL_PASSWORD_2`, `ANGEL_TOTP_SECRET_2` — a partial set
is ignored, since `generateSession` needs all of them. Single-account works
unchanged. Adding a third is a config-shaped change in `Settings.angel_accounts`.

**The rule:** nothing outside the pool may hold or poke a REST SmartConnect
client. `rest_budget_low()` (used by heavy sweeps to yield to critical loops)
now reports low only when *no* account has headroom.

The one deliberate exception is `AngelOneDataSource._login()`, which logs in the
**WebSocket feed** on the primary account. That's a single long-lived socket, not
a rate-limited REST call, and it needs its own session — sharing one makes Angel
invalidate whichever logged in first. Behaviour is covered by
`tests/test_angel_pool.py`.

**Routes** (all under `/api`): `auth`, `dashboard` (stocks / SP / CZ / OI /
sectors / breakout / candles / admin), `mpi`, `dmpe` (+ `/api/soe`), `journal`,
`signals`, `watchlist`, `chat`, `news`. `dashboard`, `mpi`, and `dmpe` are gated
router-wide by `Depends(get_current_user)`; the rest gate per-route.

**WebSockets**
- `/ws` — push-only broadcast; the server ignores inbound frames (keepalive only).
  Events: `price_update`, `stocks_update`, `cz_update`, `sp_update`, `oi_update`,
  plus scheduler job ids (`sp_5m`, `sp_1h_final`, `cz`, …).
- `/ws/chart` — per-symbol. Client sends `{"action":"subscribe"|"unsubscribe",
  "symbols":[...]}`; server sends `{"type":"candle","symbol":…,"candle":{…}}`.
  Timeframe is deliberately **not** in the protocol — the client folds raw 1-min
  candles locally, so switching timeframes needs no re-subscribe.

**Background tasks** (spawned in the lifespan, all on `app.state.tasks`): candle
feed consumption, OI refresh, OI analytics, the full-expiry OI collector, stock
option OI, market-data refresh, price/state broadcasts, candle write-behind
flush, auto-backfill, feed watchdog, and a `warm_ping` that defeats Render
free-tier spin-down. Startup boots even if the DB is unreachable (3 retries) so
non-DB traffic still serves.

**Journal** (`api/routes/journal.py`, page `/journal` → `components/journal/TradeJournalPro.jsx`):
trades + legs, notes, setups and trade screenshots in their own tables; everything
else the page keeps (settings, `day:DATE` entries, `review:week:/month:` reviews,
`note:ID` / `trade:ID` extras) is per-user JSON in `journal_store`, and journal
images in `journal_image`. Both tables are additive, so `create_all` adds them.
P&L belongs to the IST day a trade was **closed** (its last exit leg), on the page (`dayOf`)
and in `/api/journal/stats` (`_booked_at`); `created_at` is only when it was logged. The page
saves by comparing itself with what the server last accepted (`syncPass`) and re-reads the
server every minute while visible. **Open positions** (`/api/journal/live`, `services/journal_live.py`):
price and running P&L come from the feed in RAM, else from one shared broker request per 10 s.
Options and futures are priced only when the expiry is known (in the symbol, or chosen by the
user and kept in `trade:ID`); it is never guessed.

**Trade Sharing** (`api/routes/trade_sharing.py`, Trade Chat page → `components/tradesharing/`):
private groups and one-to-one chats, updated by short polling (no WebSocket). Rooms are
`chat_rooms` rows with a `ts_` id prefix, messages are `chat_messages` rows, and access is
decided only by `chat_room_members`; `/api/chat` refuses `ts_` rooms.

**News page** (`api/routes/news.py`, News tab → `components/NewsSectionDashboard.js` and
`components/news/`): three calendars (`services/market_calendar.py`) and RSS news
(`services/gemini.py`). Every outside source of the calendars is a `SavedFeed`
(`services/saved_feed.py`): asked on a timer, kept in `system_settings` (`feed:*`), and shown
with its own time while it does not answer. NSE refuses Render's addresses for hours at a time
(HTTP 403); `nse_client` then pauses every caller for 5-30 minutes. The day % of a stock is
against the previous close (`services/calendar_prices.py`), never `orch.pct_changes`, which runs
from 09:15. No sample rows: an empty table says why it is empty.

**Persistence:** async SQLAlchemy; SQLite locally, Neon Postgres in prod.
`candle_1m` is the only TTL table (`CANDLE_RETENTION_DAYS`, default 4) — signal
tables (CZ / breakout / SP / sector) are never auto-deleted. Optional Redis
(`REDIS_URL`) caches OI history; empty disables it cleanly.

---

## Auth

OTP-over-email + JWT. Endpoints: `send-otp`, `register`, `login`, `forget`,
`refresh`, `logout`, `me` — all under `/api/auth`.

- **Access token**: HS256, **15 min**, returned in the JSON body, held in memory
  by zustand (`useAuthStore`), sent as `Authorization: Bearer`.
- **Refresh token**: **7 days**, `httpOnly` cookie `refresh_token`,
  `path=/api/auth`, `secure` + `samesite=none` (cross-site Vercel ↔ Render).
  `/refresh` rotates both.
- **OTP**: 6 digits, stored only as an HMAC-SHA256 hash, 10-min TTL, single-use.
  Anti-abuse persisted on the row: 60s resend cooldown, 5 sends/hour, 5 failed
  verifies → 15-min lockout.
- **Rate limiting** (`core/ratelimit.py`): 10 req / 60s per IP+email on
  `send-otp`/`register`/`forget` and on `login`. In-memory — **single-process
  only**, which is fine on one Render instance but does not survive scaling out.
- **Email**: Brevo HTTP API. If `BREVO_API_KEY` is empty the OTP is logged at
  WARNING instead of sent (works for local dev). The sender must be Brevo-verified
  or delivery fails silently.
- `DEV_BYPASS_OTP=true` makes any 6-digit code work. **Local only.**

Logout is client-side: there is no server-side revocation and no token table.
The refresh JWT carries an unused `jti` reserved for that.

---

## Frontend

Next.js **16.2.9** — newer than most training data. `apps/frontend/AGENTS.md`
says it plainly: read `node_modules/next/dist/docs/` before writing Next code.
Relevant here: middleware is now **`src/proxy.js`**, not `middleware.js`, and
`params` is awaited in dynamic routes.

Routes: `/` (landing), `/login`, `/account`, `/oianalytics` (post-login home)
`+/buildup` `+/stock-oi`, `/sectorscope` `+/charts` `+/sp-structure`, `/cz`,
`/dmpe`, `/signals`, `/journal`, `/watchlist`, `/stock/[symbol]`.

- `lib/api.js` — the axios client, and the one file worth reading first: Bearer
  injection, **single-flight 401→refresh** with a queued retry, GET coalescing by
  endpoint+params, a cold-start retry for GETs only (Render wakes slowly, hence
  the 60s timeout), and FastAPI `detail`-array flattening.
- `hooks/` — `useFullStateWebSocket` and `useIndicesWebSocket` share **one
  module-level socket** via `useSyncExternalStore`; `useCandleSeries` manages
  per-symbol `/ws/chart` subscriptions and re-registers them on reconnect.
- `store/` — `useAuthStore` (access token only), `useWatchlistStore`.
- Env: **`NEXT_PUBLIC_API_BASE_URL`** is the only one read. Leave it unset locally
  to use the `next.config.mjs` rewrites to `127.0.0.1:8000`.

Two auth layers: `proxy.js` (cookie-based redirect) and `AuthInitializer.js`
(refresh-on-mount). The `logged_in` cookie they gate on is **non-httpOnly and
trivially forgeable** — it is a UX hint only. Real enforcement is the backend
Bearer check.

---

## Deploy

`render.yaml` is the backend blueprint and documents every prod env var with
reasoning. Frontend deploys to Vercel. `.github/workflows/keep-warm.yml` pings
`/api/health` every 10 min so the Render free tier doesn't idle out; the file
explains the caveats and when to drop it.

Prod defaults worth knowing: `REPLAY_MODE=false`, `USE_FUTURES_PRICES=false`
(**equity/cash prices**, so candles/CZ/SP match the chart the trader sees —
decision 2026-07-02; OI still uses futures tokens), `CANDLE_RETENTION_DAYS=4`.

Secrets are `sync:false` (set in the Render dashboard): `JWT_SECRET`,
`DATABASE_URL`, `BREVO_API_KEY`, `LOGO_DEV_TOKEN`, and the four `ANGEL_*` creds.

---

## Known rough edges

Real, verified in code — not yet fixed:

- **`/api/auth/forget` leaks account existence** — returns 404 "No account for
  this email" while `send-otp` deliberately returns a generic message to prevent
  exactly that enumeration.
- **Password-reset emails use the wrong copy** — `auth.py` passes
  `purpose="forget"` but `core/email.py` branches on `"reset"`, so the reset
  branch is unreachable and users get "Verify your email".
- **Protected-path lists are duplicated and out of sync** — `/account` is in
  `AuthInitializer.js` but missing from `proxy.js`, so it is client-gated only.
- **Dead logout/login cookie writes** — `Header.js` reads a `refresh_token` JS
  cookie that is httpOnly (always `""`), and `login/useAuthActions.js` writes
  cookies from response fields the backend never returns. Both are no-ops.
- **The user object is discarded** — `/login` and `/refresh` return
  `user {id,email,name}` but `useAuthStore` keeps only the access token.
- **Frontend is branded "Orbit"** (root layout title, landing copy) while the
  backend and emails say "Trade Palsar" / "TradePulsar".
- **One test needs a live Postgres** —
  `test_oi_analytics_buckets_count::test_oi_analytics_buckets_count_happy_path`
  connects to a real `postgres` role and fails on a clean machine. The other 110
  pass offline. Run with:
  ```bash
  cd apps/backend && python3 -m venv .venv
  .venv/bin/pip install -r requirements.txt pytest pytest-asyncio
  .venv/bin/python -m pytest tests -q
  ```
