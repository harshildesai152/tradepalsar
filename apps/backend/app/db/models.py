"""ORM models for the DOGE backend.

Design notes
------------
* `candle_1m` is the only bulky table. It carries `trade_date` (a plain DATE)
  so the daily cleanup can delete a whole day with an indexed range scan, and
  so rehydration can pull just today's candles cheaply.
* Signal tables (sector_scope_snapshot, sp_ranking, breakout_event, cz_event)
  are small and kept indefinitely -- they are the trade-decision history.
* All timestamps are stored timezone-aware (UTC under the hood); the engine
  works in IST and converts at the edges.
"""
from __future__ import annotations

from datetime import date, datetime

from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class Instrument(Base):
    __tablename__ = "instruments"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    token: Mapped[str] = mapped_column(String(32), index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    sector: Mapped[str] = mapped_column(String(64), index=True)
    is_nifty: Mapped[bool] = mapped_column(Boolean, default=False)
    is_liquid: Mapped[bool] = mapped_column(Boolean, default=False)
    is_fo: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Candle1m(Base):
    """Raw 1-minute OHLC. The TTL table -- deleted after CANDLE_RETENTION_DAYS."""
    __tablename__ = "candle_1m"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[float] = mapped_column(Float, default=0.0)

    __table_args__ = (
        UniqueConstraint("symbol", "start", name="uq_candle_symbol_start"),
        Index("ix_candle_date_symbol", "trade_date", "symbol"),
    )


class SectorScopeSnapshot(Base):
    """One row per sector per scope refresh (Part 1)."""
    __tablename__ = "sector_scope_snapshot"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    market_direction: Mapped[str] = mapped_column(String(8))
    sector: Mapped[str] = mapped_column(String(64))
    strength: Mapped[float] = mapped_column(Float)
    rank: Mapped[int] = mapped_column(Integer)


class SPRanking(Base):
    """A persisted SP ranking row (Part 2). One row per stock per snapshot.

    `phase` is "INITIAL" (5M-locked) or "FINAL" (1H). `scope` is the sector
    name, or "OVERALL" for the cross-sector Top-30.
    """
    __tablename__ = "sp_ranking"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    phase: Mapped[str] = mapped_column(String(8))          # INITIAL | FINAL
    scope: Mapped[str] = mapped_column(String(64))         # sector | "OVERALL"
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    category: Mapped[str] = mapped_column(String(20))      # NIFTY | NON_NIFTY | NON_NIFTY_LIQUID
    rank: Mapped[int] = mapped_column(Integer)
    sp_5m: Mapped[float | None] = mapped_column(Float, nullable=True)
    sp_10m: Mapped[float | None] = mapped_column(Float, nullable=True)
    sp_15m: Mapped[float | None] = mapped_column(Float, nullable=True)
    sp_30m: Mapped[float | None] = mapped_column(Float, nullable=True)
    sp_1h: Mapped[float | None] = mapped_column(Float, nullable=True)


class BreakoutEvent(Base):
    """A 1H-zone breakout/breakdown (Part 3)."""
    __tablename__ = "breakout_event"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    sector: Mapped[str] = mapped_column(String(64))
    direction: Mapped[str] = mapped_column(String(10))     # BREAKOUT | BREAKDOWN
    one_hour_sp: Mapped[float] = mapped_column(Float)
    one_hour_high: Mapped[float] = mapped_column(Float)
    one_hour_low: Mapped[float] = mapped_column(Float)
    breakout_price: Mapped[float] = mapped_column(Float)
    breakout_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    rank: Mapped[int | None] = mapped_column(Integer, nullable=True)

    __table_args__ = (
        UniqueConstraint("trade_date", "symbol", name="uq_breakout_day_symbol"),
    )


class CZEventRow(Base):
    """A Consolidation Zone formation / continuation / breakout (Part 4 & 4B)."""
    __tablename__ = "cz_event"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    sector: Mapped[str] = mapped_column(String(64))
    cz_number: Mapped[int] = mapped_column(Integer)
    base_high: Mapped[float] = mapped_column(Float)
    base_low: Mapped[float] = mapped_column(Float)
    cz_range: Mapped[float] = mapped_column(Float)
    formation_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    breakout_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(12))        # FORMING|ACTIVE|BREAKOUT|EXPIRED
    signal: Mapped[str] = mapped_column(String(12))        # FORMATION|BREAKOUT|BREAKDOWN

    __table_args__ = (
        UniqueConstraint("trade_date", "symbol", "cz_number", name="uq_cz_day_symbol_num"),
    )


class OIBaseline(Base):
    """End-of-day futures OI per stock, used as the next day's change baseline.

    One row per (symbol, trade_date). On startup the engine loads the latest
    available row per symbol as prev_day_oi.
    """
    __tablename__ = "oi_baseline"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    oi: Mapped[float] = mapped_column(Float)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("symbol", "trade_date", name="uq_oi_symbol_date"),
    )


class OI5m(Base):
    """Intraday futures OI time series, one row per (symbol, 5-min bucket).

    A slow-moving snapshot (OI barely changes minute-to-minute), sampled every
    5 minutes so a day is ~16k rows instead of ~78k. Like candle_1m this is a
    TTL table -- cleaned up after CANDLE_RETENTION_DAYS. Enables OI history /
    charts / backtest, which the latest-only in-memory snapshot cannot.
    """
    __tablename__ = "oi_5m"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    bucket: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # 5-min bucket start (IST)
    oi: Mapped[float] = mapped_column(Float)
    ltp: Mapped[float] = mapped_column(Float, default=0.0)
    price_change_pct: Mapped[float] = mapped_column(Float, default=0.0)

    __table_args__ = (
        UniqueConstraint("symbol", "bucket", name="uq_oi5m_symbol_bucket"),
        Index("ix_oi5m_date_symbol", "trade_date", "symbol"),
    )


class IndexOIStrike5m(Base):
    """Intraday index option-chain OI, one row per (index, expiry, strike, 3-min bucket).

    Captures the FULL strike-wise Call/Put OI chain for every index the
    dashboard tracks, sampled every 3 minutes, so the past option chain can be
    replayed/charted (the in-memory analytics keep only the latest snapshot).

    Short-lived by design: an option chain is only interesting for the current
    expiry, so rows are kept for a small number of TRADING days and then pruned
    (see cleanup_old_index_oi). Sized ~5 indices x ~31 strikes x 125 buckets =
    ~19k rows/day.
    """
    __tablename__ = "index_oi_strike_5m"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    index_name: Mapped[str] = mapped_column(String(32), index=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    bucket: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # 3-min bucket start (IST)
    expiry: Mapped[str] = mapped_column(String(16), default="", index=True)
    strike: Mapped[float] = mapped_column(Float)
    call_oi: Mapped[float] = mapped_column(Float, default=0.0)
    put_oi: Mapped[float] = mapped_column(Float, default=0.0)
    call_oi_change: Mapped[float] = mapped_column(Float, default=0.0)
    put_oi_change: Mapped[float] = mapped_column(Float, default=0.0)
    call_ltp: Mapped[float] = mapped_column(Float, default=0.0)
    put_ltp: Mapped[float] = mapped_column(Float, default=0.0)
    call_volume: Mapped[float] = mapped_column(Float, default=0.0)
    put_volume: Mapped[float] = mapped_column(Float, default=0.0)

    __table_args__ = (
        UniqueConstraint("index_name", "bucket", "expiry", "strike",
                         name="uq_idxoi_index_bucket_expiry_strike"),
        Index("ix_idxoi_date_index_expiry", "trade_date", "index_name", "expiry"),
    )


class IndexOISummary5m(Base):
    """Intraday index-level OI summary, one row per (index, expiry, 3-min bucket).

    The per-index roll-up (PCR, Max Pain, total call/put OI, spot) that sits on
    top of IndexOIStrike5m -- stored alongside so summary reads (PCR-over-day
    charts) don't have to re-aggregate every strike. Same TRADING-day retention.
    """
    __tablename__ = "index_oi_summary_5m"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    index_name: Mapped[str] = mapped_column(String(32), index=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    bucket: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # 3-min bucket start (IST)
    expiry: Mapped[str] = mapped_column(String(16), default="", index=True)
    spot: Mapped[float] = mapped_column(Float, default=0.0)
    atm_strike: Mapped[float] = mapped_column(Float, default=0.0)
    total_call_oi: Mapped[float] = mapped_column(Float, default=0.0)
    total_put_oi: Mapped[float] = mapped_column(Float, default=0.0)
    total_call_oi_change: Mapped[float] = mapped_column(Float, default=0.0)
    total_put_oi_change: Mapped[float] = mapped_column(Float, default=0.0)
    pcr_oi: Mapped[float] = mapped_column(Float, default=0.0)
    pcr_volume: Mapped[float] = mapped_column(Float, default=0.0)
    max_pain: Mapped[float] = mapped_column(Float, default=0.0)

    __table_args__ = (
        UniqueConstraint("index_name", "bucket", "expiry", name="uq_idxoisum_index_bucket_expiry"),
        Index("ix_idxoisum_date_index_expiry", "trade_date", "index_name", "expiry"),
    )


class StockOptionOI(Base):
    """Intraday per-stock option-chain OI, one row per (symbol, snapshot bucket).

    UNIT: call_oi / put_oi are SHARES (Angel `opnInterest` = quantity, the
    unit Sensibull shows), summed over the FULL nearest-expiry OPTSTK chain
    (STOCK_OI_STRIKES_AROUND=0). They are never multiplied by lot or price.

    `strikes` holds the per-strike detail of the same snapshot as JSON
    {strike: [ce_oi, pe_oi, ce_ltp, pe_ltp]}: one entry per (strike, CE/PE)
    by construction, so a retry or duplicate quote can never double a strike,
    and (symbol, bucket) is unique so a retried write replaces, never adds.
    Build-up / unwinding are computed per strike from it.

    spot / fut are the equity and futures LTPs from their OWN tokens, with
    their own previous closes. Bucket = 3 min anchored at 09:15 IST.
    ~210 stocks x 126 buckets ~= 26k rows/day; pruned to the last trading day.
    """
    __tablename__ = "stock_option_oi"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    bucket: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # 1-min bucket start (IST)
    call_oi: Mapped[float] = mapped_column(Float, default=0.0)
    put_oi: Mapped[float] = mapped_column(Float, default=0.0)
    # INR value of the same strikes: sum(oi * lot_size * ltp) per side.
    call_val: Mapped[float] = mapped_column(Float, default=0.0)
    put_val: Mapped[float] = mapped_column(Float, default=0.0)
    expiry: Mapped[date | None] = mapped_column(Date, nullable=True)
    strikes: Mapped[str | None] = mapped_column(Text, nullable=True)
    spot: Mapped[float] = mapped_column(Float, default=0.0)
    spot_prev: Mapped[float] = mapped_column(Float, default=0.0)
    fut: Mapped[float] = mapped_column(Float, default=0.0)
    fut_prev: Mapped[float] = mapped_column(Float, default=0.0)

    __table_args__ = (
        UniqueConstraint("symbol", "bucket", name="uq_stockoi_symbol_bucket"),
        Index("ix_stockoi_date_symbol", "trade_date", "symbol"),
    )


class StockOptionOIBaseline(Base):
    """End-of-day per-stock option-chain OI totals = next day's change baseline.

    One row per (symbol, trade_date). Every intraday Chng% in the timed OI
    module is measured against the previous day's close stored here.
    """
    __tablename__ = "stock_option_oi_baseline"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    call_oi: Mapped[float] = mapped_column(Float, default=0.0)
    put_oi: Mapped[float] = mapped_column(Float, default=0.0)
    call_val: Mapped[float] = mapped_column(Float, default=0.0)
    put_val: Mapped[float] = mapped_column(Float, default=0.0)
    expiry: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Per-strike closing OI {strike: [ce_oi, pe_oi, ce_ltp, pe_ltp]} -- the
    # previous-day baseline every per-strike change is measured against.
    strikes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Bucket the baseline was taken from (15:30 when the session ran to the end).
    source_bucket: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Where the close came from: "nse_bhavcopy" (official, same as Sensibull /
    # NSE option chain) or "angel_close" (our own post-close snapshot, fallback).
    source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("symbol", "trade_date", name="uq_stockoi_baseline_symbol_date"),
    )


class LogoCache(Base):
    """Persistent cache of stock logo images.

    logo.dev has a monthly request cap, so each symbol's logo is fetched ONCE
    (ever), stored here, and served from /api/logo/{symbol} thereafter. Living
    in the DB (not ephemeral disk) means it survives every Render redeploy, so
    lifetime logo.dev usage is ~one request per symbol -- a rounding error
    against the quota. ~10KB/logo x ~210 symbols = ~2MB total.

    `ok=False` caches a NEGATIVE result (logo.dev had no logo) so we don't
    re-hit the API for known-missing symbols; the endpoint serves the generated
    fallback badge instead.
    """
    __tablename__ = "logo_cache"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    content_type: Mapped[str] = mapped_column(String(64), default="image/png")
    data: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AppLog(Base):
    """Operational log of scheduled jobs and notable engine events."""
    __tablename__ = "app_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    level: Mapped[str] = mapped_column(String(10))
    event: Mapped[str] = mapped_column(String(64))
    detail: Mapped[str] = mapped_column(Text, default="")


class SystemSetting(Base):
    """Key-value persistence for system-wide app settings/toggles."""
    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))



# --- Auth --------------------------------------------------------------------

class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(128))
    password_hash: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Subscription. "free" | "premium" (app.core.plans). `plan_expires_at`
    # NULL on a paid plan means no end date (lifetime); on free it is unused.
    plan: Mapped[str] = mapped_column(String(20), default="free", server_default="free")
    plan_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    plan_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class EmailOTP(Base):
    """Short-lived OTP for email verification (register / forget).

    One active OTP per (email, purpose). Carries anti-abuse state that survives
    resends: `send_count` (resend cap), `last_sent_at` (cooldown), `fail_count`
    + `locked_until` (verification lockout that a new send does NOT reset).
    """
    __tablename__ = "email_otp"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), index=True)
    purpose: Mapped[str] = mapped_column(String(20), default="register")
    code_hash: Mapped[str] = mapped_column(String(255))   # store hash, not plaintext
    name: Mapped[str] = mapped_column(String(128), default="")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Anti-abuse (persist across resends within the rolling window):
    last_sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    send_count: Mapped[int] = mapped_column(Integer, default=0)      # resends this window
    window_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    fail_count: Mapped[int] = mapped_column(Integer, default=0)      # failed verifies
    locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("email", "purpose", name="uq_otp_email_purpose"),
    )


# --- Journal -----------------------------------------------------------------

class JournalTrade(Base):
    __tablename__ = "journal_trade"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    market: Mapped[str] = mapped_column(String(16))          # STOCK | OPTION | FUTURES
    symbol: Mapped[str] = mapped_column(String(64), index=True)
    direction: Mapped[str] = mapped_column(String(8))        # LONG | SHORT
    target: Mapped[float | None] = mapped_column(Float, nullable=True)
    stop_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    tags: Mapped[Any] = mapped_column(JSON, default=list)
    emotion: Mapped[str | None] = mapped_column(String(32), nullable=True)
    confidence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mistakes: Mapped[Any] = mapped_column(JSON, default=list)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    screenshots: Mapped[Any] = mapped_column(JSON, default=list)  # list of URL strings
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class JournalLeg(Base):
    """Individual execution inside a trade (partial fills, scale-ins/outs)."""
    __tablename__ = "journal_leg"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("journal_trade.id", ondelete="CASCADE"), index=True
    )
    action: Mapped[str] = mapped_column(String(8))           # BUY | SELL
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    qty: Mapped[int] = mapped_column(Integer)
    price: Mapped[float] = mapped_column(Float)
    fee: Mapped[float] = mapped_column(Float, default=0.0)


class JournalNote(Base):
    __tablename__ = "journal_note"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class JournalSetup(Base):
    """User's custom strategy name list (chips in the trade modal)."""
    __tablename__ = "journal_setup"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(60))

    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_setup_user_name"),
    )


class JournalScreenshot(Base):
    """Raw image bytes stored in Postgres (no CDN needed for MVP)."""
    __tablename__ = "journal_screenshot"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("journal_trade.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    data: Mapped[bytes] = mapped_column(LargeBinary)
    content_type: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class JournalStore(Base):
    """Per-user JSON records for the journal page that have no table of their own.

    Keys (see app/api/routes/journal.py, STORE_KEY_RE):
      settings            setup lists, daily risk limits, charge rates
      day:YYYY-MM-DD      daily journal entry (plan, review, mood, rules, grade, ...)
      review:week:DATE    weekly review / review:month:YYYY-MM monthly review
      note:ID             note extras (type tag, pinned, linked trade)
      trade:ID            trade extras (charges estimated automatically)
    """
    __tablename__ = "journal_store"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(80))
    value: Mapped[Any] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("user_id", "key", name="uq_journal_store_user_key"),
    )


class JournalImage(Base):
    """Journal images not tied to one trade row (daily-entry and trade screenshots
    uploaded before the trade is saved). Served at GET /api/journal/images/{id}."""
    __tablename__ = "journal_image"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    data: Mapped[bytes] = mapped_column(LargeBinary)
    content_type: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# --- Signals -----------------------------------------------------------------

class Signal(Base):
    """Analyst trade signals broadcast to sub-brokers."""
    __tablename__ = "signals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    signal_type: Mapped[str] = mapped_column(String(4), nullable=False)   # BUY | SELL
    entry: Mapped[float] = mapped_column(Float, nullable=False)
    sl: Mapped[float] = mapped_column(Float, nullable=False)
    tp: Mapped[float] = mapped_column(Float, nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="active")
    created_by: Mapped[str | None] = mapped_column(String(128), nullable=True)


# --- Watchlist ---------------------------------------------------------------

class Watchlist(Base):
    """A named watchlist belonging to a user. One is flagged is_default."""
    __tablename__ = "watchlists"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_email: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("user_email", "name", name="uq_watchlist_user_name"),
    )


class WatchlistEntry(Base):
    """A symbol pinned inside a named watchlist."""
    __tablename__ = "watchlist"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_email: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    watchlist_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("watchlists.id", ondelete="CASCADE"),
        nullable=True, index=True,
    )
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    sector: Mapped[str] = mapped_column(String(64), default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("watchlist_id", "symbol", name="uq_watchlist_entry"),
    )


# --- Chat --------------------------------------------------------------------

class ChatRoom(Base):
    """Chat room (e.g. 'general', 'signals-room').

    Trade Sharing rooms (ids prefixed "ts_") also use the nullable columns
    below; who may read or post is decided by `ChatRoomMember`.
    """
    __tablename__ = "chat_rooms"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    kind: Mapped[str | None] = mapped_column(String(16), nullable=True)  # group | direct
    owner_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # "<low user id>:<high user id>" so two people only ever get one private room.
    direct_key: Mapped[str | None] = mapped_column(String(48), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("uq_chat_rooms_direct_key", "direct_key", unique=True),)


class ChatRoomMember(Base):
    """Membership of a Trade Sharing room. No row = no access."""
    __tablename__ = "chat_room_members"

    room_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("chat_rooms.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    role: Mapped[str] = mapped_column(String(16))  # owner | admin | member | viewer
    last_read_id: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ChatRoomInvite(Base):
    """Email invitation to a Trade Sharing group. One row per (group, email)."""
    __tablename__ = "chat_room_invites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    room_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("chat_rooms.id", ondelete="CASCADE")
    )
    email: Mapped[str] = mapped_column(String(255), index=True)
    role: Mapped[str] = mapped_column(String(16))
    code_hash: Mapped[str] = mapped_column(String(64), index=True)  # sha256; code never stored
    invited_by: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(16))  # pending | accepted | declined | revoked
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (UniqueConstraint("room_id", "email", name="uq_chat_invite_room_email"),)


class ChatMessage(Base):
    """Persisted chat message (text or structured signal tip)."""
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    room_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    sender_email: Mapped[str] = mapped_column(String(128), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    type: Mapped[str] = mapped_column(String(16), default="text")   # text | signal_tip
    signal_data: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index('ix_chat_room_time', 'room_id', 'sent_at'),)


# --- Sectorial OI Analytics ---------------------------------------------------

class SectorialOISnapshot(Base):
    __tablename__ = "sectorial_oi_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    token: Mapped[str] = mapped_column(String(32), index=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    sector: Mapped[str] = mapped_column(String(32), index=True)
    expiry: Mapped[date] = mapped_column(Date, index=True)
    oi: Mapped[float] = mapped_column(Float, default=0.0)
    lot_size: Mapped[int] = mapped_column(Integer, default=1)
    ltp: Mapped[float] = mapped_column(Float, default=0.0)
    side: Mapped[str] = mapped_column(String(8), default="CE")

    __table_args__ = (
        UniqueConstraint("trade_date", "ts", "token", name="uq_sectorial_oi_snapshot"),
        Index("ix_sectorial_oi_date_sector", "trade_date", "sector"),
    )


class SectorialOIBaseline(Base):
    __tablename__ = "sectorial_oi_baseline"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    token: Mapped[str] = mapped_column(String(32), index=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    expiry: Mapped[date] = mapped_column(Date, index=True)
    side: Mapped[str] = mapped_column(String(8), default="CE")
    oi: Mapped[float] = mapped_column(Float, default=0.0)
    lot_size: Mapped[int] = mapped_column(Integer, default=1)
    ltp: Mapped[float] = mapped_column(Float, default=0.0)

    __table_args__ = (
        UniqueConstraint("trade_date", "token", name="uq_sectorial_baseline"),
        Index("ix_sectorial_baseline_date", "trade_date"),
    )



# --- Angel data-collection operations (router ledger) --------------------------

class AngelRequestLog(Base):
    """Angel REST calls aggregated per minute x account x endpoint x outcome.

    One row per minute bucket, not one per call (~6k rows/day); kept 14 days.
    `account` is the internal name (primary, extra-3 ...), never a credential.
    """
    __tablename__ = "angel_request_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    minute: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    account: Mapped[str] = mapped_column(String(32))
    endpoint: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16))
    count: Mapped[int] = mapped_column(Integer, default=0)
    p95_ms: Mapped[float] = mapped_column(Float, default=0.0)

    __table_args__ = (
        UniqueConstraint("minute", "account", "endpoint", "status", name="uq_angel_request_log"),
    )


class CollectionBucket(Base):
    """Ledger of every time-bucketed collection: complete, partial or missed.

    A missed live-OI bucket cannot be recovered later (Angel's quote API only
    returns the current value), so it is recorded instead of silently skipped.
    """
    __tablename__ = "collection_bucket"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    job: Mapped[str] = mapped_column(String(32))
    key: Mapped[str] = mapped_column(String(48))
    bucket: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16))  # complete | partial | missed
    rows_stored: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[str] = mapped_column(String(200), default="")

    __table_args__ = (
        UniqueConstraint("job", "key", "bucket", name="uq_collection_bucket"),
        Index("ix_collection_bucket_date_status", "trade_date", "status"),
    )


class FailedFetch(Base):
    """Persisted retry queue for recoverable fetches (candle intervals).

    Survives restarts; bounded and pruned daily. Live OI is never queued here
    because a past OI value cannot be fetched again.
    """
    __tablename__ = "failed_fetch"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    kind: Mapped[str] = mapped_column(String(16), default="candle")
    symbol: Mapped[str] = mapped_column(String(32))
    from_dt: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    to_dt: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str] = mapped_column(String(200), default="")
    done: Mapped[bool] = mapped_column(Boolean, default=False, index=True)

    __table_args__ = (
        UniqueConstraint("kind", "symbol", "from_dt", "to_dt", name="uq_failed_fetch"),
    )
