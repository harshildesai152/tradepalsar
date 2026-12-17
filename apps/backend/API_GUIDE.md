# DOGE Trading Dashboard — Frontend API Guide

Everything the frontend needs to consume the backend. All shapes below are
**real** responses from the running service.

- **Base URL:** `https://tradepalsar.onrender.com`
- **Interactive docs (live, try-it-out):** `https://tradepalsar.onrender.com/docs`
- **OpenAPI schema (for codegen):** `https://tradepalsar.onrender.com/openapi.json`
- **CORS:** `https://stockmarket-tau.vercel.app` and `localhost:3000` / `:5173`
  are allowed. (Ask backend to add any new origin.)
- **Auth:** none currently.

> **Free-tier note:** the first request after ~15 min idle may take up to ~50s
> (cold start). After that it's fast. A keep-alive ping keeps it warm during
> market hours.

> **Data mode:** **LIVE** — real Angel One market data (210 F&O stocks + 8
> indices) during NSE hours (09:15–15:30 IST, Mon–Fri). Outside hours, prices
> hold last value; computed signals reflect the last session.

---

## The simplest path (fully dynamic, 2 things)

Everything is dynamic — you don't hardcode stocks, sectors, or indices; the API
tells you the whole universe. To build the live dashboard you need just **two**
data sources:

1. **One WebSocket** for everything that ticks live:
   `wss://tradepalsar.onrender.com/ws` → `price_update` every 2s carries **all
   indices + all 210 stocks** (ltp + % change). Apply in place.
2. **One snapshot** for everything computed:
   `GET /api/dashboard` → market direction, indices, sector strengths, SP
   rankings, breakouts, CZ — the whole screen in one call. Re-fetch it when the
   WS sends a job event (`cz`, `sp_1h_final`, `breakout_filter`, …).

That's the entire integration. Indices, sectors, and the stock list are all
discovered from the responses — nothing is hardcoded. Everything else below is
detail for when you want a specific slice.

---

## Authentication

Simple, 3 core flows + token management. **Always call auth endpoints with
`credentials: "include"`** (the refresh cookie is cross-site Vercel ↔ Render).

- **Access token** — JWT, 15 min, in the response body → send as
  `Authorization: Bearer <access_token>` on protected requests.
- **Refresh token** — 7 days, set automatically as an HTTP-only cookie
  (`refresh_token`, `Secure; SameSite=None`). Browser sends it back; JS can't
  read it (intended).

### `POST /api/auth/send-otp` — email a 6-digit code (purpose-scoped)
```jsonc
{ "email": "john@company.com", "purpose": "register" }   // "register" | "forget"
{ "message": "Check your email for a 6-digit code.", "expires_in": 600 }   // 200
```
- Always the same **200** reply, whether or not the email has an account (no
  account enumeration). A new email gets a sign-up code; an email that already
  has an account gets a "you already have an account" email instead;
  `forget` only sends a code if the account exists.
- Per-IP cap of 10 sends per 10 minutes across all emails.
- **Anti-abuse (429):** 60s resend cooldown, max 5 sends/hour, and a lockout
  after 5 wrong verifications (a new send does NOT lift the lockout). 429
  responses include a `Retry-After` header.
- A `register` code only works on `/register`; a `forget` code only on
  `/forget` (purpose-scoped).

### `POST /api/auth/register` — create account (OTP-verified)
```jsonc
{ "email": "john@company.com", "password": "min8chars", "otp": "123456" }  // body
// 201 -> account created + logged in:
{ "access_token": "eyJ...", "token_type": "bearer", "expires_in": 900,
  "user": { "id": 1, "email": "john@company.com", "name": "john" } }
// 400 invalid/expired code (also when the email already has an account)
// 400 weak password (< 8 chars, > 72 bytes, or equal to the email) · 422 bad input
```
(`name` defaults to the part before `@`.)

### `POST /api/auth/login` — sign in
```jsonc
{ "email": "john@company.com", "password": "min8chars" }   // body
// 200 -> same shape as register (access_token + user); sets refresh cookie
// 401 invalid email or password (same reply for unknown emails)
// 429 locked: 5 wrong passwords lock the account for 15 minutes
```
A password equal to the email address is never accepted.

### `POST /api/auth/forget` — reset password (OTP-verified)
First call `send-otp` **with `purpose: "forget"`**, then:
```jsonc
{ "email": "john@company.com", "otp": "123456", "new_password": "min8chars" }  // body
// 200 -> { "message": "Password reset successful. You can now log in." }
// 400 invalid/expired code (also when there is no account) · 400 weak password
```
A successful reset signs out every existing session.

### `POST /api/auth/refresh` — new access token (no body)
Reads the refresh cookie, returns a fresh access token (rotates the cookie).
`401` if cookie missing/expired → send user to login.

### `POST /api/auth/logout` — revokes this refresh token server-side and clears the cookie.
### `GET /api/auth/me` — `{ user }` for the current Bearer token (401 if none).

**In one line:**
`send-otp {email,purpose}` → `register {email,password,otp}` ·
`login {email,password}` · `forget {email,otp,new_password}`.
Handle **429** (rate limit / cooldown / lockout) by showing the `Retry-After`.

### Frontend pattern
```js
const API = "https://tradepalsar.onrender.com";

// login
const r = await fetch(`${API}/api/auth/login`, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  credentials: "include",                  // <-- required for the refresh cookie
  body: JSON.stringify({ email, password }),
});
const { access_token } = await r.json();    // keep in memory (not localStorage ideally)

// authed call
await fetch(`${API}/api/dashboard`, {
  headers: { Authorization: `Bearer ${access_token}` },
});

// when a call returns 401, refresh then retry:
const rr = await fetch(`${API}/api/auth/refresh`, { method: "POST", credentials: "include" });
if (rr.ok) { /* use new access_token */ } else { /* redirect to /login */ }
```

---

## Recommended: one call to paint the whole screen

### `GET /api/dashboard`
Returns the entire dashboard state in one response. Poll this every few seconds
(or react to WebSocket pings, below) instead of calling five endpoints.

```jsonc
{
  "updated_at": "2026-06-29T11:15:00+05:30",
  "market_direction": "BULLISH",          // or "BEARISH"
  "indices": { "NIFTY 50": 0.85, "NIFTY IT": 1.8 },
  "sectors": [                             // Part 1 — ranked by strength
    { "sector": "IT", "strength": 2.21, "rank": 1 },
    { "sector": "FMCG", "strength": 0.63, "rank": 2 }
  ],
  "sp": {                                  // Part 2
    "finalized": true,                     // false until 10:15 (1H close)
    "active_timeframe": "1H",              // "5M" before final, "1H" after
    "top30": [ /* StockSP[] — see shape below */ ],
    "tabs": {
      "NIFTY": [ /* StockSP[] up to 10 */ ],
      "NON_NIFTY": [ /* up to 10 */ ],
      "NON_NIFTY_LIQUID": [ /* up to 10 */ ]
    }
  },
  "breakouts": [ /* BreakoutEntry[] — Part 3 */ ],
  "cz": [ /* CZEvent[] — status: ACTIVE | BREAKOUT | BREAKDOWN (FORMING/EXPIRED excluded) */ ]
}
```

---

## Core data shapes

### StockSP (used in `sp.top30`, `sp.tabs`, and `/api/sp/*`)
```jsonc
{
  "symbol": "INFY",
  "sector": "IT",
  "category": "NIFTY",                 // NIFTY | NON_NIFTY | NON_NIFTY_LIQUID
  "sp": { "5M": 95, "10M": 91, "15M": 86, "30M": 70, "1H": 99 },
  "pct_change": 3.21,                  // day % change
  "last_price": 1930.0,
  "rank": 1
}
```
Ranking rule: sorted by **5M SP** until 10:15, then re-sorted by **1H SP**
(`active_timeframe` tells you which is in effect; `finalized` flips to true).

### BreakoutEntry (`breakouts`, `/api/breakout-filter`) — Part 3
```jsonc
{
  "symbol": "OFSS",
  "sector": "IT",
  "one_hour_sp": 73.0,
  "one_hour_high": 10630.0,
  "one_hour_low": 10410.0,
  "breakout_price": 10640.0,
  "breakout_time": "2026-06-29T10:22:00+05:30",
  "current_price": 10640.0,
  "rank": 1                            // ranked by breakout TIME (earliest = 1)
}
```
Rank is by **breakout time**, not SP. Bearish-sector stocks break *down* through
`one_hour_low` instead of up through `one_hour_high`.

### CZEvent (`cz`, `/api/cz*`) — Part 4 / 4B
```jsonc
{
  "symbol": "TATACONSUMER",
  "sector": "FMCG",
  "cz_number": 1,                      // CZ1, CZ2, ... (chains during the day)
  "base_high": 1109.0,
  "base_low": 1100.0,
  "cz_range": 0.81,                    // (high-low)/high * 100
  "formation_time": "2026-06-29T11:15:00+05:30",
  "breakout_time": "2026-06-29T11:44:00+05:30",  // null until it breaks
  "status": "BREAKOUT",                // FORMING | ACTIVE | BREAKOUT | EXPIRED
  "signal": "BREAKOUT"                 // FORMATION(🔵) | BREAKOUT(🟢) | BREAKDOWN(🔴)
}
```
- `signal: "FORMATION"` → show the **blue** dot (CZ formed / continuing).
- `signal: "BREAKOUT"` (bullish) or `"BREAKDOWN"` (bearish) → show **green/red**.
- A CZ that stays inside its base across multiple hours keeps the **same
  `cz_number`** (it's "continuing"), until it breaks — then the next one is
  `cz_number + 1`.

---

## Open Interest (OI) buildup

Futures OI change combined with price change, classified per stock and rolled
up per sector.

### `GET /api/oi`  (optional `?sector=IT`)
```jsonc
{
  "count": 210,
  "sector": null,
  "updated_at": "...",
  "stocks": [
    {
      "symbol": "RELIANCE", "sector": "ENERGY",
      "ltp": 1310.1, "price_change": -4.9, "price_change_pct": -0.37,
      "oi": 4537500, "prev_oi": 4450000,
      "oi_change": 87500, "oi_change_pct": 1.97,
      "buildup": "SHORT_BUILDUP"
    }
  ]
}
```
`buildup` ∈ `LONG_BUILDUP` (bullish) · `SHORT_BUILDUP` (bearish) ·
`SHORT_COVERING` (bullish) · `LONG_UNWINDING` (bearish) · `NEUTRAL`.

| price | OI | buildup |
|-------|----|---------|
| ↑ | ↑ | LONG_BUILDUP |
| ↓ | ↑ | SHORT_BUILDUP |
| ↑ | ↓ | SHORT_COVERING |
| ↓ | ↓ | LONG_UNWINDING |

### `GET /api/oi/sectors`  — sector-aggregated OI
```jsonc
{
  "sectors": [
    {
      "sector": "BANK", "total_oi": 676374150, "total_oi_change": 9300000,
      "oi_change_pct": 1.39, "bullish_count": 6, "bearish_count": 12,
      "neutral_count": 0, "dominant_buildup": "SHORT_BUILDUP", "stock_count": 18
    }
  ]
}
```
Ranked by `total_oi`. `dominant_buildup` is the most common non-neutral signal
in the sector — a quick read of where the sector is positioned.

> OI updates every ~60s in live mode. `oi_change` is vs the previous session's
> closing OI (day-over-day); on the very first day of operation it reads
> NEUTRAL until a baseline exists.

## Options OI Analytics (index options chain)

For the Market Dashboard OI page — PCR, Max Pain, strike-wise Call/Put OI.

### `GET /api/oi-analytics` — which indices have analytics
```jsonc
{ "available": ["NIFTY 50", "BANK NIFTY", "FIN NIFTY", "MIDCPNIFTY"], "updated_at": "..." }
```

### `GET /api/oi-analytics/{index}` — full chain + analytics
`{index}` is the name with `-` for spaces: `nifty-50`, `bank-nifty`,
`fin-nifty`, `midcpnifty`.
```jsonc
{
  "index": "NIFTY 50", "expiry": "30JUN2026", "spot": 23965.05,
  "total_call_oi": 254818540, "total_put_oi": 217886720,
  "total_call_oi_change": 0, "total_put_oi_change": 0,
  "pcr_oi": 0.86, "pcr_volume": 1.12,
  "max_pain": 23900, "atm_strike": 23950,
  "strikes": [
    { "strike": 23800, "call_oi": 3342495, "put_oi": 25917385,
      "call_oi_change": 0, "put_oi_change": 0,
      "call_ltp": 149.8, "put_ltp": 74.05,
      "call_volume": 0, "put_volume": 0 },
    ...  // ~31 strikes around ATM, ascending
  ],
  "buildup": [
    { "time": "09:00", "total_call_oi": ..., "total_put_oi": ...,
      "pcr_oi": 0.9, "max_pain": 23900 },
    ...  // one point per hour through the session (OI build-up chart)
  ],
  "updated_at": "..."
}
```
Drives the strike-wise OI distribution chart, PCR/Max-Pain tiles, and the
intraday OI build-up table. Updates ~every 60s (index options only).

## All endpoints

| Method | Path | Returns |
|--------|------|---------|
| GET | `/api/health` | liveness + instrument count + direction |
| GET | `/api/dashboard` | **everything** (recommended) |
| GET | `/api/indices` | live NIFTY 50 / BANK NIFTY / FIN NIFTY + sector indices |
| GET | `/api/stocks` | all F&O stocks + sector flag + live data + SP (`?sector=`) |
| GET | `/api/sectors` | distinct sectors + stock counts |
| GET | `/api/oi` | per-stock futures OI buildup (`?sector=`) |
| GET | `/api/oi/sectors` | sector-aggregated futures OI buildup |
| GET | `/api/oi-analytics` | indices with options OI analytics |
| GET | `/api/oi-analytics/{index}` | options chain: PCR, Max Pain, strike-wise CE/PE OI, build-up |
| GET | `/api/feed-status` | live feed health (websocket vs rest_fallback) |
| GET | `/api/market-direction` | `{ direction, indices, updated_at }` |
| GET | `/api/sectors/ranking` | `{ direction, sectors: SectorStrength[] }` |
| GET | `/api/sector/{sector}/stocks` | stocks in a sector, ranked by % change |
| GET | `/api/sp/sector/{sector}` | SP ranking for one sector |
| GET | `/api/sp/overall` | `{ finalized, active_timeframe, top30 }` |
| GET | `/api/sp/overall/{tab}` | tab = `NIFTY` \| `NON_NIFTY` \| `NON_NIFTY_LIQUID` |
| GET | `/api/breakout-filter` | `{ breakouts: BreakoutEntry[] }` |
| GET | `/api/cz` | `{ cz: CZEvent[] }` (all sectors) |
| GET | `/api/cz/sector/{sector}` | CZ events for one sector |
| GET | `/api/cz/{symbol}` | CZ events for one symbol |

`{sector}` values come from `/api/sectors/ranking` (e.g. `IT`, `FMCG`, `PHARMA`).

---

## WebSocket — live updates

Connect to `wss://tradepalsar.onrender.com/ws`. The server pushes **two kinds of
messages**. The first frame the client sends must be
`{"action": "auth", "token": "<access token>"}`; without a valid token the
server closes the socket with code `4401` and pushes nothing. After that the
client only sends an optional keepalive.

### 1. `price_update` — live prices, every ~2s (indices + all 210 stocks)
```jsonc
{
  "event": "price_update",
  "ts": "2026-06-30T12:24:04+05:30",
  "feed_source": "websocket",        // or "rest_fallback" during a WS outage
  "indices": [
    { "name": "NIFTY 50",   "ltp": 23943.75, "pct_change": -0.01, "sector": null },
    { "name": "BANK NIFTY", "ltp": 57724.75, "pct_change":  0.0,  "sector": "BANK" },
    { "name": "NIFTY IT",   "ltp": 26482.9,  "pct_change": -2.05, "sector": "IT" },
    ... NIFTY 50, BANK NIFTY, FIN NIFTY + sector indices ...
  ],
  "prices": [
    { "symbol": "RELIANCE", "sector": "ENERGY", "ltp": 1310.1, "pct_change": -0.37 },
    ... all 210 stocks with a live price ...
  ]
}
```
Apply these **directly** to the UI — don't re-fetch. This single message is your
live ticker for **both indices and every stock**. (Indices also available on
demand via `GET /api/indices`.)

### 2. Job events — "this computed data changed, re-fetch it"
```jsonc
{ "event": "cz", "updated_at": "2026-06-30T11:15:03+05:30" }
```
`event` ∈ `sector_scope`, `sp_5m`, `sp_10m`, `sp_15m`, `sp_30m`, `sp_1h_final`,
`breakout_filter`, `cz`. These are lightweight **triggers** — on receiving one,
re-`GET` the matching endpoint (or `/api/dashboard`).

### Recommended frontend pattern (hybrid)
```js
const ws = new WebSocket("wss://tradepalsar.onrender.com/ws");
ws.onopen = () => ws.send(JSON.stringify({ action: "auth", token: accessToken }));
ws.onmessage = (e) => {
  const m = JSON.parse(e.data);
  if (m.event === "price_update")          applyPrices(m.prices);            // live, in place
  else if (m.event === "breakout_filter")  refetch("/api/breakout-filter");  // trigger
  else if (m.event === "cz")               refetch("/api/cz");
  else if (m.event.startsWith("sp"))       refetch("/api/sp/overall");
  else if (m.event === "sector_scope")     refetch("/api/sectors/ranking");
};
ws.onclose = () => setTimeout(reconnect, 3000);   // auto-reconnect
setInterval(() => ws.readyState === 1 && ws.send("ping"), 20000);  // keepalive
```

### Which screen uses what

| Screen | Initial load | Live updates |
|--------|--------------|--------------|
| Stock grid / Sector Scope | `GET /api/stocks` | WS `price_update` (prices) |
| SP rankings | `GET /api/sp/overall` | re-fetch on WS `sp_*` |
| Breakout panel | `GET /api/breakout-filter` | re-fetch on `breakout_filter` |
| CZ panel | `GET /api/cz` | re-fetch on `cz` |
| OI buildup | `GET /api/oi/sectors` + `/api/oi` | poll ~30–60s (OI moves slowly) |
| Everything at once | `GET /api/dashboard` | WS for both prices + triggers |

A ready-to-open reference page is in the repo at `backend/ws_test.html` — open it
in a browser to watch the live `price_update` stream.

### Feed health
`GET /api/feed-status` → `{ source, last_candle_at, seconds_since_last_candle,
candles_ingested, stocks_with_price, healthy }`. If `source` is `rest_fallback`,
the WS stalled and the backend auto-switched to REST polling — data still flows;
no frontend change needed.

---

## Intraday timing (when data populates)

The engine runs on the IST market clock. Before each milestone the related
fields are empty (`[]` / `null`) — that's expected, not an error.

| IST time | What fills in |
|----------|---------------|
| 09:15 | market direction + sector scope start refreshing |
| 09:20 | `sp` populated, `active_timeframe: "5M"`, `finalized: false` |
| 09:25–09:45 | SP values update (10M/15M/30M), ranking unchanged |
| 10:15 | `finalized: true`, `active_timeframe: "1H"` (re-ranked) |
| 10:15–11:00 | `breakouts` populate as stocks break their 1H zone |
| 11:15 → close | `cz` events form / continue / break out |

**In replay mode (now):** nothing is on a clock — trigger steps manually via
`POST /api/admin/run/{step}` where step ∈ `sector_scope`, `sp_initial`,
`sp_final`, `breakout`, `cz`. Run them in that order, then the GET endpoints
return populated data. (This admin route exists for testing; ignore it in the
live UI.)

---

## Quick start for the frontend

```js
const API = "https://tradepalsar.onrender.com";

async function loadDashboard() {
  const res = await fetch(`${API}/api/dashboard`);
  return res.json();   // -> render market_direction, sectors, sp, breakouts, cz
}

// optional live refresh
const ws = new WebSocket("wss://tradepalsar.onrender.com/ws");
ws.onopen = () => ws.send(JSON.stringify({ action: "auth", token: accessToken }));
ws.onmessage = () => loadDashboard().then(render);
```
