"""Repository layer -- write-behind persistence + retention + rehydration.

The engine stays in-memory and authoritative for live serving. After each
scheduled run, the orchestrator hands its fresh state here to be durably
written. None of these functions are on the hot path of serving an API read.

All writes are idempotent per (trade_date, key) via upserts/merges so a job
that re-runs in the same day overwrites rather than duplicating.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import and_, case, delete, func, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.sector_map import stock_sectors
from app.core.timeframes import (
    IST, OI_BUCKET_MINUTES, OI_BUCKETS_PER_DAY, holidays, last_trading_day, session_day, to_ist,
)
from app.engine import sensex_oi
from app.engine.oi_aggregate import fold_strikes, fold_summary
from app.engine.oi_prev_close import closing_bucket, official_prev_close_usable, rebase_history
from app.db import models
from app.db.session import get_engine, get_sessionmaker
from app.models.domain import Candle

logger = logging.getLogger(__name__)


def _today_ist() -> date:
    return datetime.now(IST).date()


def traded_only(day_column):
    """Only days with trading. On a holiday the collectors used to store the last session's
    standing prices and OI again; such a day must not hide, or replace, the real session."""
    return day_column.notin_(list(holidays()))


def _expiry_sort_key(exp: str):
    """Sort Angel expiry strings ("03SEP2026") chronologically."""
    try:
        return datetime.strptime(exp.upper(), "%d%b%Y")
    except ValueError:
        return datetime.max


def _upsert_stmt(table, index_elements: list[str]):
    """Dialect-aware INSERT .. ON CONFLICT DO UPDATE builder."""
    dialect = get_engine().dialect.name
    if dialect == "postgresql":
        return pg_insert(table), index_elements
    if dialect == "sqlite":
        return sqlite_insert(table), index_elements
    raise RuntimeError(f"Unsupported dialect for upsert: {dialect}")


# --- instruments -------------------------------------------------------------


async def load_instruments() -> list:
    """Read the persisted F&O universe back as domain Instruments.

    Used by replay/local startup to run the engine against the full universe
    (all sectors) instead of the handful in the replay sample file.
    """
    from app.models.domain import Instrument as DomainInstrument

    sm = get_sessionmaker()
    async with sm() as session:  # type: AsyncSession
        rows = (await session.execute(
            select(models.Instrument).where(models.Instrument.is_fo.is_(True)))).scalars().all()
    return [
        DomainInstrument(
            symbol=r.symbol,
            token=r.token,
            name=r.name,
            sector=r.sector,
            is_nifty=r.is_nifty,
            is_liquid=r.is_liquid,
            is_fo=r.is_fo,
        )
        for r in rows
    ]


async def save_instruments(instruments: list) -> None:
    sm = get_sessionmaker()
    now = datetime.now(IST)
    async with sm() as session:  # type: AsyncSession
        for inst in instruments:
            stmt, idx = _upsert_stmt(models.Instrument, ["symbol"])
            values = dict(
                symbol=inst.symbol,
                token=inst.token,
                name=inst.name,
                sector=inst.sector,
                is_nifty=inst.is_nifty,
                is_liquid=inst.is_liquid,
                is_fo=inst.is_fo,
                updated_at=now,
            )
            stmt = stmt.values(**values).on_conflict_do_update(
                index_elements=idx,
                set_={k: values[k] for k in values if k != "symbol"},
            )
            await session.execute(stmt)
        if len(instruments) >= 100:  # the full list, not a replay sample
            # A stock that left F&O keeps its row (its history refers to it).
            await session.execute(
                update(models.Instrument)
                .where(models.Instrument.symbol.not_in([i.symbol for i in instruments]))
                .values(is_fo=False, updated_at=now))
        await session.commit()


# --- candles (TTL table) -----------------------------------------------------


async def save_candle(candle: Candle) -> None:
    if not get_settings().persist_candles:
        return
    sm = get_sessionmaker()
    async with sm() as session:
        stmt, idx = _upsert_stmt(models.Candle1m, ["symbol", "start"])
        values = dict(
            symbol=candle.symbol,
            trade_date=candle.start.astimezone(IST).date(),
            start=candle.start,
            open=candle.open,
            high=candle.high,
            low=candle.low,
            close=candle.close,
            volume=candle.volume,
        )
        stmt = stmt.values(**values).on_conflict_do_nothing(index_elements=idx)
        await session.execute(stmt)
        await session.commit()


# Rows per INSERT in save_candles_bulk. Measured compile cost per statement
# (SQLAlchemy 2.x, this schema): 250 rows 18ms | 500 rows 32ms | 1000 rows
# 68ms | 2000 rows 132ms | 50000 rows 4052ms. 1000 keeps each synchronous
# block imperceptible (68ms) while still only taking ~50 statements for a
# full-day sweep, and 8k bind params is far under Postgres' 65535 limit.
_CANDLE_INSERT_CHUNK = 1000


async def save_candles_bulk(candles: list[Candle], overwrite: bool = False) -> int:
    """Batch-insert candles (used by periodic flush). Returns count attempted.

    Default is ON CONFLICT DO NOTHING -- the live flush must never clobber an
    already-stored candle. Pass overwrite=True for authoritative reconciliation
    from getCandleData, where the REST OHLCV IS the source of truth and should
    replace any drifted live-tick candle for the same (symbol, start).
    """
    if not get_settings().persist_candles or not candles:
        return 0
    # One row per (symbol, start), the LAST one winning: a batch can hold the
    # same minute several times (a live minute completed by more than one late
    # piece within a flush window, or a reconcile overlapping a repair), and
    # Postgres refuses an ON CONFLICT DO UPDATE that touches one row twice
    # ("cannot affect row a second time") -- which failed the WHOLE batch, so
    # the completed minutes never reached the DB and a restart rehydrated the
    # partial ones. Order is kept so a later, more complete piece wins.
    latest: dict = {}
    for c in candles:
        latest[(c.symbol, c.start)] = c
    candles = list(latest.values())
    sm = get_sessionmaker()
    async with sm() as session:
        rows = [
            dict(
                symbol=c.symbol,
                trade_date=c.start.astimezone(IST).date(),
                start=c.start,
                open=c.open,
                high=c.high,
                low=c.low,
                close=c.close,
                volume=c.volume,
            )
            for c in candles
        ]
        # Insert in bounded chunks, NOT one statement for the whole batch.
        #
        # SQLAlchemy compiles a multi-row VALUES into one bind param per value
        # (8 per row), and that compile is synchronous CPU that runs ON the
        # event loop before execute() ever awaits. One statement for a full
        # flush buffer (up to 50k candles) or a reconcile sweep (200 symbols x
        # 360 minutes) is hundreds of thousands of bind params, measured at
        # ~4.0s to compile -- which is exactly the "event loop blocked ~3.0-4.6s"
        # warning in prod on 2026-12-17, sitting right on Render's 5s
        # /api/health timeout. The platform then killed the service every few
        # minutes, and each kill is the ~30s outage that surfaces on the
        # scanner as "Network Error". It is also a prime suspect for the
        # 512Mi OOM kills, since that compile allocates heavily.
        #
        # NB: this does NOT reduce total compile work -- a multi-row VALUES
        # insert is UNCACHEABLE in SQLAlchemy (verified: _generate_cache_key
        # returns None), so every chunk is compiled from scratch and the sum
        # is, if anything, slightly higher. That is fine and is not the point.
        # Render's health check fails on a long UNRESPONSIVE stretch, not on
        # total CPU. Chunking turns one 4s block into ~50 blocks of ~68ms with
        # an await between them, so /api/health is always answered promptly
        # and the work still finishes in about the same wall time.
        for i in range(0, len(rows), _CANDLE_INSERT_CHUNK):
            chunk = rows[i:i + _CANDLE_INSERT_CHUNK]
            stmt, idx = _upsert_stmt(models.Candle1m, ["symbol", "start"])
            stmt = stmt.values(chunk)
            if overwrite:
                stmt = stmt.on_conflict_do_update(
                    index_elements=idx,
                    set_=dict(
                        trade_date=stmt.excluded.trade_date,
                        open=stmt.excluded.open,
                        high=stmt.excluded.high,
                        low=stmt.excluded.low,
                        close=stmt.excluded.close,
                        volume=stmt.excluded.volume,
                    ),
                )
            else:
                stmt = stmt.on_conflict_do_nothing(index_elements=idx)
            await session.execute(stmt)
            # Hand the loop back between chunks so /api/health is served even
            # in the middle of a big sweep. (execute() awaits on I/O too, but
            # the costly compile above happens before that, synchronously.)
            await asyncio.sleep(0)
        # One commit for the whole batch, exactly as before this was chunked:
        # the callers' retry paths assume a batch either lands or does not.
        await session.commit()
    return len(candles)


async def save_oi_5m(bucket: datetime, oi_raw: dict[str, dict]) -> int:
    """Persist a 5-minute OI snapshot for every symbol in `oi_raw`.

    `oi_raw` is the fetch_oi() shape: symbol -> {ltp, price_change_pct, oi, ...}.
    Idempotent on (symbol, bucket): a re-run for the same bucket updates in
    place, so overlapping refreshes never duplicate. Rides the candle TTL.
    """
    if not get_settings().persist_candles or not oi_raw:
        return 0
    trade_date = bucket.astimezone(IST).date()
    rows = [
        dict(
            symbol=sym,
            trade_date=trade_date,
            bucket=bucket,
            oi=float(r.get("oi", 0) or 0),
            ltp=float(r.get("ltp", 0) or 0),
            price_change_pct=float(r.get("price_change_pct", 0) or 0),
        )
        for sym, r in oi_raw.items()
    ]
    if not rows:
        return 0
    sm = get_sessionmaker()
    async with sm() as session:
        stmt, idx = _upsert_stmt(models.OI5m, ["symbol", "bucket"])
        stmt = stmt.values(rows).on_conflict_do_update(
            index_elements=idx,
            set_=dict(
                oi=stmt.excluded.oi,
                ltp=stmt.excluded.ltp,
                price_change_pct=stmt.excluded.price_change_pct,
            ),
        )
        await session.execute(stmt)
        await session.commit()
    return len(rows)


_INDEX_OI_INSERT_CHUNK = 300  # rows bound per call; the loop gets a turn in between
_STRIKE_COLS = ("strike", "call_oi", "put_oi", "call_oi_change", "put_oi_change",
                "call_ltp", "put_ltp", "call_volume", "put_volume")


async def _upsert_strikes_pg(session, rows: list[dict]) -> None:
    """The strike rows, one statement per chain with a column of numbers per array.

    Same rows as the insert below, for half the bytes: that one names the index, day, bucket
    and expiry again for each of ~1,800 strikes, 0.4 MB every 3 minutes to a database outside
    Render, whose free plan has 5 GB a month."""
    from sqlalchemy import text

    stmt = text(
        f"INSERT INTO {models.IndexOIStrike5m.__tablename__} "
        f"(index_name, expiry, trade_date, bucket, {', '.join(_STRIKE_COLS)}) "
        "SELECT CAST(:index_name AS varchar), CAST(:expiry AS varchar), CAST(:trade_date AS date), "
        "CAST(:bucket AS timestamptz), t.* "
        f"FROM unnest({', '.join(f'CAST(:{c} AS float8[])' for c in _STRIKE_COLS)}) AS t "
        "ON CONFLICT (index_name, bucket, expiry, strike) DO UPDATE SET "
        + ", ".join(f"{c} = EXCLUDED.{c}" for c in _STRIKE_COLS[1:])
    )
    chains: dict[tuple, dict[float, dict]] = {}
    for r in rows:  # by strike: one statement cannot write a row twice, the last one counts
        chains.setdefault((r["index_name"], r["expiry"]), {})[r["strike"]] = r
    for (index_name, expiry), by_strike in chains.items():
        some = next(iter(by_strike.values()))
        await session.execute(stmt, {
            "index_name": index_name, "expiry": expiry,
            "trade_date": some["trade_date"], "bucket": some["bucket"],
            **{c: [r[c] for r in by_strike.values()] for c in _STRIKE_COLS},
        })


async def save_index_oi_5m(bucket: datetime, analytics_by_index: dict[str, dict]) -> int:
    """Persist a 3-minute snapshot of every index's FULL option-chain OI.

    `analytics_by_index` is index_name -> OIAnalytics.model_dump() (the shape
    orchestrator.state.oi_analytics holds): {expiry, spot, atm_strike,
    total_call_oi, total_put_oi, pcr_oi, ..., strikes:[{strike, call_oi, ...}]}.

    Writes both tables in one transaction:
      * one IndexOISummary5m row per index
      * one IndexOIStrike5m row per (index, strike)
    Idempotent on (index, bucket[, strike]): a re-run for the same bucket
    updates in place, so overlapping refreshes never duplicate. Returns the
    number of strike rows written.
    """
    if not get_settings().persist_candles or not analytics_by_index:
        return 0
    trade_date = bucket.astimezone(IST).date()

    summary_rows = []
    strike_rows = []
    seen_summaries = set()
    for index, a in analytics_by_index.items():
        if not a:
            continue
        clean_index = index.split(":")[0]
        expiry = str(a.get("expiry", "") or "").strip()
        if not expiry:
            continue
        key = (clean_index, expiry)
        if key in seen_summaries:
            continue
        seen_summaries.add(key)

        summary_rows.append(
            dict(
                index_name=clean_index,
                trade_date=trade_date,
                bucket=bucket,
                expiry=expiry,
                spot=float(a.get("spot", 0) or 0),
                atm_strike=float(a.get("atm_strike", 0) or 0),
                total_call_oi=float(a.get("total_call_oi", 0) or 0),
                total_put_oi=float(a.get("total_put_oi", 0) or 0),
                total_call_oi_change=float(a.get("total_call_oi_change", 0) or 0),
                total_put_oi_change=float(a.get("total_put_oi_change", 0) or 0),
                pcr_oi=float(a.get("pcr_oi", 0) or 0),
                pcr_volume=float(a.get("pcr_volume", 0) or 0),
                max_pain=float(a.get("max_pain", 0) or 0),
            )
        )
        for s in a.get("strikes", []) or []:
            strike_rows.append(
                dict(
                    index_name=clean_index,
                    trade_date=trade_date,
                    bucket=bucket,
                    expiry=expiry,
                    strike=float(s.get("strike", 0) or 0),
                    call_oi=float(s.get("call_oi", 0) or 0),
                    put_oi=float(s.get("put_oi", 0) or 0),
                    call_oi_change=float(s.get("call_oi_change", 0) or 0),
                    put_oi_change=float(s.get("put_oi_change", 0) or 0),
                    call_ltp=float(s.get("call_ltp", 0) or 0),
                    put_ltp=float(s.get("put_ltp", 0) or 0),
                    call_volume=float(s.get("call_volume", 0) or 0),
                    put_volume=float(s.get("put_volume", 0) or 0),
                )
            )
    if not strike_rows and not summary_rows:
        return 0

    # One prepared INSERT run for many rows, NOT one multi-row VALUES statement.
    # SQLAlchemy compiles a multi-row VALUES from scratch every time: ~1,800
    # strikes x 13 columns held the event loop for 3-4.6 s on Render's CPU at the
    # start of every 3-min bucket, right at /api/health's 5 s limit. A missed
    # check restarts the instance, and a restart loses the live chain: gaps and
    # half-filled buckets on the OI pages (23 Dec 2026). The single-row statement
    # is compiled once and cached; same rows, ~1/25 of the CPU.
    writes = (
        (models.IndexOISummary5m.__table__, ["index_name", "bucket", "expiry"], summary_rows),
        (models.IndexOIStrike5m.__table__, ["index_name", "bucket", "expiry", "strike"], strike_rows),
    )
    sm = get_sessionmaker()
    async with sm() as session:
        for table, key, rows in writes:
            if not rows:
                continue
            if rows is strike_rows and get_engine().dialect.name == "postgresql":
                await _upsert_strikes_pg(session, rows)
                continue
            stmt, idx = _upsert_stmt(table, key)
            stmt = stmt.on_conflict_do_update(
                index_elements=idx,
                set_={c: getattr(stmt.excluded, c) for c in rows[0] if c not in key and c != "trade_date"},
            )
            for i in range(0, len(rows), _INDEX_OI_INSERT_CHUNK):
                await session.execute(stmt, rows[i:i + _INDEX_OI_INSERT_CHUNK])
        await session.commit()
    return len(strike_rows)


async def latest_index_oi_date(index_name: str, min_buckets: int = 30) -> date | None:
    """Most recent trade_date that has VALID stored OI data for this index, or None.

    Used to fall back to the last traded day when the market is closed / hasn't
    opened yet and no explicit date was requested. Filters for dates with sufficient
    non-zero OI summary buckets (default >= 30) so off-market server starts (e.g. 17 static
    buckets on a market holiday) are skipped in favor of the latest real trading session.
    """
    sm = get_sessionmaker()
    async with sm() as session:
        # First try dates with >= min_buckets non-zero OI rows
        stmt = (
            select(models.IndexOISummary5m.trade_date)
            .where(
                models.IndexOISummary5m.index_name == index_name,
                models.IndexOISummary5m.total_call_oi > 0,
                traded_only(models.IndexOISummary5m.trade_date),
            )
            .group_by(models.IndexOISummary5m.trade_date)
            .having(func.count(models.IndexOISummary5m.id) >= min_buckets)
            .order_by(models.IndexOISummary5m.trade_date.desc())
            .limit(1)
        )
        res = (await session.execute(stmt)).scalar_one_or_none()
        if res is not None:
            return res

        # Fallback to any date with non-zero OI ordered by count desc, date desc
        fallback_stmt = (
            select(models.IndexOISummary5m.trade_date)
            .where(
                models.IndexOISummary5m.index_name == index_name,
                models.IndexOISummary5m.total_call_oi > 0,
                traded_only(models.IndexOISummary5m.trade_date),
            )
            .group_by(models.IndexOISummary5m.trade_date)
            .order_by(func.count(models.IndexOISummary5m.id).desc(), models.IndexOISummary5m.trade_date.desc())
            .limit(1)
        )
        return (await session.execute(fallback_stmt)).scalar_one_or_none()



async def load_index_oi_sessions(index_name: str) -> list[dict]:
    """What is stored for one index, per day and expiry (retention keeps the last
    few days only): [{trade_date, expiry, buckets, distinct}].

    `distinct` = how many different OI totals the day holds. On a market holiday
    the collector stores the same chain every 3 minutes, so it stays at 1.
    """
    s = models.IndexOISummary5m
    async with get_sessionmaker()() as session:
        rows = (await session.execute(
            select(s.trade_date, s.expiry, func.count().label("buckets"),
                   func.count(func.distinct(s.total_call_oi + s.total_put_oi)).label("distinct"))
            .where(s.index_name == index_name, s.total_call_oi > 0)
            .group_by(s.trade_date, s.expiry)
        )).all()
    return [{"trade_date": r.trade_date, "expiry": (r.expiry or "").upper(),
             "buckets": int(r.buckets), "distinct": int(r.distinct)} for r in rows]


async def count_index_oi_buckets(
    trade_date: date | None = None,
    index_name: str | None = None,
    expiry: str | None = None,
) -> dict:
    """Count stored 3-min buckets per (index, expiry) for a trading day.

    Mirrors load_index_oi_history's today→latest fallback so the endpoint
    works during live market hours even when the market hasn't opened yet.
    """
    sm = get_sessionmaker()
    if trade_date is not None:
        td = trade_date
    else:
        td = _today_ist()
        # Try any index if index_name not given; else try that index.
        check_index = index_name or "NIFTY 50"
        async with sm() as session:
            today_has = (
                await session.execute(
                    select(models.IndexOISummary5m.id)
                    .where(
                        models.IndexOISummary5m.index_name == check_index,
                        models.IndexOISummary5m.trade_date == td,
                    )
                    .limit(1)
                )
            ).scalar_one_or_none() is not None
        if not today_has:
            latest = await latest_index_oi_date(check_index)
            if latest is not None:
                td = latest

    async with sm() as session:
        # Build query with optional filters — one query for all combos.
        # Use SQLAlchemy func.count + func.min/max; to_char via text(
        # works Postgres + SQLite since SQLite ignores to_char gracefully).
        stmt = select(
            models.IndexOISummary5m.index_name,
            models.IndexOISummary5m.expiry,
            func.count().label("bucket_count"),
            func.min(models.IndexOISummary5m.bucket).label("first_bucket"),
            func.max(models.IndexOISummary5m.bucket).label("last_bucket"),
            func.count().filter(models.IndexOISummary5m.bucket.isnot(None)).label("buckets_with_data"),
            func.min(models.IndexOISummary5m.bucket).label("min_bucket_for_ist"),
            func.max(models.IndexOISummary5m.bucket).label("max_bucket_for_ist"),
        ).where(
            models.IndexOISummary5m.trade_date == td,
        ).group_by(
            models.IndexOISummary5m.index_name,
            models.IndexOISummary5m.expiry,
        ).order_by(
            models.IndexOISummary5m.index_name,
            models.IndexOISummary5m.expiry,
        )
        if index_name is not None:
            # DB stores e.g. "NIFTY 50"; user passes "nifty-50" or "NIFTY 50"
            norm = index_name.replace("-", " ")
            stmt = stmt.where(
                func.lower(models.IndexOISummary5m.index_name) == func.lower(norm)
            )
        if expiry is not None:
            stmt = stmt.where(models.IndexOISummary5m.expiry == expiry)
        rows = (await session.execute(stmt)).all()

    # Aggregate into spec §5 shape (per_index grouping).
    per_index: dict[str, dict] = {}
    stored_buckets = 0
    for r in rows:
        idx = (r.index_name or "").strip()
        exp = (r.expiry or "").strip()
        cnt = int(r.bucket_count or 0)
        stored_buckets += cnt
        if idx not in per_index:
            per_index[idx] = {"index_name": idx, "expiries": []}
        first_ist = r.min_bucket_for_ist.astimezone(IST).strftime('%H:%M') if r.min_bucket_for_ist else None
        last_ist = r.max_bucket_for_ist.astimezone(IST).strftime('%H:%M') if r.max_bucket_for_ist else None
        per_index[idx]["expiries"].append({
            "expiry": exp,
            "bucket_count": cnt,
            "first_time_ist": first_ist,
            "last_time_ist": last_ist,
            "first_bucket": r.first_bucket.isoformat() if r.first_bucket else None,
            "last_bucket": r.last_bucket.isoformat() if r.last_bucket else None,
        })

    index_count = len(per_index)
    expiry_count = sum(len(p["expiries"]) for p in per_index.values())
    expected = index_count * 6 * OI_BUCKETS_PER_DAY if index_count else 0  # rough; spec uses totals

    return {
        "trade_date": td.isoformat(),
        "as_of": datetime.now(IST).isoformat(),
        "bucket_step_minutes": OI_BUCKET_MINUTES,
        "expected_buckets_per_day": OI_BUCKETS_PER_DAY,
        "market_open": "09:15",
        "market_close": "15:40",
        "totals": {
            "index_count": index_count,
            "expiry_count": expiry_count,
            "stored_buckets": stored_buckets,
            # Derived, not hardcoded: indices x expiries x buckets/day.
            "expected_buckets": expected,
        },
        "per_index": list(per_index.values()),
    }


async def count_index_oi_buckets_grid(
    trade_date: date | None = None,
    index_name: str | None = None,
    expiry: str | None = None,
) -> list[dict]:
    """Grid response: every 5-min slot 09:15-15:30 per expiry, count=DB or 0."""
    from datetime import datetime as _dt, timedelta
    result = await count_index_oi_buckets(trade_date=trade_date, index_name=index_name, expiry=expiry)
    # Build the full slot grid from market open/close
    base = _dt.strptime("09:15", "%H:%M")
    slots = []
    for i in range(OI_BUCKETS_PER_DAY):
        t = base + timedelta(minutes=OI_BUCKET_MINUTES * i)
        tm = t.strftime("%H:%M")
        if tm == "15:39":
            tm = "15:40"
        slots.append(tm)
    # For each expiry with data, emit grid rows (count from DB; missing = 0)
    # We query DB counts by (expiry, hour:minute) directly for accuracy.
    sm = get_sessionmaker()
    td = result.get("trade_date")
    if td:
        td = _dt.fromisoformat(td).date() if isinstance(td, str) else td
    else:
        td = _today_ist()
    norm_index = (index_name or "NIFTY 50").replace("-", " ")
    async with sm() as session:
        # Get stored bucket times + counts per expiry for this index/date
        # Pull raw bucket + count; format HH:MM in Python (works for SQLite+Postgres)
        q = select(
            models.IndexOISummary5m.expiry,
            models.IndexOISummary5m.bucket,
            func.count().label("c"),
        ).where(
            models.IndexOISummary5m.trade_date == td,
        )
        if index_name is not None:
            q = q.where(func.lower(models.IndexOISummary5m.index_name) == func.lower(norm_index))
        if expiry is not None:
            q = q.where(models.IndexOISummary5m.expiry == expiry)
        q = q.group_by(models.IndexOISummary5m.expiry, models.IndexOISummary5m.bucket)
        rows = (await session.execute(q)).all()
    # Map (expiry, HH:MM) -> count using Python strftime (timezone-safe for IST bucket)
    db_counts: dict[tuple[str, str], int] = {}
    for r in rows:
        bucket_dt = r.bucket
        # Postgres hands back UTC; slots are IST ("09:15", not "03:45").
        hhmm = to_ist(bucket_dt).strftime("%H:%M") if hasattr(bucket_dt, "strftime") else str(bucket_dt)[:5]
        if hhmm == "15:39":
            hhmm = "15:40"
        key = (str(r.expiry or ""), hhmm)
        db_counts[key] = int(r.c or 0)
    # For each expiry that either has DB rows OR is the only one requested, emit full grid
    expiries_to_emit = set()
    for r in rows:
        expiries_to_emit.add(str(r.expiry or ""))
    if not expiries_to_emit and expiry:
        expiries_to_emit.add(expiry)
    # If no DB at all and no expiry specified, still emit blank grids for all?
    # Simpler: emit per expiry found in DB; if none, return [] or one blank for requested expiry.
    # User wants all time frames with counts — emit per expiry found (or requested).
    if expiry:
        expiries_to_emit = {expiry}
    out = []
    for exp in sorted(expiries_to_emit):
        for tm in slots:
            out.append({
                "expiry": exp,
                "bucket_time": tm,
                "bucket_count": db_counts.get((exp, tm), 0),
            })
    return out


async def latest_index_oi_snapshot(index_name: str, expiry: str | None = None) -> dict | None:
    """Reshape the newest stored option-chain snapshot into the live-analytics
    dict shape, so /oi-analytics/{index} can serve the last trading day when the
    in-memory (live) analytics are empty (replay / pre-open / after a restart).

    Returns the same keys build_oi_analytics produces (total_call/put_oi, PCR,
    max_pain, strike rows, ...) plus `stale`/`as_of` so the caller knows it's a
    stored snapshot, not live. None if this index has no stored OI at all.
    """
    td = await latest_index_oi_date(index_name)
    if td is None:
        return None
    sm = get_sessionmaker()
    async with sm() as session:
        q_summ = (
            select(models.IndexOISummary5m)
            .where(
                models.IndexOISummary5m.index_name == index_name,
                models.IndexOISummary5m.trade_date == td,
            )
        )
        if expiry:
            q_summ = q_summ.where(models.IndexOISummary5m.expiry == expiry)
        summ = (await session.execute(q_summ.order_by(models.IndexOISummary5m.bucket.desc()).limit(1))).scalar_one_or_none()
        if summ is None:
            return None
        q_strk = (
            select(models.IndexOIStrike5m)
            .where(
                models.IndexOIStrike5m.index_name == index_name,
                models.IndexOIStrike5m.bucket == summ.bucket,
            )
        )
        # ALWAYS scope to the summary row's expiry. The summary query returns
        # exactly ONE expiry, but the collector stores every tradable expiry at
        # the same bucket -- filtering only when the caller passed one meant the
        # strike chain spanned ~6 expiries while the totals described one, so
        # duplicate strikes were summed and total_call_oi came out ~6x inflated.
        q_strk = q_strk.where(models.IndexOIStrike5m.expiry == summ.expiry)
        strikes = (
            (
                await session.execute(q_strk.order_by(models.IndexOIStrike5m.strike))
            )
            .scalars()
            .all()
        )
    # Aggregates are NOT recomputed here. `derive_chain_totals` in
    # app/engine/oi_analytics.py is the single implementation, applied by
    # app/services/oi_snapshot.py on every read. This function returns the
    # STORED row plus its strikes; three copies of the same maths (live,
    # stored, and this one) was how they drifted apart in the first place.
    return {
        # The bucket this snapshot came from, so callers can report staleness.
        "bucket": summ.bucket,
        "expiry": summ.expiry,
        "spot": summ.spot,
        "atm_strike": summ.atm_strike,
        # The 10 stored aggregates. Everything else (buildup, unwinding, prev
        # totals, the pct family, bulls/bears) is derived from `strikes` by the
        # caller -- see the note above.
        "total_call_oi": summ.total_call_oi,
        "total_put_oi": summ.total_put_oi,
        "total_call_oi_change": summ.total_call_oi_change,
        "total_put_oi_change": summ.total_put_oi_change,
        "pcr_oi": summ.pcr_oi,
        "pcr_volume": summ.pcr_volume,
        "max_pain": summ.max_pain,
        "strikes": [
            {
                "strike": r.strike,
                "call_oi": r.call_oi,
                "put_oi": r.put_oi,
                "call_oi_change": r.call_oi_change,
                "put_oi_change": r.put_oi_change,
                # LTP and volume are stored too; omitting them made the
                # re-derived pcr_volume come out as 0.
                "call_ltp": r.call_ltp,
                "put_ltp": r.put_ltp,
                "call_volume": r.call_volume,
                "put_volume": r.put_volume,
            }
            for r in strikes
        ],
        "stale": True,
        "as_of": summ.bucket.astimezone(IST).isoformat(),
        "trade_date": td.isoformat(),
    }


# --- Previous-close OI baseline for index options --------------------------
# (index, expiry, day) -> (expires_monotonic, result). A found baseline never
# changes during the day; a miss is retried after 5 min (the close may still be
# written by a late job / backfill).
_PREV_CLOSE_CACHE: dict[tuple[str, str, date], tuple[float, dict | None]] = {}
_PREV_CLOSE_MIN_BUCKET = time(15, 24)  # last stored bucket must be at/after this to count as "the close"


# --- Official previous-day OI (exchange daily close via Angel getOIData) -----
# Our own last stored bucket (~15:40) is close to, but not the same as, the
# exchange's official closing OI that Sensibull measures change against (Dec
# 2026: NIFTY 26000 CE base 1.296 Cr ours vs 1.272 Cr official). The official
# close is fetched before the open (when the REST budget is free) and stored
# here, keyed by the trading day it is the baseline FOR.
def _official_key(index_name: str, expiry: str, for_day: date) -> str:
    return f"prevoi:{index_name}:{expiry.upper()}:{for_day.isoformat()}"[:64]


async def save_official_prev_close(
    index_name: str, expiry: str, for_day: date, close_day: date | None, strikes: dict
) -> None:
    """Persist the official previous-day OI for (index, expiry) as `for_day`'s baseline."""
    import json

    payload = json.dumps({
        "day": close_day.isoformat() if close_day else None,
        "strikes": {str(k): {"call_oi": float(v.get("call_oi") or 0), "put_oi": float(v.get("put_oi") or 0)}
                    for k, v in strikes.items()},
    })
    await set_system_setting(_official_key(index_name, expiry, for_day), payload)
    _PREV_CLOSE_CACHE.pop((index_name, expiry, for_day), None)
    # Keep a week of baselines (enough to re-read recent days' history); older
    # rows would only grow the settings table (~10 KB per index+expiry per day).
    try:
        sm = get_sessionmaker()
        async with sm() as session:
            await session.execute(
                delete(models.SystemSetting).where(
                    models.SystemSetting.key.like("prevoi:%"),
                    models.SystemSetting.updated_at < datetime.now(timezone.utc) - timedelta(days=8),
                )
            )
            await session.commit()
    except Exception:
        logger.exception("official prev-close cleanup failed")


async def load_official_prev_close(index_name: str, expiry: str, for_day: date) -> dict | None:
    """{"day": date|None, "strikes": {...}} stored by `save_official_prev_close`, else None."""
    import json

    raw = await get_system_setting(_official_key(index_name, expiry, for_day), "")
    if not raw:
        return None
    try:
        obj = json.loads(raw)
        strikes = {float(k): v for k, v in (obj.get("strikes") or {}).items()}
        day = date.fromisoformat(obj["day"]) if obj.get("day") else None
    except Exception:
        logger.exception("bad official prev-close payload for %s %s", index_name, expiry)
        return None
    return {"day": day, "strikes": strikes} if strikes else None


async def load_index_prev_close_oi(index_name: str, expiry: str, before: date) -> dict | None:
    """Previous session's CLOSING option chain for (index, expiry).

    Prefers the official exchange close stored pre-open for `before`
    (`source` = "official"); falls back to our own last stored bucket
    (`source` = "stored"), described below.

    Reads the last COMPLETE stored 3-min bucket (see `closing_bucket`) of the
    newest trade_date < `before` for this exact expiry. Returns {"day": date, "bucket": datetime,
    "strikes": {strike: {"call_oi", "put_oi"}}} or None when that session was
    not stored up to the close (last bucket earlier than 15:24 IST) -- a
    mid-day chain is not a close and must not be used as one.
    """
    import time as _mono_t

    key = (index_name, expiry, before)
    hit = _PREV_CLOSE_CACHE.get(key)
    if hit and hit[0] > _mono_t.monotonic():
        return hit[1]

    try:
        official = await load_official_prev_close(index_name, expiry, before)
    except Exception:
        logger.exception("official prev-close read failed for %s %s", index_name, expiry)
        official = None

    result = None
    sm = get_sessionmaker()
    async with sm() as session:
        day = (
            await session.execute(
                select(func.max(models.IndexOISummary5m.trade_date)).where(
                    models.IndexOISummary5m.index_name == index_name,
                    models.IndexOISummary5m.expiry == expiry,
                    models.IndexOISummary5m.trade_date < before,
                    traded_only(models.IndexOISummary5m.trade_date),
                )
            )
        ).scalar_one_or_none()
        if day is not None:
            tail = (
                await session.execute(
                    select(models.IndexOIStrike5m.bucket, func.count())
                    .where(
                        models.IndexOIStrike5m.index_name == index_name,
                        models.IndexOIStrike5m.expiry == expiry,
                        models.IndexOIStrike5m.trade_date == day,
                        models.IndexOIStrike5m.bucket >= to_ist(datetime.combine(day, _PREV_CLOSE_MIN_BUCKET)),
                    )
                    .group_by(models.IndexOIStrike5m.bucket)
                    .order_by(models.IndexOIStrike5m.bucket.desc())
                )
            ).all()
            last_bucket = closing_bucket([(b, n) for b, n in tail])
            if last_bucket is not None:
                rows = (
                    await session.execute(
                        select(models.IndexOIStrike5m).where(
                            models.IndexOIStrike5m.index_name == index_name,
                            models.IndexOIStrike5m.expiry == expiry,
                            models.IndexOIStrike5m.bucket == last_bucket,
                        )
                    )
                ).scalars().all()
                strikes = {
                    float(r.strike): {"call_oi": float(r.call_oi or 0), "put_oi": float(r.put_oi or 0)}
                    for r in rows
                }
                traded = {float(r.strike): (float(r.call_volume or 0), float(r.put_volume or 0)) for r in rows}
                if strikes:
                    result = {"day": day, "bucket": to_ist(last_bucket), "strikes": strikes, "source": "stored"}

    if official and official_prev_close_usable(official["strikes"], result["strikes"] if result else None):
        if result and index_name in sensex_oi.INDICES:
            official["strikes"] = sensex_oi.checked_close(official["strikes"], result["strikes"], traded)
        result = {
            "day": official["day"] or (result["day"] if result else None),
            "bucket": None,
            "strikes": official["strikes"],
            "source": "official",
        }
        if result["day"] is None:
            result["day"] = last_trading_day(before - timedelta(days=1))

    ttl = 6 * 3600 if result else 300
    if result and index_name in sensex_oi.INDICES:
        async with sm() as session:
            quiet = await _untraded_oi(session, index_name, expiry, before)
        base = strikes = result["strikes"]
        for side, contracts in quiet.items():
            for strike, (_bucket, oi, _changed) in contracts.items():
                strikes = sensex_oi.set_close(strikes, base, strike, side, oi)
        result = {**result, "strikes": strikes}
        if not quiet:
            ttl = 60  # before the day's first reading
    _PREV_CLOSE_CACHE[key] = (_mono_t.monotonic() + ttl, result)
    if len(_PREV_CLOSE_CACHE) > 256:
        _PREV_CLOSE_CACHE.pop(next(iter(_PREV_CLOSE_CACHE)))
    return result


async def _untraded_oi(
    session: AsyncSession, index_name: str, expiry: str, day: date
) -> dict[str, dict[float, tuple[datetime, float, bool]]]:
    """{"call"/"put": {strike: (bucket, OI, changed)}}: the day's last reading of every contract before
    its first trade of that day. The OI in it is the contract's previous close and holds for every
    earlier reading too; `changed` = one of those says something else (see `sensex_oi`)."""
    K = models.IndexOIStrike5m
    out: dict[str, dict] = {}
    for side in sensex_oi.SIDES:
        oi, ltp, volume = (getattr(K, f"{side}_{name}") for name in ("oi", "ltp", "volume"))
        # One pass with window functions: joining the day's 36,000 rows to themselves took minutes.
        r = select(
            K.strike, K.bucket, oi.label("oi"), ltp.label("ltp"),
            func.sum(volume).over(partition_by=K.strike, order_by=K.bucket).label("traded"),
        ).where(K.index_name == index_name, K.expiry == expiry, K.trade_date == day).subquery().c
        q = select(
            r.strike, r.bucket, r.oi,
            func.min(r.oi).over(partition_by=r.strike).label("lo"),
            func.max(r.oi).over(partition_by=r.strike).label("hi"),
            func.row_number().over(partition_by=r.strike, order_by=r.bucket.desc()).label("back"),
        ).where(r.traded == 0, r.ltp > 0).subquery().c
        rows = (await session.execute(select(q.strike, q.bucket, q.oi, q.lo != q.hi).where(q.back == 1))).all()
        if rows:
            out[side] = {float(k): (b, float(v or 0), bool(changed)) for k, b, v, changed in rows}
    return out


async def _reading_fixes(session: AsyncSession, index_name: str, expiry: str, day: date) -> dict[str, dict]:
    """What to put right in a day's stored readings: {"call"/"put": {strike: (bucket, OI)}}, {} = nothing."""
    if index_name not in sensex_oi.INDICES:
        return {}
    found = await _untraded_oi(session, index_name, expiry, day)
    fixes = {side: {k: v[:2] for k, v in found.get(side, {}).items() if v[2]} for side in sensex_oi.SIDES}
    return fixes if any(fixes.values()) else {}


async def index_prev_close_bases(index_name: str, expiries, day: date) -> dict[str, dict]:
    """expiry -> per-strike previous close, for every expiry that has one stored."""
    out: dict[str, dict] = {}
    for exp in sorted({e for e in expiries if e}):
        try:
            pc = await load_index_prev_close_oi(index_name, exp, day)
        except Exception:
            logger.exception("prev-close OI lookup failed for %s %s", index_name, exp)
            pc = None
        if pc:
            out[exp] = pc["strikes"]
    return out


async def latest_index_oi_session(index_name: str, expiry: str, upto: date, skip=()) -> date | None:
    """Newest trading day <= `upto` with stored OI for this exact chain, leaving out `skip`."""
    S = models.IndexOISummary5m
    sm = get_sessionmaker()
    async with sm() as session:
        return (
            await session.execute(
                select(func.max(S.trade_date)).where(
                    S.index_name == index_name, S.expiry == expiry, S.trade_date <= upto,
                    S.trade_date.notin_(list(skip)), traded_only(S.trade_date),
                )
            )
        ).scalar_one_or_none()


async def stored_index_expiries(index_name: str) -> list[str]:
    """Every expiry of the index with stored readings, e.g. ["29DEC2026", "05JAN2027"], in no order."""
    S = models.IndexOISummary5m
    sm = get_sessionmaker()
    async with sm() as session:
        return list((await session.execute(
            select(S.expiry).where(S.index_name == index_name, S.expiry != "").distinct()
        )).scalars())


async def iter_index_oi_readings(index_name: str, expiry: str, day: date, since: datetime | None = None):
    """One day of one chain, oldest first, as lists of (bucket, spot, [(strike, call OI, put OI)]).

    Plain columns, a dozen buckets per query: a whole day is ~30k rows, and turning them
    into ORM objects in one go held the event loop for seconds on Render's CPU.
    """
    S, K = models.IndexOISummary5m, models.IndexOIStrike5m
    sm = get_sessionmaker()
    async with sm() as session:
        q = select(S.bucket, S.spot).where(S.index_name == index_name, S.expiry == expiry, S.trade_date == day)
        if since is not None:
            q = q.where(S.bucket >= since)
        heads = (await session.execute(q.order_by(S.bucket))).all()
        fixes = await _reading_fixes(session, index_name, expiry, day) if since is None else {}
        for i in range(0, len(heads), 12):
            part = heads[i:i + 12]
            rows = (
                await session.execute(
                    select(K.bucket, K.strike, K.call_oi, K.put_oi).where(
                        K.index_name == index_name, K.expiry == expiry,
                        K.bucket >= part[0][0], K.bucket <= part[-1][0],
                    )
                )
            ).all()
            if fixes:
                rows = [(b, k, sensex_oi.settled(call, k, b, fixes["call"]), sensex_oi.settled(put, k, b, fixes["put"]))
                        for b, k, call, put in rows]
            by_bucket: dict[datetime, list] = {b: [] for b, _ in part}
            for b, strike, call, put in rows:
                by_bucket.setdefault(b, []).append((strike, call, put))
            yield [(to_ist(b), float(spot or 0), by_bucket[b]) for b, spot in part]


async def last_index_spot(index_name: str, before: date, since: date = date.min) -> float:
    """Spot of the index's last stored reading before `before` (its close; 0 = none stored)."""
    S = models.IndexOISummary5m
    sm = get_sessionmaker()
    async with sm() as session:
        spot = (
            await session.execute(
                select(S.spot)
                .where(S.index_name == index_name, S.trade_date >= since, S.trade_date < before, S.spot > 0)
                .order_by(S.trade_date.desc(), S.bucket.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
    return float(spot or 0)


def _is_1539(b: datetime) -> bool:
    return b.hour == 15 and b.minute == 39


# One row per (expiry, bucket) with the strikes packed into arrays: ~130 rows for a
# full day instead of ~25k, so the driver does the work and the event loop stays free.
_OI_READINGS_PG = """
SELECT k.expiry, k.bucket, s.spot, s.atm_strike,
       array_agg(k.strike ORDER BY k.strike),
       array_agg(k.call_oi ORDER BY k.strike),
       array_agg(k.put_oi ORDER BY k.strike){changes}
FROM index_oi_strike_5m k
LEFT JOIN index_oi_summary_5m s
       ON s.index_name = k.index_name AND s.bucket = k.bucket AND s.expiry = k.expiry
WHERE k.index_name = :index_name AND k.trade_date = :trade_date AND k.expiry = :expiry{since}
GROUP BY k.expiry, k.bucket, s.spot, s.atm_strike
ORDER BY k.bucket
"""
_OI_READINGS_PG_CHANGES = """,
       array_agg(k.call_oi_change ORDER BY k.strike),
       array_agg(k.put_oi_change ORDER BY k.strike)"""


async def load_index_oi_readings(
    index_name: str,
    trade_date: date,
    expiry: str,
    *,
    since: datetime | None = None,
    with_changes: bool = False,
) -> list[dict]:
    """One expiry's stored chains for a day (or only buckets >= `since`), oldest first.

    For the OI Analytics page, which keeps the day in memory and only asks for
    what is new. Each item: {bucket (IST datetime), spot, atm_strike, strikes,
    call_oi, put_oi[, call_oi_change, put_oi_change]}, the last five being
    parallel lists ordered by strike. The 15:39 bucket is returned as 15:40, the
    day's closing label, like `load_index_oi_history` does.
    """
    sm = get_sessionmaker()
    params = {"index_name": index_name, "trade_date": trade_date, "expiry": expiry}
    if since is not None:
        params["since"] = since
    out: list[dict] = []
    async with sm() as session:
        if get_engine().dialect.name == "postgresql":
            sql = _OI_READINGS_PG.format(
                changes=_OI_READINGS_PG_CHANGES if with_changes else "",
                since=" AND k.bucket >= :since" if since is not None else "",
            )
            rows = (await session.execute(text(sql), params)).all()
            packed = [(r[1], r[2], r[3], *r[4:]) for r in rows]
        else:
            K, S = models.IndexOIStrike5m, models.IndexOISummary5m
            q = select(K.bucket, K.strike, K.call_oi, K.put_oi, K.call_oi_change, K.put_oi_change).where(
                K.index_name == index_name, K.trade_date == trade_date, K.expiry == expiry)
            sq = select(S.bucket, S.spot, S.atm_strike).where(
                S.index_name == index_name, S.trade_date == trade_date, S.expiry == expiry)
            if since is not None:
                q, sq = q.where(K.bucket >= since), sq.where(S.bucket >= since)
            info = {b: (sp, atm) for b, sp, atm in (await session.execute(sq)).all()}
            by_bucket: dict[datetime, list] = {}
            for b, *vals in (await session.execute(q.order_by(K.bucket, K.strike))).all():
                by_bucket.setdefault(b, []).append(vals)
            packed = [
                (b, *info.get(b, (0.0, 0.0)), *map(list, zip(*(v if with_changes else v[:3] for v in vals))))
                for b, vals in by_bucket.items()
            ]
        fixes = await _reading_fixes(session, index_name, expiry, trade_date) if since is None else {}
    # The day's close may be stored twice: at 15:40 by the live collector and at
    # 15:39 by the final post-close capture (until Dec 2026). Both are "15:40"
    # to the page; the final one is the close, and they must never be added up.
    final = {to_ist(p[0]).date() for p in packed if _is_1539(to_ist(p[0]))}
    for bucket, spot, atm, strikes, call, put, *changes in packed:
        b = to_ist(bucket)
        if _is_1539(b):
            b = b.replace(minute=40)
        elif b.hour == 15 and b.minute == 40 and b.date() in final:
            continue
        if fixes:
            call = [sensex_oi.settled(v, k, bucket, fixes["call"]) for k, v in zip(strikes, call)]
            put = [sensex_oi.settled(v, k, bucket, fixes["put"]) for k, v in zip(strikes, put)]
        item = {"bucket": b, "spot": spot, "atm_strike": atm, "strikes": strikes, "call_oi": call, "put_oi": put}
        if changes:
            item["call_oi_change"], item["put_oi_change"] = changes
        out.append(item)
    return out


async def load_index_oi_history(
    index_name: str,
    trade_date: date | None = None,
    from_time: time | None = None,
    to_time: time | None = None,
    include_strikes: bool = True,
    expiry: str | None = None,
    expiries: list[str] | None = None,
    interval: int = OI_BUCKET_MINUTES,
) -> dict:
    """Load stored intraday option-chain OI for one index, at 5-minute resolution.

    Every row is one 5-minute bucket (summary = per bucket; strikes = per bucket
    & strike), so the frontend can plot PCR / Max Pain / OI over time and replay
    the strike-wise chain, then zoom to any sub-window.

    Params:
      * `trade_date` -- the IST trading day. If omitted, uses today; if today has
        no data yet, auto-falls back to the most recent day that DOES (so a
        closed-market view shows the last traded session).
      * `from_time` / `to_time` -- optional IST wall-clock bounds (e.g. 09:50 ->
        13:30). When given, only buckets whose IST time is within [from, to] are
        returned, so the frontend can request exactly the window the user
        selected. Omit both for the whole day.
      * `expiry` -- optional single expiry to filter by (e.g. "25AUG2026").
      * `expiries` -- optional list of expiries for multi-expiry view.

    Returns {index, trade_date, from, to, expiry (single), expiries (list), summary:[...], strikes:[...]}.
    """
    sm = get_sessionmaker()

    # Resolve the day: requested date wins; otherwise today, falling back to the
    # most recent day that has data when today is empty (weekend/holiday/pre-open).
    if trade_date is not None:
        td = trade_date
    else:
        td = _today_ist()
        async with sm() as session:
            today_has = (
                await session.execute(
                    select(models.IndexOISummary5m.id)
                    .where(
                        models.IndexOISummary5m.index_name == index_name,
                        models.IndexOISummary5m.trade_date == td,
                    )
                    .limit(1)
                )
            ).scalar_one_or_none() is not None
        if not today_has:
            latest = await latest_index_oi_date(index_name)
            if latest is not None:
                td = latest

    # Build IST-bounded datetime range for the bucket filter, if requested.
    def _bounds():
        lo = hi = None
        if from_time is not None:
            dt = datetime.combine(td, from_time)
            lo = to_ist(dt)
        if to_time is not None:
            dt = datetime.combine(td, to_time.replace(second=59, microsecond=999999))
            hi = to_ist(dt)
        return lo, hi

    lo, hi = _bounds()

    # Support both single expiry and list of expiries.
    # The engine persists only the ACTIVE (nearest) expiry's data, while the
    # /expiries endpoint advertises all tradable expiries. When a requested
    # expiry has no stored rows it returns empty (honest) so the route can live-
    # fetch that exact expiry — it is never replaced with another expiry's data.
    expiry_list = expiries if expiries is not None else ([expiry] if expiry else None)

    async with sm() as session:
        stored_expiries = set((await session.execute(
            select(models.IndexOISummary5m.expiry).where(
                models.IndexOISummary5m.index_name == index_name,
                models.IndexOISummary5m.trade_date == td,
            )
        )).scalars().all())

        sq = select(models.IndexOISummary5m).where(
            models.IndexOISummary5m.index_name == index_name,
            models.IndexOISummary5m.trade_date == td,
        )
        # `None` = no expiry filter (return all stored). An empty list is a real
        # filter that must match nothing (requested expiry has no data), so use
        # `is not None` — an empty `.in_([])` yields zero rows, not all rows.
        if expiry_list is not None:
            sq = sq.where(models.IndexOISummary5m.expiry.in_(expiry_list))
        if lo is not None:
            sq = sq.where(models.IndexOISummary5m.bucket >= lo)
        if hi is not None:
            sq = sq.where(models.IndexOISummary5m.bucket <= hi)
        summary = (
            (await session.execute(sq.order_by(models.IndexOISummary5m.bucket))).scalars().all()
        )
        strikes = []
        if include_strikes:
            kq = select(models.IndexOIStrike5m).where(
                models.IndexOIStrike5m.index_name == index_name,
                models.IndexOIStrike5m.trade_date == td,
            )
            if expiry_list is not None:
                kq = kq.where(models.IndexOIStrike5m.expiry.in_(expiry_list))
            if lo is not None:
                kq = kq.where(models.IndexOIStrike5m.bucket >= lo)
            if hi is not None:
                kq = kq.where(models.IndexOIStrike5m.bucket <= hi)
            strikes = (
                (
                    await session.execute(
                        kq.order_by(models.IndexOIStrike5m.bucket, models.IndexOIStrike5m.strike)
                    )
                )
                .scalars()
                .all()
            )

    def _sum(r):
        b_dt = r.bucket.astimezone(IST)
        if b_dt.time().hour == 15 and b_dt.time().minute == 39:
            b_dt = b_dt.replace(minute=40)
        return {
            "bucket": b_dt.isoformat(),
            "expiry": r.expiry,
            "spot": r.spot,
            "atm_strike": r.atm_strike,
            "total_call_oi": r.total_call_oi,
            "total_put_oi": r.total_put_oi,
            "total_call_oi_change": r.total_call_oi_change,
            "total_put_oi_change": r.total_put_oi_change,
            "pcr_oi": r.pcr_oi,
            "pcr_volume": r.pcr_volume,
            "max_pain": r.max_pain,
        }

    def _strk(r):
        b_dt = r.bucket.astimezone(IST)
        if b_dt.time().hour == 15 and b_dt.time().minute == 39:
            b_dt = b_dt.replace(minute=40)
        return {
            "bucket": b_dt.isoformat(),
            "expiry": r.expiry,
            "strike": r.strike,
            "call_oi": r.call_oi,
            "put_oi": r.put_oi,
            "call_oi_change": r.call_oi_change,
            "put_oi_change": r.put_oi_change,
            "call_ltp": r.call_ltp,
            "put_ltp": r.put_ltp,
            "call_volume": r.call_volume,
            "put_volume": r.put_volume,
        }

    # When no expiry filter was requested, report which expiries the returned
    # data actually covers. (An empty `expiry_list` from a no-match stays empty —
    # it means the requested expiry has no data and must not be mislabeled.)
    res_expiries = expiry_list
    if res_expiries is None and stored_expiries:
        res_expiries = sorted(stored_expiries, key=_expiry_sort_key)

    # Stored rows are OI_BUCKET_MINUTES wide; fold them up when a coarser
    # interval was asked for. Each field has one correct rule (levels take the
    # last value, deltas and volumes sum, ratios are recomputed) -- see
    # app/engine/oi_aggregate.py.
    # Changes are re-measured against the previous session's stored CLOSE
    # (yesterday's total, as Sensibull shows) before folding. Rows stored with
    # the old WebSocket-% baseline are corrected on read; expiries with no
    # stored close keep their stored values. See app/engine/oi_prev_close.py.
    # The row loops below are pure CPU over thousands of strike rows; on
    # Render's 0.1 CPU they held the event loop past /api/health's 5s timeout.
    # Same steps, same order, just in a worker thread.
    def _to_raw(summary, strikes):
        # Standardize timezone post-filtering to guarantee wall-clock IST accuracy
        if lo is not None:
            summary = [r for r in summary if r.bucket.astimezone(IST) >= lo]
            strikes = [r for r in strikes if r.bucket.astimezone(IST) >= lo]
        if hi is not None:
            summary = [r for r in summary if r.bucket.astimezone(IST) <= hi]
            strikes = [r for r in strikes if r.bucket.astimezone(IST) <= hi]
        return [_sum(r) for r in summary], [_strk(r) for r in strikes]

    def _rebase_and_fold(raw_summary, raw_strikes, bases):
        rebase_history(raw_summary, raw_strikes, bases)
        return fold_summary(raw_summary, interval), fold_strikes(raw_strikes, interval)

    raw_summary, raw_strikes = await asyncio.to_thread(_to_raw, summary, strikes)
    bases = await index_prev_close_bases(
        index_name, {r["expiry"] for r in raw_summary} | {r["expiry"] for r in raw_strikes}, td
    )
    summary_rows, strike_rows = await asyncio.to_thread(
        _rebase_and_fold, raw_summary, raw_strikes, bases
    )

    return {
        "index": index_name,
        "trade_date": td.isoformat(),
        "from": from_time.strftime("%H:%M") if from_time else None,
        "to": to_time.strftime("%H:%M") if to_time else None,
        # Convenience: the first (nearest) expiry in the result. Part of the
        # current contract, not a compatibility shim.
        "expiry": res_expiries[0] if res_expiries else None,
        "expiries": res_expiries,
        "count": len(summary_rows),
        "interval": interval,
        "summary": summary_rows,
        "strikes": strike_rows,
    }


async def get_cached_logo(symbol: str):
    """Return the cached LogoCache row for a symbol, or None if not fetched yet."""
    sm = get_sessionmaker()
    async with sm() as session:
        return (
            await session.execute(select(models.LogoCache).where(models.LogoCache.symbol == symbol))
        ).scalar_one_or_none()


async def save_cached_logo(symbol: str, ok: bool, content_type: str, data: bytes | None) -> None:
    """Upsert a fetched logo (or a negative result) into the persistent cache."""
    now = datetime.now(IST)
    sm = get_sessionmaker()
    async with sm() as session:
        stmt, idx = _upsert_stmt(models.LogoCache, ["symbol"])
        values = dict(symbol=symbol, ok=ok, content_type=content_type, data=data, fetched_at=now)
        stmt = stmt.values(**values).on_conflict_do_update(
            index_elements=idx,
            set_={k: values[k] for k in ("ok", "content_type", "data", "fetched_at")},
        )
        await session.execute(stmt)
        await session.commit()


def _candle_floor() -> date:
    """Oldest day kept. Never younger than the session before the last one: after a long
    weekend the pages still show the last session, measured from the closes before it."""
    before_last = last_trading_day(session_day() - timedelta(days=1))
    return min(_today_ist() - timedelta(days=get_settings().candle_retention_days), before_last)


async def cleanup_old_candles() -> int:
    """Delete 1-minute candles + 5-min OI older than the retention window.

    Returns candle rows deleted. Both TTL tables (candle_1m, oi_5m) are pruned;
    the signal tables are intentionally NOT touched.
    """
    cutoff = _candle_floor()
    sm = get_sessionmaker()
    async with sm() as session:
        result = await session.execute(
            delete(models.Candle1m).where(models.Candle1m.trade_date < cutoff)
        )
        oi_result = await session.execute(
            delete(models.OI5m).where(models.OI5m.trade_date < cutoff)
        )
        # NOTE: stock_option_oi is pruned separately by cleanup_stock_option_oi
        # (keep only the last trading day), which runs at market open and is
        # strictly tighter than this candle window -- so no stock-OI delete here.
        await session.commit()
    deleted = result.rowcount or 0
    logger.info(
        "Cleanup: deleted %d candle + %d oi_5m rows older than %s",
        deleted,
        oi_result.rowcount or 0,
        cutoff,
    )
    return deleted


# Index option-chain OI is only useful for the current expiry, so it's kept for
# a small window of TRADING days (not calendar days) and then dropped. We keep
# the last 3 traded days: today (live) plus the two prior sessions, so a
# closed-market view can still show recent history and OI-change comparisons.
INDEX_OI_RETENTION_TRADING_DAYS = 3


async def cleanup_old_index_oi(keep_trading_days: int = INDEX_OI_RETENTION_TRADING_DAYS) -> int:
    """Prune index option-chain OI, keeping only the last `keep_trading_days`.

    "Trading day" is derived from the distinct trade_date values actually stored
    (we only ever write during market hours, so each stored date IS a trading
    day). This sidesteps needing a holiday calendar: we keep the newest N
    distinct dates and delete everything strictly older than the oldest kept
    date. With keep_trading_days=2, data captured today lives through the next 2
    trading days and is deleted on the 3rd -- exactly the requested window.
    Returns strike rows deleted.
    """
    sm = get_sessionmaker()
    async with sm() as session:
        dates = (
            (
                await session.execute(
                    select(models.IndexOIStrike5m.trade_date)
                    .where(traded_only(models.IndexOIStrike5m.trade_date))
                    .distinct()
                    .order_by(models.IndexOIStrike5m.trade_date.desc())
                )
            )
            .scalars()
            .all()
        )
        if len(dates) <= keep_trading_days:
            return 0  # nothing old enough to prune yet
        cutoff = dates[keep_trading_days - 1]  # oldest date we still keep
        strike_del = await session.execute(
            delete(models.IndexOIStrike5m).where(models.IndexOIStrike5m.trade_date < cutoff)
        )
        sum_del = await session.execute(
            delete(models.IndexOISummary5m).where(models.IndexOISummary5m.trade_date < cutoff)
        )
        await session.commit()
    deleted = strike_del.rowcount or 0
    logger.info(
        "Cleanup: deleted %d index-OI strike + %d summary rows older "
        "than %s (kept last %d trading days)",
        deleted,
        sum_del.rowcount or 0,
        cutoff,
        keep_trading_days,
    )
    return deleted


async def cleanup_stock_option_oi(keep_trading_days: int = 1) -> int:
    """Prune per-stock 1-min Call/Put OI, keeping only the last trading day(s).

    Same trade_date-driven approach as cleanup_old_index_oi (rows of a holiday do not
    count as a session: they once pushed out the real one). With the default keep=1 we
    keep only the newest stored session, so once a new day starts writing rows
    at market open the prior day is deleted -- the site shows exactly the last
    trading day and nothing is kept long-term. The baseline table is untouched
    (it's the prev-close reference and is saved at EOD, so "Chg" still works).
    Returns rows deleted.
    """
    sm = get_sessionmaker()
    async with sm() as session:
        dates = (
            (
                await session.execute(
                    select(models.StockOptionOI.trade_date)
                    .where(traded_only(models.StockOptionOI.trade_date))
                    .distinct()
                    .order_by(models.StockOptionOI.trade_date.desc())
                )
            )
            .scalars()
            .all()
        )
        if len(dates) <= keep_trading_days:
            return 0  # nothing old enough to prune yet
        cutoff = dates[keep_trading_days - 1]  # oldest date we still keep
        result = await session.execute(
            delete(models.StockOptionOI).where(models.StockOptionOI.trade_date < cutoff)
        )
        await session.commit()
    deleted = result.rowcount or 0
    logger.info(
        "Cleanup: deleted %d stock_option_oi rows older than %s (kept last %d trading day(s))",
        deleted,
        cutoff,
        keep_trading_days,
    )
    return deleted


# --- signal snapshots --------------------------------------------------------


async def save_sector_scope(direction: str, sector_strengths: list) -> None:
    sm = get_sessionmaker()
    today = _today_ist()
    now = datetime.now(IST)
    async with sm() as session:
        # Replace today's snapshot wholesale (latest scope wins).
        await session.execute(
            delete(models.SectorScopeSnapshot).where(models.SectorScopeSnapshot.trade_date == today)
        )
        for s in sector_strengths:
            session.add(
                models.SectorScopeSnapshot(
                    trade_date=today,
                    captured_at=now,
                    market_direction=direction,
                    sector=s.sector,
                    strength=s.strength,
                    rank=s.rank,
                )
            )
        await session.commit()


async def save_sp_ranking(phase: str, scope: str, stocks: list) -> None:
    """Persist a ranked SP list for one scope+phase, replacing any prior one."""
    sm = get_sessionmaker()
    today = _today_ist()
    now = datetime.now(IST)
    async with sm() as session:
        await session.execute(
            delete(models.SPRanking).where(
                models.SPRanking.trade_date == today,
                models.SPRanking.phase == phase,
                models.SPRanking.scope == scope,
            )
        )
        for s in stocks:
            sp = s.sp
            session.add(
                models.SPRanking(
                    trade_date=today,
                    captured_at=now,
                    phase=phase,
                    scope=scope,
                    symbol=s.symbol,
                    category=s.category.value,
                    rank=s.rank or 0,
                    sp_5m=sp.get("5M"),
                    sp_10m=sp.get("10M"),
                    sp_15m=sp.get("15M"),
                    sp_30m=sp.get("30M"),
                    sp_1h=sp.get("1H"),
                )
            )
        await session.commit()


# Last values successfully committed per (trade_date, symbol), so a scan that
# found nothing new costs no DB round trip. The breakout scan runs every 15s;
# re-upserting ~20 unchanged rows four times a minute for five hours is pure
# write amplification against the database. Keyed by trade_date, so a new
# session starts with a clean slate, and only updated AFTER a successful
# commit -- a failed write is retried by the next scan.
_breakout_written: dict[tuple, tuple] = {}


async def save_breakouts(entries: list) -> int:
    """Upsert today's breakout/breakdown events; returns how many rows changed.

    Rows whose values are identical to the last committed ones are skipped.
    """
    today = _today_ist()
    pending: list[tuple[tuple, dict, tuple]] = []
    for e in entries:
        direction = getattr(e, "direction", None) or (
            "BREAKDOWN" if e.one_hour_low and e.breakout_price < e.one_hour_low else "BREAKOUT"
        )
        # Stamp the row with the date of the CANDLE that produced the event,
        # not the wall clock. After a restart a book can still be holding only
        # yesterday's minutes, and a scan over those used to be filed under
        # today -- yesterday's breaks then showed up as today's and, because
        # this writer only upserts, stayed there for the rest of the session.
        # Filing them under their own date makes such a write a harmless
        # rewrite of yesterday's identical row.
        event_date = (
            e.breakout_time.astimezone(IST).date()
            if getattr(e, "breakout_time", None) is not None
            else today
        )
        values = dict(
            trade_date=event_date,
            symbol=e.symbol,
            sector=e.sector,
            direction=direction,
            one_hour_sp=e.one_hour_sp,
            one_hour_high=e.one_hour_high,
            one_hour_low=e.one_hour_low,
            breakout_price=e.breakout_price,
            breakout_time=e.breakout_time,
            rank=e.rank,
        )
        key = (event_date, e.symbol)
        fingerprint = tuple(sorted((k, v) for k, v in values.items()))
        if _breakout_written.get(key) == fingerprint:
            continue
        pending.append((key, values, fingerprint))

    if not pending:
        return 0

    # Drop fingerprints for days we are no longer writing: this process
    # outlives a session, and old keys are dead weight once the date rolls over.
    live_dates = {k for k, _v, _f in pending}
    live_dates = {d for d, _sym in live_dates} | {today}
    for stale in [k for k in _breakout_written if k[0] not in live_dates]:
        del _breakout_written[stale]

    sm = get_sessionmaker()
    async with sm() as session:
        for _key, values, _fp in pending:
            stmt, idx = _upsert_stmt(models.BreakoutEvent, ["trade_date", "symbol"])
            stmt = stmt.values(**values).on_conflict_do_update(
                index_elements=idx,
                set_={k: values[k] for k in values if k not in ("trade_date", "symbol")},
            )
            await session.execute(stmt)
        await session.commit()

    for key, _values, fingerprint in pending:
        _breakout_written[key] = fingerprint
    return len(pending)


async def load_cz_events() -> dict[str, list]:
    """Restore the most recent day's CZ events from DB into memory.

    Returns dict[symbol, list[CZEvent]] — same shape as orch.state.cz_events.
    Called on startup when candle rehydration produces an empty book (candles
    have aged past retention) so the CZ API never returns blank after a restart.
    """
    from sqlalchemy import func
    from app.engine.cz_engine import CZEvent
    from app.models.domain import CZSignal, CZStatus

    sm = get_sessionmaker()
    async with sm() as session:
        latest_date = (
            await session.execute(
                select(func.max(models.CZEventRow.trade_date)).where(traded_only(models.CZEventRow.trade_date)))
        ).scalar_one_or_none()
        if latest_date is None:
            return {}
        rows = (
            (
                await session.execute(
                    select(models.CZEventRow).where(
                        models.CZEventRow.trade_date == latest_date,
                        models.CZEventRow.status != "EXPIRED",
                    )
                )
            )
            .scalars()
            .all()
        )

    # SQLite returns naive datetimes; live/Postgres CZ events are IST-aware.
    # Normalize so comparisons/sorts never mix offset-naive with offset-aware.
    def _aware(dt: datetime | None) -> datetime | None:
        if dt is not None and dt.tzinfo is None:
            return to_ist(dt)
        return dt

    result: dict[str, list] = {}
    for row in rows:
        event = CZEvent(
            symbol=row.symbol,
            sector=stock_sectors().get(row.symbol, row.sector),  # a saved row may carry an old sector name
            cz_number=row.cz_number,
            base_high=row.base_high,
            base_low=row.base_low,
            cz_range=row.cz_range,
            formation_time=_aware(row.formation_time),
            last_seen_time=_aware(row.last_seen_time),
            breakout_time=_aware(row.breakout_time),
            status=CZStatus(row.status),
            signal=CZSignal(row.signal),
        )
        result.setdefault(row.symbol, []).append(event)
        # What we just read is what is stored: the first save after a restart then
        # writes only the zones that moved, not all of them.
        _cz_written[(row.trade_date, row.symbol, row.cz_number)] = tuple(
            _cz_values(row.trade_date, event).values())

    return result


# (trade_date, symbol, cz_number) -> the values last committed, so a scan that moved
# one zone writes one row instead of all ~180 (each is a round trip to Neon).
_cz_written: dict[tuple, tuple] = {}


def _cz_values(day: date, e) -> dict:
    return dict(
        trade_date=day,
        symbol=e.symbol,
        sector=e.sector,
        cz_number=e.cz_number,
        base_high=e.base_high,
        base_low=e.base_low,
        cz_range=e.cz_range,
        formation_time=e.formation_time,
        last_seen_time=e.last_seen_time,
        breakout_time=e.breakout_time,
        status=e.status.value,
        signal=e.signal.value,
    )


async def save_cz_events(cz_by_symbol: dict[str, list], corrections: dict | None = None) -> int:
    """Upsert today's zones; returns how many rows were written.

    ``corrections``: rows that are no longer true, (symbol, cz_number) -> the event
    as it is now (a break that was withdrawn) or None (the zone itself was wrong:
    the row is kept but marked EXPIRED, which ``load_cz_events`` leaves out).
    """
    today = _today_ist()
    corrections = corrections or {}
    _TERMINAL_CZ = frozenset(("BREAKOUT", "BREAKDOWN"))
    pending = []
    # Snapshot first: the startup DB restore can still be adding symbols to
    # this same dict while a scheduled save runs ("dictionary changed size
    # during iteration" failed that save, seen once on a restart).
    for events in list(cz_by_symbol.values()):
        for e in list(events):
            # The date of the candles, not of the clock (as in save_breakouts).
            day = e.formation_time.astimezone(IST).date()
            values = _cz_values(day, e)
            key = (day, e.symbol, e.cz_number)
            forced = key[1:] in corrections
            if forced or _cz_written.get(key) != tuple(values.values()):
                pending.append((key, values, forced))
    expired = [k for k, now_is in corrections.items() if now_is is None]
    if not pending and not expired:
        return 0

    tbl = models.CZEventRow.__table__
    async with get_sessionmaker()() as session:
        for _key, values, forced in pending:
            stmt, idx = _upsert_stmt(models.CZEventRow, ["trade_date", "symbol", "cz_number"])
            # A non-terminal save must not wipe a break already committed for
            # the SAME zone (e.g. a candle repair briefly re-emitting ACTIVE),
            # unless the scan withdrew that break on purpose (``forced``).
            # But when the row's base differs, it is a different zone under
            # the same CZ number: then the new status replaces the old one,
            # otherwise a stale BREAKOUT would be glued onto the new base.
            stmt = stmt.values(**values)
            set_ = {
                k: values[k]
                for k in values
                if k not in ("trade_date", "symbol", "cz_number")
            }
            if values["status"] not in _TERMINAL_CZ and not forced:
                same_base = and_(
                    tbl.c.base_high == stmt.excluded.base_high,
                    tbl.c.base_low == stmt.excluded.base_low,
                )
                for k in ("status", "signal", "breakout_time"):
                    set_[k] = case(
                        (and_(same_base, tbl.c.status.in_(tuple(_TERMINAL_CZ))), tbl.c[k]),
                        else_=stmt.excluded[k],
                    )
            await session.execute(stmt.on_conflict_do_update(index_elements=idx, set_=set_))
        for symbol, number in expired:
            await session.execute(
                tbl.update()
                .where(and_(tbl.c.trade_date == today, tbl.c.symbol == symbol, tbl.c.cz_number == number))
                .values(status="EXPIRED", signal="FORMATION", breakout_time=None)
            )
        await session.commit()

    live_days = {today, *(key[0] for key, _v, _f in pending)}
    for stale in [k for k in _cz_written if k[0] not in live_days]:
        del _cz_written[stale]
    for key, values, _forced in pending:
        _cz_written[key] = tuple(values.values())
    for symbol, number in expired:
        _cz_written.pop((today, symbol, number), None)
    return len(pending) + len(expired)


async def load_breakouts(day: date) -> list:
    """Restore the breakout filter entries of session `day` from DB.

    Used on post-11:00 restarts: the detection window is closed so recomputing
    with a potentially-flipped sector direction is unreliable; the DB rows
    recorded the correct direction at detection time.
    """
    from app.engine.breakout_filter import BreakoutEntry

    sm = get_sessionmaker()
    async with sm() as session:
        rows = (
            (
                await session.execute(
                    select(models.BreakoutEvent)
                    .where(models.BreakoutEvent.trade_date == day)
                    .order_by(models.BreakoutEvent.breakout_time)
                )
            )
            .scalars()
            .all()
        )

    return [
        BreakoutEntry(
            symbol=row.symbol,
            sector=stock_sectors().get(row.symbol, row.sector),  # a saved row may carry an old sector name
            one_hour_sp=row.one_hour_sp or 0.0,
            one_hour_high=row.one_hour_high,
            one_hour_low=row.one_hour_low,
            breakout_price=row.breakout_price,
            breakout_time=row.breakout_time,
            current_price=row.breakout_price,  # caller should update from live prices
            rank=row.rank,
            direction=row.direction or "BREAKOUT",
        )
        for row in rows
    ]


async def log_event(level: str, event: str, detail: str = "") -> None:
    sm = get_sessionmaker()
    async with sm() as session:
        session.add(
            models.AppLog(
                at=datetime.now(IST),
                level=level,
                event=event,
                detail=detail,
            )
        )
        await session.commit()


# --- rehydration -------------------------------------------------------------


async def save_oi_baseline(oi_by_symbol: dict[str, float]) -> int:
    """Persist today's futures OI per symbol as the next day's baseline.

    Upsert per (symbol, trade_date). Called by the daily post-market job.
    """
    if not oi_by_symbol:
        return 0
    sm = get_sessionmaker()
    today = _today_ist()
    now = datetime.now(IST)
    async with sm() as session:
        for symbol, oi in oi_by_symbol.items():
            stmt, idx = _upsert_stmt(models.OIBaseline, ["symbol", "trade_date"])
            values = dict(symbol=symbol, trade_date=today, oi=oi, captured_at=now)
            stmt = stmt.values(**values).on_conflict_do_update(
                index_elements=idx, set_={"oi": oi, "captured_at": now}
            )
            await session.execute(stmt)
        await session.commit()
    return len(oi_by_symbol)


async def load_latest_oi_baseline(before: date | None = None) -> dict[str, float]:
    """Return the most recent OI baseline per symbol (for prev_day_oi seeding).

    Picks each symbol's latest trade_date strictly before `before` (default today), so
    intraday OI change is measured against the previous session's close.
    """
    sm = get_sessionmaker()
    before = before or _today_ist()
    async with sm() as session:
        rows = (
            (
                await session.execute(
                    select(models.OIBaseline)
                    .where(models.OIBaseline.trade_date < before)
                    .order_by(models.OIBaseline.symbol, models.OIBaseline.trade_date.desc())
                )
            )
            .scalars()
            .all()
        )
    out: dict[str, float] = {}
    for r in rows:
        out.setdefault(r.symbol, r.oi)  # first seen = latest (desc order)
    return out


async def load_closing_futures_oi(day: date) -> dict[str, dict]:
    """Every stock's last stored futures reading of `day`, in the shape of fetch_oi()."""
    m = models.OI5m
    async with get_sessionmaker()() as session:
        newest = (select(m.symbol, func.max(m.bucket).label("bucket")).where(m.trade_date == day)
                  .group_by(m.symbol).subquery())
        rows = (await session.execute(
            select(m.symbol, m.oi, m.ltp, m.price_change_pct)
            .join(newest, and_(m.symbol == newest.c.symbol, m.bucket == newest.c.bucket))
        )).all()
    return {
        symbol: {"oi": oi, "ltp": ltp, "price_change_pct": pct, "price_change": round(ltp - ltp / (1 + pct / 100), 2)}
        for symbol, oi, ltp, pct in rows
    }


# --- per-stock option-chain OI (timed snapshot module) -----------------------


_STOCK_OI_COLS = (
    "bucket", "call_oi", "put_oi", "call_val", "put_val", "expiry",
    "strikes", "spot", "spot_prev", "fut", "fut_prev",
)


def _stock_oi_row(r) -> dict:
    return {
        "bucket": to_ist(r.bucket),
        "call_oi": float(r.call_oi or 0),
        "put_oi": float(r.put_oi or 0),
        "call_val": float(r.call_val or 0),
        "put_val": float(r.put_val or 0),
        "expiry": r.expiry,
        "strikes": r.strikes,
        "spot": float(r.spot or 0),
        "spot_prev": float(r.spot_prev or 0),
        "fut": float(r.fut or 0),
        "fut_prev": float(r.fut_prev or 0),
    }


async def save_stock_option_oi(bucket: datetime, data: dict[str, dict]) -> int:
    """Persist one snapshot bucket of per-stock option OI (shares) + per-strike detail.

    `data` is the fetch_stock_option_oi() shape. Idempotent on (symbol, bucket):
    a retry in the same bucket REPLACES the row, it can never add a second one.
    Symbols with no OI at all are skipped (a missing fetch is never stored as 0).
    """
    from app.services.stock_oi_ingest import strikes_json

    if not get_settings().persist_candles or not data:
        return 0
    trade_date = bucket.astimezone(IST).date()
    rows = [
        dict(
            symbol=sym,
            trade_date=trade_date,
            bucket=bucket,
            call_oi=float(r.get("call_oi", 0) or 0),
            put_oi=float(r.get("put_oi", 0) or 0),
            call_val=float(r.get("call_val", 0) or 0),
            put_val=float(r.get("put_val", 0) or 0),
            expiry=r.get("expiry"),
            strikes=strikes_json(r.get("strikes") or {}),
            spot=float(r.get("spot", 0) or 0),
            spot_prev=float(r.get("spot_prev", 0) or 0),
            fut=float(r.get("fut", 0) or 0),
            fut_prev=float(r.get("fut_prev", 0) or 0),
        )
        for sym, r in data.items()
        if (r.get("call_oi") or 0) > 0 or (r.get("put_oi") or 0) > 0
    ]
    if not rows:
        return 0
    sm = get_sessionmaker()
    async with sm() as session:
        for start in range(0, len(rows), 200):  # stay under Postgres' bind-param cap
            stmt, idx = _upsert_stmt(models.StockOptionOI, ["symbol", "bucket"])
            stmt = stmt.values(rows[start:start + 200])
            stmt = stmt.on_conflict_do_update(
                index_elements=idx,
                set_={c: getattr(stmt.excluded, c) for c in _STOCK_OI_COLS if c != "bucket"},
            )
            await session.execute(stmt)
        await session.commit()
    return len(rows)


async def insert_missing_stock_option_oi(symbol: str, rows: dict[datetime, dict]) -> int:
    """Insert rebuilt snapshots of one stock ONLY where no row exists yet.

    `rows` maps bucket -> fetch_stock_option_oi()-shaped record. ON CONFLICT
    DO NOTHING: a live snapshot is never replaced by a rebuilt one.
    """
    from app.services.stock_oi_ingest import strikes_json

    if not get_settings().persist_candles or not rows:
        return 0
    vals = [
        dict(
            symbol=symbol,
            trade_date=bucket.astimezone(IST).date(),
            bucket=bucket,
            call_oi=float(r.get("call_oi", 0) or 0),
            put_oi=float(r.get("put_oi", 0) or 0),
            call_val=0.0,
            put_val=0.0,
            expiry=r.get("expiry"),
            strikes=strikes_json(r.get("strikes") or {}),
            spot=float(r.get("spot", 0) or 0),
            spot_prev=float(r.get("spot_prev", 0) or 0),
            fut=float(r.get("fut", 0) or 0),
            fut_prev=float(r.get("fut_prev", 0) or 0),
        )
        for bucket, r in sorted(rows.items())
        if (r.get("call_oi") or 0) > 0 or (r.get("put_oi") or 0) > 0
    ]
    if not vals:
        return 0
    sm = get_sessionmaker()
    n = 0
    async with sm() as session:
        for start in range(0, len(vals), 200):  # stay under Postgres' bind-param cap
            stmt, idx = _upsert_stmt(models.StockOptionOI, ["symbol", "bucket"])
            stmt = stmt.values(vals[start:start + 200]).on_conflict_do_nothing(index_elements=idx)
            res = await session.execute(stmt)
            n += max(0, res.rowcount or 0)
        await session.commit()
    return n


def _stock_oi_select():
    return select(models.StockOptionOI).where(models.StockOptionOI.strikes.is_not(None))


# The Stock OI page needs every snapshot of the day, but it needs the per-strike
# JSON blob for at most two of them (range start + range end). Selecting the ORM
# entity pulled -- and JSON-decoded -- EVERY row's blob on EVERY one-minute poll,
# which on the free instance's CPU share is what made /api/stock-oi take tens of
# seconds and the page look dead on open. These two helpers split that: scalar
# columns for the whole day, blobs only for the buckets that are actually read.

def _stock_oi_light_select():
    m = models.StockOptionOI
    return select(
        m.bucket, m.call_oi, m.put_oi, m.call_val, m.put_val, m.expiry,
        m.spot, m.spot_prev, m.fut, m.fut_prev,
    ).where(m.strikes.is_not(None))


def _stock_oi_light_row(r) -> dict:
    """Same shape as _stock_oi_row, with `strikes` left unloaded (None).

    Callers that need the blob ask for it by bucket via
    load_stock_option_oi_strikes() and fill it in.
    """
    return {
        "bucket": to_ist(r.bucket),
        "call_oi": float(r.call_oi or 0),
        "put_oi": float(r.put_oi or 0),
        "call_val": float(r.call_val or 0),
        "put_val": float(r.put_val or 0),
        "expiry": r.expiry,
        "strikes": None,
        "spot": float(r.spot or 0),
        "spot_prev": float(r.spot_prev or 0),
        "fut": float(r.fut or 0),
        "fut_prev": float(r.fut_prev or 0),
    }


async def load_stock_option_oi_day_light(
    symbol: str, trade_date: date, expiries: list[date] | None = None
) -> list[dict]:
    """load_stock_option_oi_day() without the per-strike blobs.

    Same row order and same expiry-filter fallback (a stale expiry list must
    never blank the page), so it is a drop-in for callers that either do not
    read `strikes` at all or hydrate the few buckets they need.
    """
    sm = get_sessionmaker()
    async with sm() as session:
        def _q(use_expiry: bool):
            stmt = _stock_oi_light_select().where(
                models.StockOptionOI.symbol == symbol,
                models.StockOptionOI.trade_date == trade_date,
            )
            if use_expiry and expiries:
                stmt = stmt.where(models.StockOptionOI.expiry.in_(expiries))
            return stmt.order_by(models.StockOptionOI.bucket)

        rows = (await session.execute(_q(True))).all()
        if not rows and expiries:
            rows = (await session.execute(_q(False))).all()
    return [_stock_oi_light_row(r) for r in rows]


async def load_stock_option_oi_strikes(
    symbol: str, trade_date: date, buckets: list[datetime]
) -> dict[datetime, object]:
    """Per-strike blobs for specific buckets only -> {IST bucket: raw strikes}."""
    if not buckets:
        return {}
    sm = get_sessionmaker()
    async with sm() as session:
        rows = (await session.execute(
            select(models.StockOptionOI.bucket, models.StockOptionOI.strikes).where(
                models.StockOptionOI.symbol == symbol,
                models.StockOptionOI.trade_date == trade_date,
                models.StockOptionOI.bucket.in_(buckets),
            )
        )).all()
    return {to_ist(r.bucket): r.strikes for r in rows}


async def load_stock_option_oi_day(
    symbol: str, trade_date: date, expiries: list[date] | None = None
) -> list[dict]:
    """Every snapshot row for one stock on one day, time-ordered.

    Only rows written by the per-strike pipeline (strikes NOT NULL) are read:
    legacy ATM+/-5 / INR rows must never be mixed into a series. When
    `expiries` is given only those expiries are kept (all rows if the filter
    matches nothing, so a stale expiry list never blanks the page).
    """
    sm = get_sessionmaker()
    async with sm() as session:
        def _q(use_expiry: bool):
            stmt = _stock_oi_select().where(
                models.StockOptionOI.symbol == symbol,
                models.StockOptionOI.trade_date == trade_date,
            )
            if use_expiry and expiries:
                stmt = stmt.where(models.StockOptionOI.expiry.in_(expiries))
            return stmt.order_by(models.StockOptionOI.bucket)

        rows = (await session.execute(_q(True))).scalars().all()
        if not rows and expiries:
            rows = (await session.execute(_q(False))).scalars().all()
    return [_stock_oi_row(r) for r in rows]


# Exactly the columns the Sectorial OI aggregation reads. This query covers a
# WHOLE trading day for every stock (~200 symbols x a snapshot every few
# minutes), so by the afternoon it is tens of thousands of rows. Selecting the
# ORM entity built that many StockOptionOI instances per request and held them
# in the session's identity map; on the 512 MB instance the request ran the
# process out of memory and died with no response, which the browser reports as
# "Network Error". Plain column rows carry the same data without the instances.
_STOCK_OI_ALL_COLS = (
    models.StockOptionOI.symbol,
    models.StockOptionOI.bucket,
    models.StockOptionOI.expiry,
    models.StockOptionOI.spot,
    models.StockOptionOI.spot_prev,
    models.StockOptionOI.fut,
    models.StockOptionOI.call_oi,
    models.StockOptionOI.put_oi,
)


async def load_stock_option_oi_all(trade_date: date, expiries: list[date] | None = None) -> list[dict]:
    """Every stock's snapshot rows for a day (all symbols), time-ordered.

    Only the columns the sector aggregation needs (see _STOCK_OI_ALL_COLS);
    call_val / put_val / fut_prev are not read by it and are left in the DB.
    `strikes` comes back as None: the build reads it for two or three rows per
    stock only, which load_stock_option_oi_blobs() fetches. Every blob of the day
    (~200 stocks x 60+ sweeps x ~2 KB) was ~30 MB from the DB on each refresh.
    """
    sm = get_sessionmaker()
    async with sm() as session:
        def _q(use_expiry: bool):
            stmt = select(*_STOCK_OI_ALL_COLS).where(
                models.StockOptionOI.strikes.is_not(None),
                models.StockOptionOI.trade_date == trade_date,
            )
            if use_expiry and expiries:
                stmt = stmt.where(models.StockOptionOI.expiry.in_(expiries))
            return stmt.order_by(models.StockOptionOI.bucket)

        rows = (await session.execute(_q(True))).all()
        if not rows and expiries:
            rows = (await session.execute(_q(False))).all()
    return [
        {
            "symbol": r.symbol,
            "bucket": to_ist(r.bucket),
            "expiry": r.expiry,
            "strikes": None,
            "spot": float(r.spot or 0),
            "spot_prev": float(r.spot_prev or 0),
            "fut": float(r.fut or 0),
            "call_oi": float(r.call_oi or 0),
            "put_oi": float(r.put_oi or 0),
        }
        for r in rows
    ]


async def load_stock_option_oi_blobs(rows: list[dict]) -> None:
    """Fill `strikes` of these load_stock_option_oi_all() rows, in place."""
    if not rows:
        return
    m = models.StockOptionOI
    want = {(r["symbol"], r["bucket"]): r for r in rows}
    keys = list(want)
    sm = get_sessionmaker()
    async with sm() as session:
        for i in range(0, len(keys), 300):
            got = (await session.execute(
                select(m.symbol, m.bucket, m.strikes).where(
                    tuple_(m.symbol, m.bucket).in_(keys[i:i + 300])
                )
            )).all()
            for g in got:
                r = want.get((g.symbol, to_ist(g.bucket)))
                if r is not None:
                    r["strikes"] = g.strikes


async def stock_option_oi_last_saved(trade_date: date) -> dict[str, datetime]:
    """symbol -> its newest stored snapshot of the day (the sweep starts with the oldest)."""
    m = models.StockOptionOI
    sm = get_sessionmaker()
    async with sm() as session:
        rows = (await session.execute(
            select(m.symbol, func.max(m.bucket)).where(m.trade_date == trade_date).group_by(m.symbol)
        )).all()
    return {s: to_ist(b) for s, b in rows if b}


async def load_minute_prices(symbol: str, trade_date: date) -> dict[str, dict[int, float]]:
    """{"spot", "fut"}: minute of the day (IST) -> price of one stock. The share from its
    1-minute candles, the future from the 5-minute futures OI snapshots."""
    out: dict[str, dict[int, float]] = {"spot": {}, "fut": {}}
    c, f = models.Candle1m, models.OI5m
    async with get_sessionmaker()() as session:
        for key, m, at, price in (("spot", c, c.start, c.close), ("fut", f, f.bucket, f.ltp)):
            rows = (await session.execute(
                select(at, price).where(m.symbol == symbol, m.trade_date == trade_date, price > 0)
            )).all()
            for t, p in rows:
                t = to_ist(t)
                out[key][t.hour * 60 + t.minute] = float(p)
    return out


async def stock_option_oi_minutes(trade_date: date) -> dict[str, set[int]]:
    """symbol -> the minutes of the day (IST) that have a stored snapshot."""
    m = models.StockOptionOI
    async with get_sessionmaker()() as session:
        rows = (await session.execute(select(m.symbol, m.bucket).where(m.trade_date == trade_date))).all()
    out: dict[str, set[int]] = {}
    for s, b in rows:
        t = to_ist(b)
        out.setdefault(s, set()).add(t.hour * 60 + t.minute)
    return out


def _baseline_dict(r) -> dict:
    return {
        "call_oi": float(r.call_oi or 0),
        "put_oi": float(r.put_oi or 0),
        "call_val": float(r.call_val or 0),
        "put_val": float(r.put_val or 0),
        "expiry": r.expiry,
        "strikes": r.strikes,
        "trade_date": r.trade_date,
        "source_bucket": to_ist(r.source_bucket) if r.source_bucket else None,
        "source": getattr(r, "source", None) or "angel_close",
    }


async def load_stock_option_oi_baselines(
    expiries: list[date] | None = None, before: date | None = None
) -> dict[str, dict]:
    """Latest per-strike baseline per symbol strictly before `before` (default today)."""
    sm = get_sessionmaker()
    cutoff = before or _today_ist()
    m = models.StockOptionOIBaseline
    cond = [m.trade_date < cutoff, m.strikes.is_not(None)]
    if expiries:
        cond.append(m.expiry.in_(expiries))
    async with sm() as session:
        # Only each stock's newest close. Every stored session used to be loaded, with its
        # per-strike blobs, and all but one per stock thrown away -- on each range the page asks for.
        newest = select(m.symbol, func.max(m.trade_date).label("day")).where(*cond).group_by(m.symbol).subquery()
        rows = (await session.execute(
            select(m).join(newest, and_(m.symbol == newest.c.symbol, m.trade_date == newest.c.day))
        )).scalars().all()
    return {r.symbol: _baseline_dict(r) for r in rows}


async def latest_stock_option_oi_date(symbol: str) -> date | None:
    """Most recent trade_date that has stored (per-strike) stock OI for this symbol."""
    sm = get_sessionmaker()
    async with sm() as session:
        return (
            await session.execute(
                select(models.StockOptionOI.trade_date)
                .where(
                    models.StockOptionOI.symbol == symbol,
                    models.StockOptionOI.strikes.is_not(None),
                    traded_only(models.StockOptionOI.trade_date),
                )
                .order_by(models.StockOptionOI.trade_date.desc())
                .limit(1)
            )
        ).scalar_one_or_none()


async def latest_stock_option_oi_bucket(trade_date: date) -> datetime | None:
    """Newest snapshot bucket stored for a day (the page-wide "data as of")."""
    sm = get_sessionmaker()
    async with sm() as session:
        b = (
            await session.execute(
                select(func.max(models.StockOptionOI.bucket)).where(
                    models.StockOptionOI.trade_date == trade_date,
                    models.StockOptionOI.strikes.is_not(None),
                )
            )
        ).scalar_one_or_none()
    return to_ist(b) if b else None


async def load_oi_5m_day(symbol: str, trade_date: date | None = None) -> dict:
    """Intraday FUTURES OI series (5-min) for one stock: bucket, OI, LTP, day %.

    Resolves the day like the option series: requested date, else today, else
    the most recent day that has data (weekend/pre-open). The futures OI + price
    here is what the Stock OI page overlays on the option-OI curve and classifies
    into LONG/SHORT BUILDUP over the session.
    """
    sm = get_sessionmaker()
    if trade_date is not None:
        td = trade_date
    else:
        td = _today_ist()
        async with sm() as session:
            has = (
                await session.execute(
                    select(models.OI5m.id)
                    .where(models.OI5m.symbol == symbol, models.OI5m.trade_date == td)
                    .limit(1)
                )
            ).scalar_one_or_none() is not None
        if not has:
            async with sm() as session:
                latest = (
                    await session.execute(
                        select(models.OI5m.trade_date)
                        .where(models.OI5m.symbol == symbol)
                        .order_by(models.OI5m.trade_date.desc())
                        .limit(1)
                    )
                ).scalar_one_or_none()
            if latest is not None:
                td = latest
    async with sm() as session:
        rows = (
            await session.execute(
                select(
                    models.OI5m.bucket,
                    models.OI5m.oi,
                    models.OI5m.ltp,
                    models.OI5m.price_change_pct,
                )
                .where(models.OI5m.symbol == symbol, models.OI5m.trade_date == td)
                .order_by(models.OI5m.bucket)
            )
        ).all()
    return {
        "trade_date": td.isoformat(),
        "rows": [
            {"bucket": b.astimezone(IST).isoformat(), "oi": oi, "ltp": ltp, "price_change_pct": pct}
            for b, oi, ltp, pct in rows
        ],
    }


async def save_stock_option_oi_baseline(data: dict[str, dict], trade_date: date | None = None) -> int:
    """Persist a day's per-stock closing OI (per strike) as the next day's baseline."""
    from app.services.stock_oi_ingest import strikes_json, parse_strikes

    if not data:
        return 0
    sm = get_sessionmaker()
    day = trade_date or _today_ist()
    now = datetime.now(IST)
    async with sm() as session:
        for symbol, r in data.items():
            strikes = r.get("strikes")
            vals = {
                "call_oi": float(r.get("call_oi", 0) or 0),
                "put_oi": float(r.get("put_oi", 0) or 0),
                "call_val": float(r.get("call_val", 0) or 0),
                "put_val": float(r.get("put_val", 0) or 0),
                "expiry": r.get("expiry"),
                "strikes": strikes_json(parse_strikes(strikes)) if strikes else None,
                "source_bucket": r.get("bucket"),
                "source": r.get("source") or "angel_close",
                "captured_at": now,
            }
            stmt, idx = _upsert_stmt(models.StockOptionOIBaseline, ["symbol", "trade_date"])
            stmt = stmt.values(symbol=symbol, trade_date=day, **vals).on_conflict_do_update(
                index_elements=idx, set_=vals,
            )
            await session.execute(stmt)
        await session.commit()
    return len(data)


async def add_close_strikes(symbol: str, trade_date: date, strikes: dict[str, list[float]]) -> None:
    """Add strikes ({strike_key: [call OI, put OI]}) to a stored close. One it has stays as it is."""
    from app.services.stock_oi_ingest import parse_strikes, strikes_json

    m = models.StockOptionOIBaseline
    async with get_sessionmaker()() as session:
        row = (await session.execute(
            select(m).where(m.symbol == symbol, m.trade_date == trade_date).with_for_update()
        )).scalar_one_or_none()
        if row is None:
            return
        have = parse_strikes(row.strikes)
        new = {k: [v[0], v[1], None, None] for k, v in strikes.items() if k not in have}
        row.strikes = strikes_json({**have, **new})
        row.call_oi = float(row.call_oi or 0) + sum(v[0] for v in new.values())
        row.put_oi = float(row.put_oi or 0) + sum(v[1] for v in new.values())
        await session.commit()


async def stock_oi_baseline_expiries(trade_date: date) -> dict[str, date | None]:
    """{symbol: expiry of the closing OI stored for one session}."""
    m = models.StockOptionOIBaseline
    sm = get_sessionmaker()
    async with sm() as session:
        rows = (await session.execute(
            select(m.symbol, m.expiry).where(m.trade_date == trade_date, m.strikes.is_not(None))
        )).all()
    return {r.symbol: r.expiry for r in rows}


async def stock_oi_baseline_sources(trade_date: date) -> dict[str, tuple[str, float, date | None]]:
    """{symbol: (source, call_oi + put_oi, expiry)} of the baselines stored for one session."""
    sm = get_sessionmaker()
    async with sm() as session:
        rows = (
            await session.execute(
                select(models.StockOptionOIBaseline).where(
                    models.StockOptionOIBaseline.trade_date == trade_date,
                    models.StockOptionOIBaseline.strikes.is_not(None),
                )
            )
        ).scalars().all()
    return {
        r.symbol: (
            getattr(r, "source", None) or "angel_close",
            float(r.call_oi or 0) + float(r.put_oi or 0),
            r.expiry,
        )
        for r in rows
    }


async def load_stock_option_oi_baseline(symbol: str, before: date | None = None) -> dict | None:
    """Latest per-strike baseline for one stock, strictly before `before` (default today)."""
    sm = get_sessionmaker()
    cutoff = before or _today_ist()
    async with sm() as session:
        row = (
            await session.execute(
                select(models.StockOptionOIBaseline)
                .where(
                    models.StockOptionOIBaseline.symbol == symbol,
                    models.StockOptionOIBaseline.trade_date < cutoff,
                    models.StockOptionOIBaseline.strikes.is_not(None),
                )
                .order_by(models.StockOptionOIBaseline.trade_date.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
    return _baseline_dict(row) if row else None


async def load_stock_option_oi_close(trade_date: date | None = None) -> dict[str, dict]:
    """Each stock's LAST snapshot row of `trade_date` (default today): its closing OI."""
    sm = get_sessionmaker()
    day = trade_date or _today_ist()
    m = models.StockOptionOI
    async with sm() as session:
        # Only each stock's newest row, not the whole day: ~200 rows with their
        # per-strike blobs instead of 10,000+, which the 512 MB instance cannot hold.
        newest = (
            select(m.symbol, func.max(m.bucket).label("bucket"))
            .where(m.trade_date == day, m.strikes.is_not(None))
            .group_by(m.symbol)
            .subquery()
        )
        rows = (
            await session.execute(
                _stock_oi_select().join(
                    newest, and_(m.symbol == newest.c.symbol, m.bucket == newest.c.bucket)
                )
            )
        ).scalars().all()
    out: dict[str, dict] = {r.symbol: _stock_oi_row(r) for r in rows}
    # Only a row taken near the close is a "closing OI". When the collector fell
    # behind (Dec 4: the last stored row was ~11:22), saving it as the close
    # would make the next day's "change vs previous close" silently wrong; with
    # no baseline the API falls back to the day's first snapshot and says so.
    cutoff = time(15, 0)
    late = {s: d for s, d in out.items() if d["bucket"].astimezone(IST).time() >= cutoff}
    if len(late) < len(out):
        logger.warning(
            "stock-OI close %s: %d of %d stocks have no snapshot after %s; no baseline saved for them",
            day, len(out) - len(late), len(out), cutoff.strftime("%H:%M"),
        )
    return late


async def load_stock_option_oi_close_today() -> dict[str, dict]:
    """Back-compat alias used by the EOD job."""
    return await load_stock_option_oi_close()


async def ensure_stock_option_oi_baseline() -> int:
    """Make sure the newest stored PAST session has a per-strike baseline.

    The EOD job (16:00) is the normal writer, but a sleeping Render instance
    can miss it. This runs at startup and before the 09:20 prune, so the
    previous day's close is captured from its own last snapshots before those
    rows are deleted. Returns rows written (0 if already present / no data).
    """
    sm = get_sessionmaker()
    today = _today_ist()
    async with sm() as session:
        day = (
            await session.execute(
                select(func.max(models.StockOptionOI.trade_date)).where(
                    models.StockOptionOI.trade_date < today,
                    models.StockOptionOI.strikes.is_not(None),
                    traded_only(models.StockOptionOI.trade_date),
                )
            )
        ).scalar_one_or_none()
        if day is None:
            return 0
        have = (
            await session.execute(
                select(func.count()).select_from(models.StockOptionOIBaseline).where(
                    models.StockOptionOIBaseline.trade_date == day,
                    models.StockOptionOIBaseline.strikes.is_not(None),
                )
            )
        ).scalar_one()
    if have:
        return 0
    close = await load_stock_option_oi_close(day)
    n = await save_stock_option_oi_baseline(close, trade_date=day)
    logger.info("stock-OI: backfilled %d baselines for %s from its last snapshots", n, day)
    return n


async def purge_legacy_stock_option_oi() -> int:
    """Delete rows written before the per-strike fix (strikes IS NULL).

    Those rows hold ATM+/-5 totals and INR notional mislabelled as OI. Keeping
    them would mix wrong and correct values on one chart. Idempotent.
    """
    sm = get_sessionmaker()
    async with sm() as session:
        a = await session.execute(
            delete(models.StockOptionOI).where(models.StockOptionOI.strikes.is_(None))
        )
        b = await session.execute(
            delete(models.StockOptionOIBaseline).where(models.StockOptionOIBaseline.strikes.is_(None))
        )
        await session.commit()
    n = (a.rowcount or 0) + (b.rowcount or 0)
    if n:
        logger.warning("stock-OI: purged %d legacy (pre-fix) rows", n)
    return n


def _candles_from_rows(rows) -> list[Candle]:
    # SQLite has no tz type, so r.start comes back naive; the live feed and
    # Postgres (TIMESTAMPTZ) yield IST-aware datetimes. Normalize naive rows to
    # IST so the aggregator never compares offset-naive vs offset-aware.
    def _start(dt: datetime) -> datetime:
        return to_ist(dt)

    return [
        Candle(
            symbol=r.symbol,
            start=_start(r.start),
            end=_start(r.start) + timedelta(minutes=1),
            open=r.open,
            high=r.high,
            low=r.low,
            close=r.close,
            volume=r.volume,
        )
        for r in rows
    ]


async def load_today_candles() -> list[Candle]:
    """Pull today's 1-minute candles for rebuilding in-memory books on restart."""
    sm = get_sessionmaker()
    today = _today_ist()
    async with sm() as session:
        rows = (
            (
                await session.execute(
                    select(models.Candle1m)
                    .where(models.Candle1m.trade_date == today)
                    .order_by(models.Candle1m.start)
                )
            )
            .scalars()
            .all()
        )
    return _candles_from_rows(rows)


async def load_symbol_day_candles(symbol: str, trade_date: date) -> list[Candle]:
    """All 1-minute candles for one symbol on one trade date, in time order."""
    sm = get_sessionmaker()
    async with sm() as session:
        rows = (
            (
                await session.execute(
                    select(models.Candle1m)
                    .where(
                        models.Candle1m.symbol == symbol,
                        models.Candle1m.trade_date == trade_date,
                    )
                    .order_by(models.Candle1m.start)
                )
            )
            .scalars()
            .all()
        )
    return _candles_from_rows(rows)


async def load_symbol_latest_candles(
    symbol: str, on_or_before: date
) -> tuple[date | None, list[Candle]]:
    """(session_date, 1-min candles) for the symbol's most recent session on or
    before `on_or_before`, or (None, []) if none exist within retention.

    Used by the chart endpoint to show the last trading day until today's feed
    produces its first candle.
    """
    sm = get_sessionmaker()
    async with sm() as session:
        latest = (
            await session.execute(
                select(func.max(models.Candle1m.trade_date)).where(
                    models.Candle1m.symbol == symbol,
                    models.Candle1m.trade_date <= on_or_before,
                    traded_only(models.Candle1m.trade_date),
                )
            )
        ).scalar_one_or_none()
        if latest is None:
            return None, []
        rows = (
            (
                await session.execute(
                    select(models.Candle1m)
                    .where(
                        models.Candle1m.symbol == symbol,
                        models.Candle1m.trade_date == latest,
                    )
                    .order_by(models.Candle1m.start)
                )
            )
            .scalars()
            .all()
        )
    return latest, _candles_from_rows(rows)


async def load_prev_day_high_low(symbol: str, before: date) -> tuple[float, float] | None:
    """(high, low) of the symbol's most recent session strictly before `before`.

    Returns None when no prior session exists (e.g. a brand-new listing or the
    retention window has no older data).
    """
    sm = get_sessionmaker()
    async with sm() as session:
        prev = (
            await session.execute(
                select(func.max(models.Candle1m.trade_date)).where(
                    models.Candle1m.symbol == symbol,
                    models.Candle1m.trade_date < before,
                    traded_only(models.Candle1m.trade_date),
                )
            )
        ).scalar_one_or_none()
        if prev is None:
            return None
        high, low = (
            await session.execute(
                select(func.max(models.Candle1m.high), func.min(models.Candle1m.low)).where(
                    models.Candle1m.symbol == symbol,
                    models.Candle1m.trade_date == prev,
                )
            )
        ).one()
    if high is None or low is None:
        return None
    return float(high), float(low)


async def load_candle_price_range(
    trade_date: date,
    from_dt: datetime,
    to_dt: datetime,
) -> dict[str, tuple[float, float]]:
    """Return {symbol: (first_open, last_close)} for candles in [from_dt, to_dt].

    Used by the weighted sector-strength endpoint to compute % change over an
    arbitrary intraday window from DB candles instead of live orchestrator state.
    """
    sm = get_sessionmaker()
    async with sm() as session:
        rows = (
            await session.execute(
                select(
                    models.Candle1m.symbol,
                    models.Candle1m.start,
                    models.Candle1m.open,
                    models.Candle1m.close,
                )
                .where(
                    models.Candle1m.trade_date == trade_date,
                    models.Candle1m.start >= from_dt,
                    models.Candle1m.start <= to_dt,
                )
                .order_by(models.Candle1m.symbol, models.Candle1m.start)
            )
        ).all()

    out: dict[str, tuple[float, float]] = {}
    for symbol, _start, open_, close in rows:
        if symbol not in out:
            out[symbol] = (open_, close)
        else:
            out[symbol] = (out[symbol][0], close)  # keep first open, update last close
    return out


async def load_prev_session_closes(before: date) -> dict[str, float]:
    """{symbol: closing price} of the last stored session before `before`.

    Reads that session's last half hour only (a few thousand rows, no ORM objects)."""
    from app.engine.sector_flux import closing_prices

    sm = get_sessionmaker()
    async with sm() as session:
        prev = (
            await session.execute(
                select(func.max(models.Candle1m.trade_date)).where(
                    models.Candle1m.trade_date < before, traded_only(models.Candle1m.trade_date))
            )
        ).scalar_one_or_none()
        if prev is None:
            return {}
        rows = (
            await session.execute(
                select(models.Candle1m.symbol, models.Candle1m.start, models.Candle1m.close).where(
                    models.Candle1m.trade_date == prev,
                    models.Candle1m.start >= to_ist(datetime.combine(prev, time(15, 0))),
                )
            )
        ).all()
    return closing_prices(rows)


async def turnover_by_session(after: date, before: date) -> dict[date, dict[str, float]]:
    """{session: {symbol: traded value in crore}} of the stored sessions between two days (both left out)."""
    c = models.Candle1m
    async with get_sessionmaker()() as session:
        rows = (await session.execute(
            select(c.trade_date, c.symbol, func.sum(c.volume * c.close) / 1e7)
            .where(c.trade_date > after, c.trade_date < before, traded_only(c.trade_date))
            .group_by(c.trade_date, c.symbol)
        )).all()
    out: dict[date, dict[str, float]] = {}
    for day, symbol, crore in rows:
        if crore:
            out.setdefault(day, {})[symbol] = float(crore)
    return out


async def load_latest_session_candles() -> tuple[date | None, list[Candle]]:
    """Candles for the most recent trade_date that HAS candles (today if it has
    them, else the last session -- e.g. Friday's on a weekend), bounded to the
    retention window.

    Returns (trade_date, candles). Lets a redeploy when today is empty (weekend /
    before open) still restore the last session's CZ/SP/breakout/prices instead
    of showing blank, since previous-day candles are still in the DB.
    """
    floor = _candle_floor()
    sm = get_sessionmaker()
    async with sm() as session:
        latest = (
            await session.execute(
                select(func.max(models.Candle1m.trade_date)).where(
                    models.Candle1m.trade_date >= floor, traded_only(models.Candle1m.trade_date)
                )
            )
        ).scalar_one_or_none()
        if latest is None:
            return None, []
        rows = (
            (
                await session.execute(
                    select(models.Candle1m)
                    .where(models.Candle1m.trade_date == latest)
                    .order_by(models.Candle1m.start)
                )
            )
            .scalars()
            .all()
        )
    # Up to ~80k candles: off the event loop, or a restart fails its first health checks.
    return latest, await asyncio.to_thread(_candles_from_rows, rows)


# --- system settings persistence ---------------------------------------------

async def get_system_setting(key: str, default: str = "") -> str:
    """Read a system setting string by key from the database."""
    sm = get_sessionmaker()
    async with sm() as session:
        row = (
            await session.execute(
                select(models.SystemSetting).where(models.SystemSetting.key == key)
            )
        ).scalar_one_or_none()
        return row.value if row else default


async def set_system_setting(key: str, value: str) -> None:
    """Upsert a system setting by key in the database."""
    sm = get_sessionmaker()
    now = datetime.now(timezone.utc)
    async with sm() as session:
        stmt, idx = _upsert_stmt(models.SystemSetting, ["key"])
        stmt = stmt.values(key=key, value=value, updated_at=now).on_conflict_do_update(
            index_elements=idx,
            set_={"value": value, "updated_at": now},
        )
        await session.execute(stmt)
        await session.commit()


async def prune_system_settings(prefix: str, days: int) -> None:
    """Delete settings whose key starts with ``prefix`` and are older than ``days``."""
    sm = get_sessionmaker()
    async with sm() as session:
        await session.execute(
            delete(models.SystemSetting).where(
                models.SystemSetting.key.startswith(prefix, autoescape=True),
                models.SystemSetting.updated_at < datetime.now(timezone.utc) - timedelta(days=days),
            )
        )
        await session.commit()

