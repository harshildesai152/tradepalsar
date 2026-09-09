# Authentication & Authorization — Frontend Integration Guide

This document is the single source of truth for the frontend team to implement
**registration, login, logout, forgot-password, and OTP verification** against the
DOGE Trading Dashboard API.

It covers, for every flow:
- the exact API endpoint, request body, and response,
- what the UI screen should contain,
- how the backend behaves (rate limits, lockouts, error codes),
- the end-to-end sequence.

> Scope: **authentication & authorization only.** Dashboard/data endpoints are out of scope.

---

## 1. Core concepts (read this first)

### Base URL
All auth endpoints are under:

```
<API_HOST>/api/auth
```

e.g. `https://your-api.onrender.com/api/auth/login`.

### Two tokens, two storage mechanisms

| Token | Lifetime | Where it lives | Sent how |
|-------|----------|----------------|----------|
| **Access token** (JWT) | **15 minutes** | In JS memory (e.g. a variable / in-memory store). **Do NOT persist to `localStorage`.** | `Authorization: Bearer <access_token>` header on every protected request |
| **Refresh token** (JWT) | **7 days** | **HTTP-only, Secure cookie** — set by the server automatically. JS cannot read it (by design). | Automatically by the browser on `/api/auth/*` requests |

**Why:** the short-lived access token limits blast radius if leaked; the refresh
token is invisible to JS (immune to XSS token theft) and silently mints new access
tokens.

### ⚠️ Cookies require `credentials: 'include'` AND CORS config

The refresh cookie only works if **every** auth request is sent with credentials:

```js
fetch(url, { credentials: 'include', /* ... */ })
// or axios: { withCredentials: true }
```

**Backend requirement (tell your backend/devops):** the refresh cookie is
`SameSite=None; Secure`, so it is only sent over **HTTPS**, and the backend's
`CORS_ORIGINS` env var **must list your exact frontend origin** (not `*`).
With `CORS_ORIGINS="*"` the server disables `allow_credentials` and the cookie
flow silently breaks. Local dev must also be over HTTPS (or the cookie is dropped).

The refresh cookie is scoped to `path=/api/auth`, so it is automatically attached
to `/api/auth/refresh` and `/api/auth/logout` and nothing else.

### Standard response envelopes

**Success (login / register / refresh):**
```json
{
  "access_token": "eyJhbGciOi...",
  "token_type": "bearer",
  "expires_in": 900,
  "user": { "id": 12, "email": "jane@acme.com", "name": "jane" }
}
```
- `expires_in` is in **seconds** (900 = 15 min). Use it to schedule a proactive refresh.
- `user.name` defaults to the **local part of the email** (before the `@`). There is
  currently no separate "name" field collected at registration.

**Error (any endpoint):**
```json
{ "detail": "Human-readable message." }
```
- Always render `detail` to the user (it is written to be user-facing).
- Some `429` responses include a `Retry-After` header (seconds) — use it to drive a
  countdown in the UI.

---

## 2. Endpoint reference

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `POST` | `/api/auth/send-otp` | none | Email a 6-digit OTP for `register` or `forget` |
| `POST` | `/api/auth/register` | none | Create account (requires OTP) → logs in |
| `POST` | `/api/auth/login` | none | Email + password → tokens |
| `POST` | `/api/auth/forget` | none | Reset password (requires OTP) |
| `POST` | `/api/auth/refresh` | refresh cookie | New access token (rotates refresh cookie) |
| `POST` | `/api/auth/logout` | none | Clears the refresh cookie |
| `GET`  | `/api/auth/me` | Bearer | Current user profile |

---

## 3. Registration flow (with OTP)

**Two steps: request OTP → submit OTP + password.** On success the user is
**automatically logged in** (tokens are returned), so no separate login step.

### Step 1 — Request an OTP

**`POST /api/auth/send-otp`**
```json
{ "email": "jane@acme.com", "purpose": "register" }
```

Responses:
- `200` → `{ "message": "OTP sent to your email.", "expires_in": 600 }`
- `409` → account already exists (`detail`: "An account with this email already exists.")
- `429` → rate-limited / resend cooldown (see [§8](#8-rate-limits--lockouts-cheat-sheet)); honor `Retry-After`.

### Step 2 — Register with the OTP

**`POST /api/auth/register`**
```json
{ "email": "jane@acme.com", "otp": "482913", "password": "hunter2hunter2" }
```
Field rules (enforced server-side — mirror them in the UI):
- `otp`: exactly 6 characters.
- `password`: 8–128 characters.

Responses:
- `201` → standard token envelope (**user is now logged in** — store the access
  token, redirect to the app).
- `400` → invalid / expired OTP, or too many wrong OTP attempts.
- `409` → email already registered.
- `429` → rate-limited.

### UI — Registration screen(s)

**Screen A — "Create account"**
- Email input (type=email, validate format client-side).
- Password input (min 8 chars) + a "show password" toggle.
- (Optional) confirm-password input — checked client-side only.
- Primary button: **"Send verification code"** → calls `send-otp`.
- On `409`, show "This email is already registered" with a link to **Login**.

**Screen B — "Verify your email"** (shown after Step 1 succeeds)
- 6-digit OTP input (numeric; consider 6 single-char boxes with auto-advance/paste).
- Text: "We sent a code to `jane@acme.com`. It expires in 10 minutes."
- A **countdown timer** (from `expires_in`) and a **"Resend code"** button that is
  **disabled for 60 seconds** (resend cooldown) — start the disable timer from the
  `Retry-After` header if a `429` comes back.
- Primary button: **"Create account"** → calls `register` with `{email, otp, password}`.
  (Keep the password from Screen A in component state; do not ask again.)
- On `400 Invalid OTP`, show inline error and let them retry (they get 5 attempts
  before a 15-min lockout — see §8).

---

## 4. Login flow

**`POST /api/auth/login`**
```json
{ "email": "jane@acme.com", "password": "hunter2hunter2" }
```
Responses:
- `200` → standard token envelope. Store access token in memory, redirect to app.
- `401` → "Invalid email or password." (**deliberately generic** — do not reveal
  whether the email exists).
- `403` → "Account is disabled."
- `429` → too many attempts; honor `Retry-After`.

### UI — Login screen
- Email + password inputs, "show password" toggle.
- Primary button **"Log in"**.
- Links: **"Forgot password?"** → forgot flow, **"Create account"** → registration.
- Render `detail` verbatim on error. On `429`, disable the button and show a countdown.
- Remember: use `credentials: 'include'` so the refresh cookie is stored.

---

## 5. Forgot-password flow (with OTP)

**Two steps: request OTP (`purpose: "forget"`) → submit OTP + new password.**

### Step 1 — Request reset OTP

**`POST /api/auth/send-otp`**
```json
{ "email": "jane@acme.com", "purpose": "forget" }
```
- Always returns `200` with a **generic message** regardless of whether the account
  exists (anti-enumeration). An email is only actually sent if the account exists.
- `429` on cooldown/cap.

> **UI implication:** never tell the user "no account found" at this step. Always
> advance to the OTP screen and show "If an account exists, a code has been sent."

### Step 2 — Submit new password

**`POST /api/auth/forget`**
```json
{ "email": "jane@acme.com", "otp": "739210", "new_password": "brandNewPass9" }
```
Field rules: `otp` exactly 6 chars; `new_password` 8–128 chars.

Responses:
- `200` → `{ "message": "Password reset successful. You can now log in." }`
  (Note: this does **not** log the user in — redirect them to **Login**.)
- `400` → invalid/expired OTP.
- `404` → no active account for this email (can surface here since they've proven
  intent, but a generic "Invalid code or email" is friendlier).
- `429` → rate-limited / locked out.

### UI — Forgot-password screen(s)

**Screen A — "Reset your password"**
- Email input. Button: **"Send reset code"** → `send-otp` with `purpose: "forget"`.
- After success, always advance to Screen B with the neutral message above.

**Screen B — "Enter code & new password"**
- 6-digit OTP input + **"Resend code"** (60s cooldown, same as registration).
- New-password input (min 8) + confirm-password (client-side match).
- Button: **"Reset password"** → `forget`.
- On success, show a toast "Password reset — please log in" and route to Login.

---

## 6. Session lifecycle: refresh, protected calls, logout

> ### ⚠️ EVERY `/api/*` data endpoint now requires the Bearer header
> The API is gated. **All** data endpoints — `/api/stocks`, `/api/oi`,
> `/api/cz`, `/api/sp/*`, `/api/indices`, `/api/dashboard`, `/api/breakout-filter`,
> `/api/sectors/*`, `/api/oi-analytics/*`, `/api/market-direction`, `/api/feed-status`
> — return **401** unless you send `Authorization: Bearer <access_token>`.
>
> **The #1 mistake (this exact bug):** the token gets attached to the auth calls
> (`/api/auth/me` works → 200) but NOT to the data calls (`/api/stocks` → 401).
> If `/me` succeeds but `/stocks` 401s with the same session, your data fetch is
> simply **not sending the header**. Put the token on *every* request, e.g. via a
> single fetch wrapper / axios interceptor — don't add it per-call.
>
> **Only these stay public (no header needed):** `/api/health`, `/api/version`,
> `/api/logo/{symbol}` (used in `<img src>`), and the `/api/auth/*` routes.
> The `/ws` WebSocket is also open.

### Calling protected endpoints
Attach the access token on **every** data request (not just auth):
```js
// One wrapper used for ALL /api calls — the reliable way to never miss the header.
async function api(path, opts = {}) {
  return fetch(API_BASE + path, {
    ...opts,
    headers: { ...(opts.headers || {}), Authorization: `Bearer ${accessToken}` },
    credentials: 'include',
  });
}
await api('/api/auth/me');   // works
await api('/api/stocks');    // ALSO works — same header, same wrapper
```

#### Exact call for `/api/stocks` (and every data endpoint)
```
GET https://<api-host>/api/stocks
Authorization: Bearer <access_token>
```
Real mistakes seen in the wild (each returns a different error — check yours):

| You sent | Server says | Fix |
|----------|-------------|-----|
| `POST /api/stock` | **404 Not Found** | Path is `/api/stocks` (plural) |
| `POST /api/stocks` | **405 Method Not Allowed** | It's a **GET**, not POST |
| `GET /api/stocks` (no header) | **401 Unauthorized** | Add `Authorization: Bearer <token>` |
| `GET /api/stocks` + Bearer | **200 OK** ✅ | correct |

All data endpoints are **GET** (except the auth POSTs). The token to use is the
same `access_token` from login/refresh that already works on `/api/auth/me`.

### Silent refresh (keep the user logged in)
The access token expires after 15 min. Get a new one **without** re-login:

**`POST /api/auth/refresh`** (no body; the browser sends the refresh cookie)
```js
fetch('/api/auth/refresh', { method: 'POST', credentials: 'include' })
```
- `200` → new token envelope (a **rotated** refresh cookie is also set — each refresh
  invalidates nothing server-side yet but issues a fresh cookie).
- `401` → refresh token missing/expired/invalid → **the session is over; route to Login.**

**Recommended strategy (pick one, or combine):**
1. **Proactive:** schedule a refresh at ~`expires_in - 60s` (i.e. ~14 min) via a timer.
2. **Reactive (interceptor):** on any `401` from a protected call, attempt one
   `refresh`; if it succeeds, retry the original request with the new access token;
   if the refresh also `401`s, clear state and redirect to Login. Guard against
   infinite loops (retry a request at most once) and queue concurrent 401s behind a
   single in-flight refresh so you don't fire N parallel refreshes.

### App bootstrap (page reload)
On app load there is no access token in memory (it wasn't persisted). Do:
1. Call `POST /api/auth/refresh`.
   - `200` → you're logged in; store the access token, optionally call `GET /me`.
   - `401` → show the login screen.

### Logout

**`POST /api/auth/logout`** (clears the server cookie)
```js
await fetch('/api/auth/logout', { method: 'POST', credentials: 'include' })
```
Then on the client: discard the in-memory access token and any user state, redirect
to Login. Always do both — clearing the cookie alone doesn't wipe the in-memory token.

### `GET /api/auth/me`
Returns `{ "user": { id, email, name } }` for the Bearer token. Use it to hydrate
the user profile after a refresh, or to validate a token on demand. `401` means the
access token is invalid/expired → refresh.

---

## 7. End-to-end sequence diagrams (text)

**Registration**
```
UI: Create account (email, password)
  └─ POST /send-otp {email, purpose:"register"}      → 200 "OTP sent"
UI: Verify email (enter 6-digit code)
  └─ POST /register {email, otp, password}           → 201 {access_token, user, +refresh cookie}
UI: store access token in memory → redirect to dashboard
```

**Login**
```
UI: Login (email, password)
  └─ POST /login {email, password}                   → 200 {access_token, user, +refresh cookie}
UI: store access token → dashboard
```

**Forgot password**
```
UI: Reset (email)
  └─ POST /send-otp {email, purpose:"forget"}        → 200 (generic)
UI: Enter code + new password
  └─ POST /forget {email, otp, new_password}         → 200 "reset successful"
UI: redirect to Login
```

**Silent refresh / reload**
```
App load (no access token)
  └─ POST /refresh (cookie)      → 200 {access_token} ... OR ... 401 → Login
Access token near expiry
  └─ POST /refresh (cookie)      → 200 new {access_token}
Protected call returns 401
  └─ POST /refresh → retry original once → or Login
```

---

## 8. Rate limits & lockouts (cheat sheet)

These are enforced server-side. Design the UI to respect them so users aren't
surprised by `429`s.

| Guard | Value | Applies to | UI handling |
|-------|-------|-----------|-------------|
| General request rate limit | **10 requests / 60s** per IP+email | login, send-otp, register, forget | On `429`, disable submit + countdown from `Retry-After` |
| OTP resend cooldown | **60 seconds** between `send-otp` calls | send-otp | Disable "Resend code" for 60s |
| OTP resend cap | **5 sends / 60 min** window | send-otp | After cap, show "Try again later" |
| OTP validity (TTL) | **10 minutes** | the code itself | Show a countdown; prompt resend on expiry |
| OTP wrong-attempt lockout | **5 wrong attempts → 15-min lockout** | register, forget | After lockout `429`, block input + countdown |

Notes:
- A lockout from failed **verifications survives resends** — resending a new code does
  not lift an active lockout. Surface the `Retry-After` countdown clearly.
- OTP is **single-use** and **purpose-scoped**: a `register` code cannot be used for
  `forget`, and a code is consumed (deleted) on first successful use.

---

## 9. HTTP status code → UI action reference

| Status | Meaning | Frontend action |
|--------|---------|-----------------|
| `200` / `201` | Success | Proceed; store tokens if present |
| `400` | Bad OTP (invalid/expired) or validation | Inline error under the OTP/field; allow retry |
| `401` | Bad credentials **or** invalid/expired token | Login screen (creds) or trigger refresh (token) |
| `403` | Account disabled | Show "Account disabled — contact support" |
| `404` | No account (forget step 2) | Generic "Invalid code or email" |
| `409` | Email already exists (register) | Link to Login |
| `422` | Request body failed validation (Pydantic) | Fix field formats (email shape, otp length, password length) |
| `429` | Rate-limited / locked out | Disable action; countdown from `Retry-After` |

> `422` comes from FastAPI's schema validation and has a different shape (a
> `detail` **array** of field errors) than the `{ "detail": "string" }` app errors.
> Guard for both: if `detail` is an array, map the first item's `msg`, else render
> the string.

---

## 10. Field validation rules (mirror client-side)

| Field | Rule |
|-------|------|
| `email` | Valid email format (server uses strict `EmailStr`). Compared case-insensitively (lowercased server-side). |
| `password` / `new_password` | 8–128 characters |
| `otp` | Exactly 6 digits |
| `purpose` | `"register"` or `"forget"` (defaults to `"register"` if omitted/invalid) |

---

## 11. Implementation checklist for the frontend team

- [ ] All auth requests use `credentials: 'include'` / `withCredentials: true`.
- [ ] Access token kept **in memory only** (never `localStorage`/`sessionStorage`).
- [ ] Confirm backend `CORS_ORIGINS` includes your exact origin, and you're on HTTPS
      (required for the `SameSite=None; Secure` cookie).
- [ ] App-bootstrap calls `/refresh` to restore a session on reload.
- [ ] A 401 interceptor that refreshes once and retries, with a single-flight guard.
- [ ] Proactive refresh scheduled at ~`expires_in - 60s`.
- [ ] OTP screens: 6-box input, expiry countdown, 60s resend cooldown, lockout handling.
- [ ] Forgot-password step 1 always advances with a neutral message (no enumeration).
- [ ] Every error renders `detail` (handle both string and 422 array shapes).
- [ ] `Retry-After` drives all `429` countdowns.
- [ ] Logout calls `/logout` **and** clears in-memory state.
```
