"""Application configuration, loaded from environment / .env."""

from __future__ import annotations

import os
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


LIVE_FRONTEND_ORIGINS = ("https://tradepalsar-theta.vercel.app", "https://tradepalsar.vercel.app")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Angel One SmartAPI -- primary account.
    angel_api_key: str = ""
    angel_client_id: str = ""
    angel_password: str = ""
    angel_totp_secret: str = ""

    # Angel One SmartAPI -- optional secondary account for rate-limit failover.
    # Angel throttles PER ACCOUNT, so a second login is a second independent
    # budget. When the active account gets throttled (AB1021 / "exceeding access
    # rate"), the pool parks it for `angel_account_cooldown_seconds` and switches
    # to the next healthy one; see app/data/angel_pool.py.
    #
    # All FOUR fields are required for the account to be usable -- generateSession
    # needs client_id + password + TOTP, not just the API key. A partially filled
    # set is ignored (and logged once at startup) rather than failing at runtime.
    angel_api_key_2: str = ""
    angel_client_id_2: str = ""
    angel_password_2: str = ""
    angel_totp_secret_2: str = ""

    # Extra Angel accounts (3rd-5th), all four fields each. They join the
    # GENERAL pool (stock-OI sweep + focus, candles, quotes) after the
    # secondary account: when one is throttled the pool fails over to the
    # next, so every extra account adds a full independent quote budget
    # (5000/hour) to the stock-OI collector with no code change.
    angel_api_key_3: str = ""
    angel_client_id_3: str = ""
    angel_password_3: str = ""
    angel_totp_secret_3: str = ""
    angel_api_key_4: str = ""
    angel_client_id_4: str = ""
    angel_password_4: str = ""
    angel_totp_secret_4: str = ""
    angel_api_key_5: str = ""
    angel_client_id_5: str = ""
    angel_password_5: str = ""
    angel_totp_secret_5: str = ""

    # How long a throttled account is parked before the pool retries it. Angel's
    # burst windows clear in well under a minute; 60s is deliberately
    # conservative so we don't flap back onto a still-limited account.
    angel_account_cooldown_seconds: int = 60
    # REST pacing per Angel account (see app/data/angel_pool.py). Defaults keep
    # every account under Angel's 5,000/hour cap: 1 call / 750 ms = 80/min =
    # 4,800/hour. Calls over budget wait in a queue; nothing is dropped.
    # One REST router over every account (Dec 2026). false = previous split
    # pools (index OI on primary only), kept as a rollback switch.
    angel_router_enabled: bool = True
    angel_rest_min_interval_ms: int = 750
    angel_rest_max_per_min: int = 80
    angel_rest_max_per_hour: int = 4000
    # Per-endpoint caps per account, on top of the combined one above. Angel
    # throttles below its published caps (10/s-500/min-5000/h quote,
    # 3/s-180/min-5000/h candles), so these sit far under them.
    angel_rest_quote_interval_ms: int = 1500
    angel_rest_quote_per_min: int = 30
    angel_rest_quote_per_hour: int = 2000
    angel_rest_candle_interval_ms: int = 1000
    angel_rest_candle_per_min: int = 60
    angel_rest_candle_per_hour: int = 2000
    # Stop routing to an account once this share of an endpoint budget is used
    # (while another account has more room): 0.8 = switch before 80%.
    angel_rest_soft_threshold: float = 0.8
    # After a throttle: cool that account x endpoint, then half speed this long.
    angel_rest_reduced_seconds: int = 600
    # Akamai "Access Denied" (IP block): pause that endpoint on all accounts.
    angel_rest_access_denied_pause_seconds: int = 120

    # --- Live WebSocket feed (SmartWebSocketV2) -------------------------------
    # Angel allows 3 WS connections per client code, 1000 (token, mode) pairs
    # each. The feed spreads its subscriptions over every configured account
    # (primary + secondary) x `angel_ws_connections_per_account`, so 2 accounts
    # give up to 6 x 1000 live tokens with NO per-request rate limit. Lower the
    # per-account count if the same Angel account also streams from somewhere
    # else (e.g. a local dev machine) -- Angel rejects a 4th connection.
    angel_ws_multi_account: bool = True
    angel_ws_connections_per_account: int = 3
    # Headroom under Angel's 1000 so a resubscribe never trips the cap.
    angel_ws_tokens_per_connection: int = 950
    # Tokens per subscribe frame (Angel closes the socket on frames > 64 KB).
    angel_ws_subscribe_chunk: int = 250
    # Stream index spot quotes and (in cash mode) stock-futures OI over the WS,
    # so the index board / futures-OI loops read RAM instead of REST.
    angel_ws_indices: bool = True
    angel_ws_futures_oi: bool = True

    @property
    def angel_accounts(self) -> list[dict[str, str]]:
        """Configured Angel accounts, in failover priority order.

        Only fully-specified accounts are returned. The list may be empty (no
        credentials at all -- valid in REPLAY_MODE); callers that need live data
        raise on an empty pool.
        """
        raw = [
            ("primary", self.angel_api_key, self.angel_client_id,
             self.angel_password, self.angel_totp_secret),
            ("secondary", self.angel_api_key_2, self.angel_client_id_2,
             self.angel_password_2, self.angel_totp_secret_2),
        ]
        accounts = []
        for name, key, client_id, password, totp in raw:
            if all([key, client_id, password, totp]):
                accounts.append({
                    "name": name, "api_key": key, "client_id": client_id,
                    "password": password, "totp_secret": totp,
                })
        return accounts

    @property
    def angel_oi_account(self) -> list[dict[str, str]]:
        if all([self.angel_api_key, self.angel_client_id,
                self.angel_password, self.angel_totp_secret]):
            return [{
                "name": "primary-oi",
                "api_key": self.angel_api_key,
                "client_id": self.angel_client_id,
                "password": self.angel_password,
                "totp_secret": self.angel_totp_secret,
            }]
        return []

    @property
    def angel_general_account(self) -> list[dict[str, str]]:
        """General-pool accounts in failover order: secondary, then extras 3-5.

        Zero cross-failover: never falls back to the OI pool's primary account.
        Only fully specified accounts are used.
        """
        raw = [
            ("secondary-general", self.angel_api_key_2, self.angel_client_id_2,
             self.angel_password_2, self.angel_totp_secret_2),
            ("extra-3", self.angel_api_key_3, self.angel_client_id_3,
             self.angel_password_3, self.angel_totp_secret_3),
            ("extra-4", self.angel_api_key_4, self.angel_client_id_4,
             self.angel_password_4, self.angel_totp_secret_4),
            ("extra-5", self.angel_api_key_5, self.angel_client_id_5,
             self.angel_password_5, self.angel_totp_secret_5),
        ]
        return [
            {"name": n, "api_key": k, "client_id": c, "password": p, "totp_secret": t}
            for n, k, c, p, t in raw
            if all([k, c, p, t])
        ]

    @property
    def angel_rest_accounts(self) -> list[dict[str, str]]:
        """Every fully specified account, for the single REST router.

        One router serves index OI, stock OI, quotes and candles alike, so idle
        capacity on any account is usable by any workload.
        """
        raw = [
            ("primary", self.angel_api_key, self.angel_client_id,
             self.angel_password, self.angel_totp_secret),
            ("secondary", self.angel_api_key_2, self.angel_client_id_2,
             self.angel_password_2, self.angel_totp_secret_2),
            ("extra-3", self.angel_api_key_3, self.angel_client_id_3,
             self.angel_password_3, self.angel_totp_secret_3),
            ("extra-4", self.angel_api_key_4, self.angel_client_id_4,
             self.angel_password_4, self.angel_totp_secret_4),
            ("extra-5", self.angel_api_key_5, self.angel_client_id_5,
             self.angel_password_5, self.angel_totp_secret_5),
        ]
        return [
            {"name": n, "api_key": k, "client_id": c, "password": p, "totp_secret": t}
            for n, k, c, p, t in raw
            if all([k, c, p, t])
        ]

    @property
    def angel_rest_endpoint_limits(self) -> dict[str, tuple[float, int, int]]:
        return {
            "quote": (self.angel_rest_quote_interval_ms / 1000.0,
                      self.angel_rest_quote_per_min, self.angel_rest_quote_per_hour),
            "candle": (self.angel_rest_candle_interval_ms / 1000.0,
                       self.angel_rest_candle_per_min, self.angel_rest_candle_per_hour),
        }

    # Market timings (IST). Stored as "HH:MM" strings, parsed in core.timeframes.
    market_open: str = "09:15"
    market_close: str = "15:40"

    # Engine
    replay_mode: bool = False
    replay_file: str = "data/replay_sample.json"
    # Price source for stocks: futures (nearest-expiry FUTSTK) vs cash equity.
    # EQUITY by default (decision 2026-07-02): candles/CZ/SP must match the
    # stock chart the trader compares against. OI always uses futures tokens.
    use_futures_prices: bool = False

    # --- Stock option OI (Stock OI + Sectorial OI pages) ----------------------
    # 0 = sum the FULL nearest-expiry chain (matches Sensibull / NSE totals and
    # keeps the strike set fixed through the day). N > 0 = only ATM +/- N strikes
    # (cheaper, but totals then cover only part of the chain).
    stock_oi_strikes_around: int = 0
    # Legacy name, no longer read by the collector (the old 3-min full-chain
    # sweep could not fit Angel's 5000 quotes/hour cap). Kept so an existing
    # STOCK_OI_BUCKET_MINUTES env var does not break settings parsing.
    stock_oi_bucket_minutes: int = 3
    # Two-tier collector (Dec 2026), sized for Angel's getMarketData limits
    # (10/s, 500/min, 5000/hour PER ACCOUNT):
    #  * ALL-STOCKS SWEEP: full chain of every F&O stock (~400 calls). A new
    #    sweep starts at most every `stock_oi_sweep_minutes`; if a sweep takes
    #    longer, the next one starts as soon as it ends. More Angel accounts in
    #    the pool -> faster sweeps -> fresher sector data, with no code change.
    #  * FOCUS: the stock(s) open on the Stock OI page (+ the fixed list below),
    #    full chain every `stock_oi_focus_interval_seconds` (~3 calls each).
    # Every row is stamped with the IST minute its quotes actually arrived.
    stock_oi_sweep_minutes: int = 5
    stock_oi_focus_interval_seconds: int = 60
    # Max stocks refreshed per focus cycle (each ~2-3 calls). Raise it as
    # Angel accounts are added.
    stock_oi_focus_max: int = 5
    # A stock stays "focused" this long after the page last asked for it.
    stock_oi_focus_ttl_seconds: int = 600
    # Keep a stock viewed today in the focus tier until the end of the IST day
    # (the TTL above then only applies when this is off). Without it the
    # 1-minute collection stopped whenever nobody had the page open and the
    # Stock OI charts were cut (Dec 10 2026).
    stock_oi_focus_sticky_day: bool = True
    # Largest share (0..1) of EVERY Angel account's budget that stock-OI work
    # (all-stocks sweep + focus + gap backfill together) may use. The rest is
    # always left for the other pages (prices, index OI, candles, quotes); a
    # stock-OI call over its share waits instead of taking from them.
    stock_oi_budget_share: float = 0.5
    # Fill the minutes a focused stock is missing today (09:15 to its first
    # snapshot, and any outage) from Angel's historical OI (getOIData, one
    # call per contract, once per stock per day). Rows are inserted only where
    # no snapshot exists and only after the rebuilt totals match the live
    # snapshots within `stock_oi_backfill_tolerance_pct`.
    stock_oi_backfill_enabled: bool = True
    stock_oi_backfill_tolerance_pct: float = 1.0
    # Comma-separated symbols always refreshed every focus cycle (a watchlist
    # that keeps a full 1-min history even when nobody has the page open).
    stock_oi_focus_symbols: str = ""
    # Sectors whose stocks the all-stocks sweep collects: comma list of
    # Sectorial OI sector names, or "ALL". The full 200+ stock universe does not
    # fit one Angel account's quote limits (Dec 4 2026: one sweep took 7637 s
    # instead of 15 min, so no close was captured and the next day's changes
    # were wrong). The Sectorial OI page shows only these sectors; the Stock OI
    # page still works for ANY stock through the focus tier.
    # Dec 10 2026: "ALL" every 5 min now that the REST router spreads calls over
    # every account and stock-OI is capped at `stock_oi_budget_share` of each.
    stock_oi_sectors: str = "ALL"
    # NSE trading holidays (YYYY-MM-DD, comma list). Used to find the previous
    # trading session when checking that a stored close is not stale.
    nse_holidays: str = ""
    # Sweep results are saved every N completed symbols, so the page fills in
    # while a sweep is running and a restart loses at most one chunk.
    stock_oi_save_chunk: int = 20
    # Grid (minutes) of the sector intraday chart; values are forward-filled.
    sector_oi_chart_step_minutes: int = 5
    # Unit of Angel's `opnInterest` for NFO options. Angel reports quantity
    # (shares), the same unit Sensibull shows. Set "contracts" only if a raw
    # dump (scripts/dump_stock_oi.py) proves otherwise; values are then x lot.
    angel_oi_unit: str = "shares"
    # A symbol whose total OI moves more than this % between two consecutive
    # snapshots is held back until the next sweep confirms it.
    stock_oi_jump_pct: float = 25.0
    # A symbol is saved only when at least this share of its option tokens
    # came back in the sweep (a partial fetch must never look like an OI drop).
    stock_oi_min_coverage: float = 0.98
    # The legacy 5-min per-contract `sectorial_oi_snapshots` collector repeats
    # the same Angel sweep. The sector endpoints read `stock_option_oi`, so it
    # is off by default to give the REST budget to the full-chain sweep.
    sectorial_snapshot_collector: bool = False

    # Persistence (Neon Postgres in production; SQLite for local/tests).
    # Neon example: postgresql+asyncpg://user:pass@ep-xxx.region.aws.neon.tech/db
    database_url: str = "sqlite+aiosqlite:///./doge.db"
    # Persist raw 1-minute candles? They're the only bulky table and get a TTL.
    persist_candles: bool = True
    # Days to keep 1-minute candles before the daily cleanup job deletes them.
    # Signal tables (CZ/breakout/SP/sector) are never auto-deleted. Kept short
    # (Neon free-tier storage) -- only the last few sessions are needed for
    # backfill/rehydrate; older raw candles are dropped daily.
    candle_retention_days: int = 4
    # Write engine outputs to the DB at all (off = pure in-memory, e.g. tests).
    persistence_enabled: bool = True

    log_level: str = "INFO"

    # --- Dev / testing overrides --------------------------------------------
    # When true, OTP verification is SKIPPED (any 6-digit code works).
    # Also allows register without send-otp first. FOR LOCAL TESTING ONLY.
    dev_bypass_otp: bool = False

    # --- Response caching / compression ------------------------------------
    # How long a dashboard GET response is served from the in-memory cache
    # (the frontend polls /api/stocks on ~10s ticks; a few-second-old answer is
    # fine and avoids rebuilding the 210-stock payload on every hit).
    response_cache_ttl: int = 5

    # --- OI analytics: Redis cache + full-expiry collector -----------------
    # Optional Redis URL (e.g. "redis://user:pass@host:6379/0"). Empty disables
    # the Redis cache entirely (the history endpoint then computes every time,
    # and nothing is cached across users). Backed by redis.asyncio.
    redis_url: str = ""
    # Whole-response cache TTL. Used only when no `expiries` filter is given,
    # since the per-bucket keys below are per-expiry and cannot otherwise be
    # enumerated.
    #
    # This is NOT a staleness bound: the cache key embeds the current bucket
    # (see build_cache_key), so the key itself rotates every 5 min and the
    # entry is unreachable long before it expires. The TTL only garbage-
    # collects keys nobody asks for again. Just under one bucket window keeps
    # that collection prompt.
    oi_history_cache_ttl: int = 290
    # A COMPLETED bucket is IMMUTABLE: the market has moved past it and the
    # collector never rewrites it. So the TTL is not bounded by staleness (it
    # can never be stale) -- it is bounded by two other things:
    #
    #   1. Postgres retention. INDEX_OI_RETENTION_TRADING_DAYS = 3, so a key
    #      outliving that would describe rows that no longer exist. Caching
    #      beyond the source of truth buys nothing.
    #   2. Memory. Measured at ~12.6 KB per strike-bucket key; a full session
    #      (9 indices x ~6 expiries x 76 buckets x 2 keyspaces) is ~52 MB/day.
    #
    # 24h keeps exactly one session and costs ~52 MB. The previous 6h was a
    # mistake: the 09:15 bucket expired at 15:15, dropping immutable data
    # fifteen minutes BEFORE the close, so late-session reads of the morning
    # re-hit Postgres for rows that could never have changed.
    #
    # NOTE: this Redis runs maxmemory=0 / noeviction, so TTLs are the ONLY
    # thing bounding memory. Raising this to 72h (~156 MB, matching DB
    # retention) is safe only if Redis has the headroom.
    oi_bucket_ttl: int = 86400          # 24h: one full session, expires overnight
    # The in-progress bucket is genuinely mutable -- the collector is still
    # writing it (~60s poll cadence), so this stays below one poll interval.
    # If the poll interval ever shortens, this must shorten with it.
    oi_bucket_live_ttl: int = 30
    # Background collector: persist ALL tradable expiries (not just the nearest
    # ~6) so a history request for any offered expiry is served from the DB
    # instead of triggering the slow synchronous Angel live-fetch fallback.
    oi_collector_enabled: bool = True
    # Cadence of the all-expiry collector in seconds. It is low-priority and
    # budget-guarded (skips when Angel's shared REST budget is low), so far-out
    # expiries get captured at roughly this cadence rather than every 3 min.
    oi_collector_interval_seconds: int = 150

    # --- Render warm-up -----------------------------------------------------
    # Render's free tier spins the instance down after ~15 min idle. A periodic
    # ping to the app's own external URL keeps it awake once running. The URL is
    # auto-derived from RENDER_EXTERNAL_URL (set by Render) unless overridden.
    warm_ping_enabled: bool = True
    warm_ping_interval_seconds: int = 600  # every 10 min < 15 min idle cutoff
    warm_ping_url: str = ""  # "" -> RENDER_EXTERNAL_URL

    @property
    def warm_ping_target(self) -> str:
        """External base URL used for the keep-alive ping, or "" if unknown."""
        if self.warm_ping_url.strip():
            return self.warm_ping_url.strip().rstrip("/")
        return os.environ.get("RENDER_EXTERNAL_URL", "").strip().rstrip("/")

    # Stock logos. Angel's feed carries no logo, so we attach a URL per symbol.
    # logo.dev serves real NSE logos by "<SYMBOL>.NS" but needs a publishable
    # token (free tier); set LOGO_DEV_TOKEN to enable real logos. Without it,
    # every stock still gets a clean generated badge (ui-avatars) so the logo
    # field is never empty and never a broken image.
    logo_dev_token: str = ""

    # CORS: comma-separated allowed origins for the browser frontend.
    # Defaults cover the deployed Vercel frontend + local dev. Override with the
    # CORS_ORIGINS env var (use "*" to allow any origin during early dev).
    cors_origins: str = (
        "https://tradepalsar-theta.vercel.app,"
        "https://tradepalsar.vercel.app,"
        "https://stockmarket-tau.vercel.app,"
        "https://tradepalsarfrontend.vercel.app,"
        "http://localhost:3000,"
        "http://localhost:5173"
    )

    # This project's Vercel deployment / preview URLs (team-scoped, so another
    # account's "tradepalsar-*" project cannot match). Full-match regex.
    cors_origin_regex: str = (
        r"https://tradepalsar-[a-z0-9-]+-harshildesai152-gmailcoms-projects\.vercel\.app"
    )

    @property
    def cors_origin_list(self) -> list[str]:
        out = [o.strip() for o in self.cors_origins.split(",") if o.strip()]
        # The live frontend stays allowed even when CORS_ORIGINS overrides the
        # defaults: a list without it blocks login with a CORS error.
        if "*" not in out:
            out += [o for o in LIVE_FRONTEND_ORIGINS if o not in out]
        return out

    # --- Auth ---------------------------------------------------------------
    # Secret for signing JWTs. MUST be overridden in prod via JWT_SECRET.
    jwt_secret: str = "dev-only-change-me-in-production"  # see DEFAULT_JWT_SECRET / _harden
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 15  # short-lived access token
    refresh_token_days: int = 7  # long-lived refresh (HTTP-only cookie)
    otp_ttl_minutes: int = 10  # how long a registration OTP is valid
    # OTP anti-abuse:
    otp_resend_cooldown_seconds: int = 60  # min gap between send-otp calls
    otp_max_sends_per_window: int = 5  # resends allowed per window
    otp_send_window_minutes: int = 60  # resend-count window
    otp_max_verify_fails: int = 5  # failed verifies before lockout
    otp_lockout_minutes: int = 15  # lockout duration after too many fails
    # Simple per-IP+email request rate limiting on auth endpoints:
    auth_rate_limit: int = 10  # requests
    auth_rate_window_seconds: int = 60  # per this window
    # Per-IP caps across ALL emails, so rotating the email address (password
    # spraying, inbox bombing) does not reset the limit.
    auth_ip_rate_limit: int = 30  # login/register/forget requests per IP
    auth_ip_rate_window_seconds: int = 300
    otp_ip_send_limit: int = 10  # send-otp requests per IP (any email)
    otp_ip_send_window_seconds: int = 600
    # Account lockout after repeated wrong passwords (stored on the user row,
    # so it survives restarts and IP changes).
    login_max_failures: int = 5
    login_lockout_minutes: int = 15
    # Refresh cookie attributes. Cross-site (Vercel <-> Render) needs
    # SameSite=None + Secure. Set cookie_domain only if you need it shared.
    cookie_secure: bool = True
    cookie_samesite: str = "none"  # "none" | "lax" | "strict"
    cookie_domain: str = ""  # empty = host-only cookie

    # --- Email (Brevo / SendGrid-family transactional API) ------------------
    brevo_api_key: str = ""  # empty -> OTP is logged instead of sent
    # Must be a Brevo-VERIFIED sender. Currently the verified sender is the
    # Gmail address below; using an unverified from-address silently fails to
    # deliver. Verify a domain in Brevo to use a branded no-reply@ later.
    email_from: str = "rikenjasoliya19@gmail.com"
    email_from_name: str = "Trade Palsar"


DEFAULT_JWT_SECRET = "dev-only-change-me-in-production"


def is_production() -> bool:
    """True when running on Render (or another host that sets ENVIRONMENT=production)."""
    return bool(os.environ.get("RENDER")) or os.environ.get("ENVIRONMENT", "").lower() == "production"


def _harden(cfg: Settings) -> Settings:
    """Refuse unsafe auth settings in production.

    * A missing / default JWT_SECRET would let anyone forge a login token with
      the secret that is printed in this public repo. Use a random per-process
      secret instead: sessions then only last until the next restart, but no
      token can be forged.
    * DEV_BYPASS_OTP switches email verification off; it is ignored in prod.
    """
    if not is_production():
        return cfg
    import logging
    import secrets as _secrets

    log = logging.getLogger(__name__)
    update: dict = {}
    if not cfg.jwt_secret or cfg.jwt_secret == DEFAULT_JWT_SECRET:
        log.critical(
            "JWT_SECRET is not set: using a random secret for this process. "
            "Set JWT_SECRET in the Render environment so logins survive restarts."
        )
        update["jwt_secret"] = _secrets.token_urlsafe(48)
    if cfg.dev_bypass_otp:
        log.critical("DEV_BYPASS_OTP is set in production and is being IGNORED.")
        update["dev_bypass_otp"] = False
    return cfg.model_copy(update=update) if update else cfg


@lru_cache
def get_settings() -> Settings:
    return _harden(Settings())
