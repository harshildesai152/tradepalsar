"""FastAPI application entry point.

Wires the chosen data source -> orchestrator -> scheduler, exposes the REST
routes and a WebSocket channel. In REPLAY_MODE it streams a recorded day; else
it connects to the Angel One live feed.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time as _time
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.routes.account import router as account_router
from app.api.routes.auth import get_current_user
from app.api.routes.auth import router as auth_router
from app.api.routes.chat import router as chat_router
from app.api.routes.dashboard import router as dashboard_router
from app.api.routes.oi import router as oi_router
from app.api.routes.dmpe import router as dmpe_router
from app.api.routes.journal import router as journal_router
from app.api.routes.mpi import router as mpi_router
from app.api.routes.news import router as news_router
from app.api.routes.signals import router as signals_router
from app.api.routes.trade_sharing import router as trade_sharing_router
from app.api.routes.watchlist import router as watchlist_router
from app.api.routes.sectorial_oi import router as sectorial_oi_router
from app.api.routes.stock_oi_analytics import router as stock_oi_analytics_router
from app.api.ws import manager
from app.api.chart_ws import chart_manager
from app.core.config import get_settings
from app.core.timeframes import OI_BUCKET_MINUTES, floor_to_bucket, is_market_open, is_trading_day, session_day
from app.data.angel_one import OPT_UNDERLYING
from app.data.angel_pool import is_rate_limited
from app.engine.orchestrator import Orchestrator
from app.scheduler.schedule import build_scheduler
from app.services.oi_expiries import resolve_target_expiries

logging.basicConfig(level=get_settings().log_level)
logger = logging.getLogger(__name__)

# In-memory cache for market status endpoint
_market_status_cache = {
    "data": None,
    "expires_at": 0.0,
}


def _make_data_source(settings):
    if settings.replay_mode:
        from app.data.replay import ReplayDataSource

        logger.info("REPLAY_MODE: streaming %s", settings.replay_file)
        return ReplayDataSource(settings.replay_file)
    from app.data.angel_one import AngelOneDataSource

    logger.info("LIVE: connecting to Angel One SmartAPI")
    return AngelOneDataSource()


async def _warm_oi_bucket_cache(bucket, analytics_by_key: dict, source=None) -> None:
    """Hand a just-persisted bucket to its readers: the build-up page's day in memory
    and the Redis bucket cache.

    Best-effort: a problem here must never break persistence, which is the
    thing that actually matters. Errors are logged and swallowed.
    """
    if not analytics_by_key:
        return
    try:
        from app.services import oi_buildup

        oi_buildup.feed(bucket, analytics_by_key)
        await oi_buildup.record_prev_closes(source, {k.split(":", 1)[0] for k in analytics_by_key})
    except Exception:
        logger.exception("OI build-up feed failed (persistence unaffected)")
    try:
        from app.core.timeframes import OI_BUCKET_MINUTES
        from app.services.oi_bucket_cache import warm_from_analytics

        indices = {k.split(":", 1)[0] for k in analytics_by_key}
        for index in indices:
            await warm_from_analytics(
                index, bucket, analytics_by_key, interval=OI_BUCKET_MINUTES
            )
    except Exception:
        logger.exception("OI bucket cache warm failed (persistence unaffected)")


async def _closing_index_board(orch: Orchestrator, source, day, persistence: bool) -> tuple[dict, bool]:
    """(the index board as session `day` ended, is its day change certain?)

    Ours when we saw the close, after a restart the one saved then, else the broker's last
    quotes. Once a session is over a quote's own "close" is already that session's, and the
    change it gives is close to nothing: every change is measured from the close before
    `day`, which was kept while the market was open."""
    import json

    from app.db.repository import get_system_setting, set_system_setting
    from app.services.oi_buildup import saved_closes

    ours = bool(orch.indices)
    if not ours and persistence:
        saved = json.loads(await get_system_setting("index_board", "") or "{}")
        if saved.get("day") == day.isoformat():
            return saved["board"], True
    board = orch.indices or (await source.fetch_indices() if hasattr(source, "fetch_indices") else {})
    board = {name: dict(quote) for name, quote in board.items()}
    closes = await saved_closes(day) if board and persistence else {}
    for name, quote in board.items():
        prev, ltp = (closes.get(name) or {}).get("spot"), quote.get("ltp")
        if prev and ltp:
            quote.update(change=round(ltp - prev, 2), pct_change=round((ltp / prev - 1) * 100, 2))
    certain = bool((closes.get("NIFTY 50") or {}).get("spot"))
    if ours and certain:
        await set_system_setting("index_board", json.dumps({"day": day.isoformat(), "board": board}))
    return board, certain


async def _stock_list(source, settings) -> list:
    """The F&O stocks to track.

    Angel refused its contract file on 25 Dec 2026 (403) just as a deploy restarted the
    server, and every page stayed empty. Then the list kept in the database is used.
    """
    while True:
        try:
            return await source.load_instruments()
        except Exception:
            logger.exception("Angel's contract file is not available")
        if settings.persistence_enabled and hasattr(source, "use_saved_instruments"):
            from app.db import repository

            try:
                saved = await repository.load_instruments()
            except Exception:
                logger.exception("saved stock list not readable")
                saved = []
            if saved:
                return source.use_saved_instruments(saved)
        await asyncio.sleep(60)


async def _consume_feed(app: FastAPI) -> None:
    """Background task: pull candles + market data into the orchestrator."""
    orch: Orchestrator = app.state.orchestrator
    source = app.state.data_source
    settings = get_settings()

    instruments = await _stock_list(source, settings)
    orch.set_instruments(instruments)
    logger.info("Engine tracking %d instruments", len(instruments))

    # Replay/local runs off a small sample file (a couple of sectors), which
    # makes the sector board show only those sectors. When the DB already holds
    # the full persisted universe, prefer it so local mirrors production's full
    # sector set. Live mode already loads the full universe from Angel.
    if settings.replay_mode and settings.persistence_enabled:
        try:
            from app.db import repository as _repo

            db_instruments = await _repo.load_instruments()
            if len(db_instruments) > len(instruments):
                instruments = db_instruments
                orch.set_instruments(instruments)
                logger.info("Replay: using full %d-instrument universe from DB", len(instruments))
        except Exception:
            logger.exception("replay full-universe load failed (keeping sample)")

    # Sector Scope board: previous closes, and its prices every few seconds.
    # Started before the recompute below, which takes 1-2 min on the small instance.
    from app.services.breakout_board import BoardFeed

    app.state.tasks.append(asyncio.create_task(
        BoardFeed(orch, source, manager, settings.persistence_enabled).run()))

    oi_measured_on = None       # the session whose previous close the futures OI is measured from

    if settings.persistence_enabled:
        from app.db import persistence, repository
        from app.services import scz_groups

        await persistence.persist_instruments(orch)
        await scz_groups.refresh(orch)
        # Rehydrate the most recent session's candles so a restart rebuilds
        # state. Falls back to the last trading day (within retention) when
        # today has none -- a weekend / pre-open redeploy then still shows the
        # previous session's CZ/SP/breakout/prices instead of blank.
        try:
            session_date, recovered = await repository.load_latest_session_candles()
            # CPU-bound on a full session (~63k candles): off the event loop, or
            # /api/health times out and Render restarts the instance in a loop
            # (2026-12-04 15:35 deploy: restart every ~90s).
            def _ingest_all() -> None:
                for c in recovered:
                    orch.ingest_minute(c)

            await asyncio.to_thread(_ingest_all)
            if recovered:
                logger.info(
                    "Rehydrated %d candles from DB (session %s)", len(recovered), session_date
                )
                # Seed the day-open and last price from those candles. Both live
                # paths that fill them (a Quote tick's open_price_of_the_day, or
                # the intraday backfill) need market data, so a restart after
                # close left the day-open unknown -- snapshot_pct_changes() then
                # reported 0.00% for all 210 stocks, every sector averaged 0, and
                # CZ BREAKDOWN became unreachable because a sector is only
                # bearish when strength < 0.
                if hasattr(source, "seed_day_baseline"):
                    opens: dict[str, float] = {}
                    lasts: dict[str, float] = {}
                    for c in recovered:
                        # Candles arrive ordered by time, so first write wins for
                        # the open and last write wins for the close.
                        opens.setdefault(c.symbol, c.open)
                        lasts[c.symbol] = c.close
                    try:
                        n_seeded = source.seed_day_baseline(opens, lasts)
                        idx = await source.index_pct_changes()
                        orch.update_market_data(idx, await source.snapshot_pct_changes())
                        logger.info(
                            "Seeded day-open for %d symbols from rehydrated candles", n_seeded
                        )
                    except Exception:
                        logger.exception("day-open seeding failed")
                else:
                    # Replay has no live day-baseline; derive each symbol's day %
                    # straight from its rehydrated candles so sector strength and
                    # ranking populate for the FULL universe (otherwise the board
                    # lists sectors with no strengths / empty performance tiles).
                    r_opens: dict[str, float] = {}
                    r_lasts: dict[str, float] = {}
                    for c in recovered:
                        r_opens.setdefault(c.symbol, c.open)
                        r_lasts[c.symbol] = c.close
                    r_pct = {
                        sym: round((r_lasts[sym] - r_opens[sym]) / r_opens[sym] * 100.0, 2)
                        for sym in r_opens
                        if r_opens[sym]
                    }
                    try:
                        r_idx = await source.index_pct_changes()
                    except Exception:
                        r_idx = {}
                    orch.update_market_data(r_idx, r_pct)
                    logger.info(
                        "Replay: seeded day %% for %d symbols from rehydrated candles",
                        len(r_pct),
                    )
                # Recompute the pipeline off the rehydrated candles so SP/CZ/
                # breakout/sectors are populated IMMEDIATELY on any restart --
                # including AFTER market close, where auto_backfill deliberately
                # skips. Without this, a restart (deploy/crash) leaves /api/cz
                # and /api/sp empty until the next scheduled run (Monday), even
                # though the candles and saved CZ rows are right here. run_cz/
                # run_sp are deterministic from the candle books, so this
                # reproduces the same zones that were persisted intraday.
                from datetime import datetime as _dt0
                from app.core.timeframes import IST as _IST0
                from app.core.timeframes import SP_SNAPSHOTS, Timeframe

                try:
                    from app.db.persistence import repersist_sp

                    def _recompute() -> None:
                        orch.run_sector_scope()
                        _now0 = _dt0.now(_IST0)
                        orch.run_sp(finalized=session_day(_now0) != _now0.date()
                                    or _now0.time() >= SP_SNAPSHOTS[Timeframe.H1])
                        orch.run_breakout_filter()
                        orch.run_cz(force=True)
                        orch.run_mpi()
                        orch.run_dmpe()

                    # Same reason as the ingest above: a late-day restart spent
                    # >30s here with the event loop blocked (no health checks).
                    await asyncio.to_thread(_recompute)
                    await repersist_sp(orch)
                    logger.info(
                        "Pipeline recomputed from rehydrated candles "
                        "(SP/CZ/breakout/sectors/MPI/DMPE restored)"
                    )
                except Exception:
                    logger.exception("post-rehydration pipeline recompute failed")
        except Exception:
            logger.exception("rehydration failed (continuing fresh)")
        # Seed the prev-day OI baseline so today's OI change is day-over-day.
        try:
            day = session_day()
            baseline = await repository.load_latest_oi_baseline(day)
            oi_measured_on = day
            if baseline:
                orch.set_prev_day_oi(baseline)
                logger.info("Seeded prev-day OI baseline for %d symbols", len(baseline))
            # Market closed: no OI comes in until the next open, so the session's last reading.
            closing_oi = {} if is_market_open() else await repository.load_closing_futures_oi(day)
            if closing_oi:
                orch.update_oi(closing_oi)
                logger.info("Futures OI of the last session restored for %d symbols", len(closing_oi))
        except Exception:
            logger.exception("OI baseline seed failed (will self-seed intraday)")
        # CZ DB restore: today's rows the recompute could not judge yet, or the last
        # session's before today's zones start, so the API is never empty after a restart.
        try:
            await persistence.restore_cz(orch)
        except Exception:
            logger.exception("CZ DB restore failed (continuing with the recomputed zones)")
        orch.restoring = False
        # Breakout filter DB restore, only for stocks the recompute above could not
        # judge (no exact 09:15-10:15 zone yet). For the others its answer stands:
        # the table is never cleaned, so it also holds breaks that were withdrawn
        # when a candle or zone was corrected, and they used to come back here.
        try:
            from datetime import datetime as _dt4
            from app.core.timeframes import IST as _IST4, BREAKOUT_WINDOW_END as _BWE4
            from app.engine.breakout_filter import rank_breakouts as _rank4

            _now4, _day4 = _dt4.now(_IST4), session_day()
            if _day4 != _now4.date() or _now4.time() >= _BWE4:
                db_bf = await repository.load_breakouts(_day4)
                _found = {e.symbol for e in orch.state.breakout_filter}
                _kept = [e for e in db_bf if e.symbol not in _found
                         and not orch.breakout_judged(e.symbol, _day4)]
                _gone = [e.symbol for e in db_bf if e.symbol not in _found
                         and orch.breakout_judged(e.symbol, _day4)]
                for _bfe in _kept:
                    _bfe.current_price = orch.last_prices.get(_bfe.symbol) or _bfe.current_price
                if _kept:
                    orch.state.breakout_filter = _rank4([*orch.state.breakout_filter, *_kept])
                logger.info(
                    "Breakout filter after restart: %d from the stored candles, %d kept from the "
                    "DB (not judged yet), %d withdrawn rows left out: %s",
                    len(_found), len(_kept), len(_gone), ", ".join(_gone[:15]) or "-",
                )
        except Exception:
            logger.exception("breakout filter DB restore failed (continuing with recomputed)")

    # Auto-backfill: on a mid-session restart, pull today's candles from 09:15 so
    # SP/CZ/breakout have the full session immediately (no manual trigger needed).
    # Runs in the background, paced + memory-safe, so it never blocks startup or
    # OOMs. Skipped before 09:20 (nothing to recover) and after close.
    if hasattr(source, "fetch_historical_candles"):
        from datetime import datetime as _dt2

        from app.core.timeframes import IST as _IST2
        from app.core.timeframes import MARKET_CLOSE as _MC2

        async def auto_backfill():
            await asyncio.sleep(20)  # let the WS feed + instruments settle first
            from datetime import time
            from app.core.timeframes import SP_SNAPSHOTS, Timeframe

            now = _dt2.now(_IST2)
            if not is_trading_day(now.date()) or not time(9, 20) <= now.time() <= _MC2:
                return

            def _ingest(candles):
                for c in candles:
                    orch.ingest_minute(c, source="backfill")

            def _missing_first_hour() -> list[str]:
                # A symbol needs its 09:15-10:15 zone (hour_candle(0)) for the
                # breakout filter + 1H SP. After 10:15 any symbol lacking it was
                # dropped by a rate-limited backfill and must be re-pulled.
                #
                # The date guard is load-bearing: startup rehydration can fill a
                # book with the PREVIOUS session, and hour_candle(0) then returns
                # yesterday's 09:15-10:15 candle. Without the check every symbol
                # looked complete, the retry rounds below broke out immediately,
                # and the SP Structure board stayed blank for the whole day.
                _now_fh = _dt2.now(_IST2)
                if _now_fh.time() < time(10, 15):
                    return []
                out = []
                for inst in orch.instruments:
                    book = orch.books.get(inst.symbol)
                    if (
                        book is None
                        or book.trading_date != _now_fh.date()
                        or book.hour_candle(0) is None
                    ):
                        out.append(inst.symbol)
                return out

            try:
                # Round 1: full universe from 09:15. Then up to 3 targeted retry
                # rounds for whatever the rate limiter skipped, so a mid-session
                # restart reliably rebuilds the first-hour zone (else the
                # breakout filter + 1H SP come back EMPTY).
                for round_no in range(4):
                    _now = _dt2.now(_IST2)
                    frm = _now.replace(hour=9, minute=15, second=0, microsecond=0)
                    if round_no == 0:
                        # Only the gap: candles already rehydrated from Postgres
                        # are not fetched again. Symbols with nothing stored for
                        # TODAY get the whole session; the rest resume from the
                        # earliest last-stored minute among them.
                        #
                        # Only a book that actually holds TODAY has a usable
                        # "resume from" minute. A book left on the previous
                        # session reports its 15:30 end, which pinned onto today
                        # became a gap_from in the FUTURE -- the comparison below
                        # then skipped the fetch entirely and the whole universe
                        # was never recovered ("ingested 0 candles (gap from
                        # 15:31)"). Such a book needs the full session instead.
                        ends = {}
                        for inst in orch.instruments:
                            book = orch.books.get(inst.symbol)
                            stale = book is None or book.trading_date != _now.date()
                            ends[inst.symbol] = None if stale else book.latest_minute_end()
                        empty = [sym for sym, e in ends.items() if e is None]
                        have = [e for e in ends.values() if e is not None]
                        total = 0
                        if empty:
                            total += await source.fetch_historical_candles(
                                frm, _now, symbols=empty, on_candles=_ingest
                            )
                        if have:
                            gap_from = _now.replace(hour=min(have).hour, minute=min(have).minute,
                                                    second=0, microsecond=0)
                            # Clamp into [09:15, now]: a stored minute can never
                            # justify fetching before the open or into the future.
                            gap_from = min(max(gap_from, frm), _now)
                            if (_now - gap_from).total_seconds() > 120:
                                total += await source.fetch_historical_candles(
                                    gap_from, _now,
                                    symbols=[sym for sym, e in ends.items() if e is not None],
                                    on_candles=_ingest,
                                )
                            syms = f"gap from {gap_from.strftime('%H:%M')} + {len(empty)} empty"
                        else:
                            syms = f"full session for all {len(empty)}"
                        logger.info("Auto-backfill round 0: ingested %d candles (%s)", total, syms)
                        await asyncio.sleep(5)
                        continue
                    syms = _missing_first_hour()
                    if not syms:
                        break  # first-hour zone fully rebuilt
                    total = await source.fetch_historical_candles(
                        frm, _now, symbols=syms, on_candles=_ingest
                    )
                    logger.info(
                        "Auto-backfill round %d: ingested %d candles (%s symbols)",
                        round_no,
                        total,
                        "all" if syms is None else len(syms),
                    )
                    if round_no < 3:
                        await asyncio.sleep(5)  # let the rate limit cool between rounds

                missing = _missing_first_hour()
                if missing:
                    logger.warning(
                        "Auto-backfill: %d symbols still missing 09:15-10:15 zone: %s",
                        len(missing),
                        missing[:10],
                    )
                def _recompute() -> None:
                    orch.run_sector_scope()
                    orch.run_sp(finalized=_dt2.now(_IST2).time() >= SP_SNAPSHOTS[Timeframe.H1])
                    orch.run_breakout_filter()
                    orch.run_cz()
                    orch.run_mpi()
                    orch.run_dmpe()

                # Off the event loop, like the rehydration recompute: on Render's
                # 0.1 CPU this blocked /api/health past its 5s timeout -> restarts.
                await asyncio.to_thread(_recompute)
                from app.db.persistence import repersist_sp

                await repersist_sp(orch)
                logger.info("Auto-backfill complete; pipeline recomputed")
            except Exception:
                logger.exception("auto-backfill failed")

        app.state.tasks.append(asyncio.create_task(auto_backfill()))

        async def angel_ops_worker():
            """Router ledger + recovery, once a minute:

            * drain per-minute Angel call aggregates into `angel_request_log`;
            * queue failed candle fetches and WS feed gaps into `failed_fetch`
              (persisted, so a restart loses nothing);
            * re-fetch queued candle intervals at the lowest priority, with
              2 s / 4 s / 8 s backoff, max 3 attempts;
            * prune the ledger after the close, once a day.
            """
            from datetime import timedelta as _tdo

            from app.data.angel_pool import angel_priority
            from app.db import ops_repo

            await asyncio.sleep(45)
            pruned_day = None
            backoff = {0: 0, 1: 2, 2: 4, 3: 8}

            def _ingest(candles):
                for c in candles:
                    orch.ingest_minute(c, source="backfill")

            while True:
                try:
                    if settings.persistence_enabled:
                        rows = source.drain_request_log()
                        if rows:
                            await ops_repo.save_request_log(rows)
                        while source.failed_candle_fetches:
                            sym, frm, to, err = source.failed_candle_fetches.pop(0)
                            await ops_repo.add_failed_fetch("candle", sym, frm, to, err)
                        while source.ws_gaps:
                            g0, g1 = source.ws_gaps.pop(0)
                            await ops_repo.add_failed_fetch(
                                "candle", "*", g0 - _tdo(minutes=1), g1, "WS price feed gap")
                        now = _dt2.now(_IST2)
                        if now.weekday() < 5 and now.time() <= _MC2:
                            for row in await ops_repo.pending_failed_fetches("candle", max_attempts=3, limit=10):
                                await asyncio.sleep(backoff.get(row.attempts, 8))
                                try:
                                    with angel_priority(4):
                                        n = await source.fetch_historical_candles(
                                            row.from_dt.astimezone(_IST2), row.to_dt.astimezone(_IST2),
                                            symbols=None if row.symbol == "*" else [row.symbol],
                                            on_candles=_ingest,
                                        )
                                    # A symbol that failed again was re-queued by
                                    # the fetch itself; this row is done.
                                    await ops_repo.update_failed_fetch(row.id, done=True)
                                    logger.info("candle recovery %s %s-%s: %d candles", row.symbol,
                                                row.from_dt.astimezone(_IST2).strftime("%H:%M"),
                                                row.to_dt.astimezone(_IST2).strftime("%H:%M"), n)
                                except Exception as e:  # noqa: BLE001
                                    await ops_repo.update_failed_fetch(row.id, done=False, error=repr(e))
                        if now.time().hour >= 16 and pruned_day != now.date():
                            await ops_repo.prune(now)
                            pruned_day = now.date()
                except Exception:
                    logger.exception("angel ops worker cycle failed")
                await asyncio.sleep(60)

        app.state.tasks.append(asyncio.create_task(angel_ops_worker()))

    async def refresh_market_data():
        # snapshot_pct_changes() is in-memory (reads WS-fed prices, no network),
        # so stock %s refresh every 15s. fetch_indices() is the only network call
        # here -> run it every OTHER cycle (~30s) to halve index-board egress. The
        # board still updates via the on-change broadcast and stays 30s-fresh;
        # stock %s keep their 15s cadence. orch.index_pct retains the last fetch on
        # skipped cycles, so update_market_data still feeds live values.
        from datetime import datetime

        from app.core.timeframes import IST
        from app.services.market_calendar import not_a_holiday

        cycle = 0
        board_tried_at = -1e9
        board_day = None        # the session whose closing board is on screen

        def _rescore() -> None:
            orch.run_sector_scope()
            orch.run_mpi()
            orch.run_dmpe()

        while True:
            try:
                if len(getattr(source, "holiday_trades", ())) >= 10:
                    source.holiday_trades.clear()
                    await not_a_holiday(datetime.now(IST).date())
                if (not is_market_open() and board_day != session_day()
                        and _time.monotonic() - board_tried_at >= 300):
                    # The market is closed: the board of the session that ended stays up
                    # until the next open, also when we (re)started after it. Sector
                    # order, MPI and DMPE depend on the index moves too.
                    board_tried_at, day = _time.monotonic(), session_day()
                    board, certain = await _closing_index_board(orch, source, day, settings.persistence_enabled)
                    if board:
                        if certain:
                            orch.update_indices(board)
                            await asyncio.to_thread(_rescore)
                        else:
                            orch.seed_index_board(board)
                        board_day = day
                        logger.info("Index board: closing quotes of %s for %d indices", day, len(board))
                if is_market_open():
                    if orch.state.breakout_scan_date != session_day():
                        # A session has begun: the breaks of the last one leave the board.
                        await asyncio.to_thread(orch.run_breakout_filter)
                    pct = await source.snapshot_pct_changes()
                    if hasattr(source, "fetch_indices"):
                        # Live: index_pct_changes() is dead ({} -- _index_pct is never
                        # populated). The real index %s come from fetch_indices, so
                        # update indices FIRST (that sets orch.index_pct), then pass
                        # that LIVE index_pct into update_market_data. Passing the dead
                        # {} here (the old order) briefly wiped orch.index_pct, and a
                        # concurrent sector-scope/MPI read then defaulted to BULLISH.
                        if cycle % 2 == 0:
                            indices = await source.fetch_indices()
                            if indices:
                                orch.update_indices(indices)
                        orch.update_market_data(orch.index_pct, pct)
                    else:
                        # Replay: index_pct_changes() carries the recorded index %s.
                        idx = await source.index_pct_changes()
                        orch.update_market_data(idx, pct)
            except Exception as e:
                if is_rate_limited(e):
                    logger.warning("market-data refresh rate-limited; backing off")
                else:
                    logger.exception("market-data refresh failed")
            cycle += 1
            await asyncio.sleep(15)

    app.state.tasks.append(asyncio.create_task(refresh_market_data()))

    # Fast index board (Dec 2026): index spots already stream on the Angel WS
    # (QUOTE mode, cached in RAM), but the board was only refreshed by the 30s
    # REST market-data loop -- and not at all in a cycle where its stock
    # snapshot call was rate-limited -- so the index cards moved every 30-60s+.
    # Fold the WS quotes into orch.indices every 2s (no REST cost); the REST
    # loop still fills any index the WS doesn't cover.
    async def fast_index_board():
        ws_reader = getattr(source, "_ws_indices", None)
        if ws_reader is None:
            return
        while True:
            await asyncio.sleep(2)
            try:
                if not is_market_open():
                    continue
                ws = ws_reader()
                if not ws:
                    continue
                merged = dict(orch.indices or {})
                changed = any(
                    (merged.get(n) or {}).get("ltp") != q.get("ltp")
                    or (merged.get(n) or {}).get("pct_change") != q.get("pct_change")
                    for n, q in ws.items()
                )
                if changed:
                    merged.update(ws)
                    orch.update_indices(merged)
            except Exception:
                logger.exception("fast index board refresh failed")

    app.state.tasks.append(asyncio.create_task(fast_index_board()))

    # Live index broadcast: push index prices to all connected /ws clients
    # every 2s when anything moved (indices only — stock prices polled by
    # frontend via /api/stocks). Was every 10s.
    async def broadcast_prices():
        from datetime import datetime as _dtb
        from app.core.timeframes import IST as _ISTb

        last_sig = None
        while True:
            await asyncio.sleep(2)
            try:
                if not orch.indices or not manager.wanted("price_update"):
                    continue
                # Skip a no-op push: if nothing moved since the last broadcast the
                # board is either genuinely flat or frozen (fetch failing). Either
                # way re-sending identical prices just makes a stale board look
                # live. Clients keep the last values; the stale flag tells them.
                sig = (
                    orch.feed_source,  # a WS<->REST-fallback flip must always emit
                    tuple(
                        (name, d.get("ltp"), d.get("pct_change"), d.get("high"), d.get("low"))
                        for name, d in orch.indices.items()
                    ),
                )
                if sig == last_sig:
                    continue
                last_sig = sig
                fetched = orch.indices_updated_at
                age = (_dtb.now(_ISTb) - fetched).total_seconds() if fetched else None
                payload = {
                    "event": "price_update",
                    "ts": str(orch.last_candle_at),
                    "feed_source": orch.feed_source,
                    "indices_age_seconds": round(age, 1) if age is not None else None,
                    "indices_stale": age is not None and age > 45,
                    "indices": [
                        {
                            "name": name,
                            "ltp": d.get("ltp") or 0.0,
                            "pct_change": d.get("pct_change") or 0.0,
                            # so the cards' points change / day range move live too
                            "change": d.get("change") or 0.0,
                            "high": d.get("high") or 0.0,
                            "low": d.get("low") or 0.0,
                        }
                        for name, d in orch.indices.items()
                    ],
                }
                await manager.broadcast(payload)
            except Exception:
                logger.exception("price broadcast failed")

    app.state.tasks.append(asyncio.create_task(broadcast_prices()))

    # Full-state WebSocket push: the frontend's dashboards poll /api/stocks,
    # /api/cz and /api/oi on overlapping ticks. On top of the in-memory response
    # cache, push the SAME payloads (same builders, so byte-identical shape)
    # over /ws whenever the engine state actually changes -- clients update
    # instantly without a REST round-trip. Frames only fire on change, so a flat
    # market sends nothing (clients keep their last good values).

    # Shared "engine state moved" signal. The scheduler's on_update hook (set up
    # in lifespan) sets it from the worker thread via call_soon_threadsafe, so
    # the full-state push below fires as soon as a job finishes rather than on a
    # fixed timer. Created here if lifespan has not already made it, so the
    # order the two start in never matters.
    state_dirty = getattr(app.state, "state_dirty", None)
    if state_dirty is None:
        state_dirty = asyncio.Event()
        app.state.state_dirty = state_dirty

    async def broadcast_full_state():
        from datetime import datetime as _dt_ws

        from app.core.timeframes import IST as _IST_WS
        from app.api.payloads import (
            build_cz_payload,
            build_oi_payload,
            cz_status,
            build_sp_meta,
            build_stocks_payload,
        )

        sent_ts: dict[str, object] = {}  # event -> the state it last carried
        while True:
            # Wake as soon as an engine job reports new state (state_dirty is
            # set by on_update, below), instead of always sleeping out a fixed
            # 10s tick. A breakout detected at 10:33:02 used to reach the
            # browser up to ten seconds later purely because this loop was
            # asleep; now it goes out within milliseconds of the scan.
            #
            # The 10s timeout stays as the safety net for anything that changes
            # state without going through on_update, and MIN_PUSH_GAP keeps a
            # burst of jobs finishing together from rebuilding the full
            # ~200-stock payload several times in the same second.
            MIN_PUSH_GAP = 1.0
            try:
                await asyncio.wait_for(state_dirty.wait(), timeout=10)
            except asyncio.TimeoutError:
                pass
            state_dirty.clear()
            try:
                state_ts = orch.state.updated_at
                oi_ts = orch.state.oi_updated_at
                # Only what changed AND an open page shows: the rest is not even built.
                due = [
                    event
                    for event, ts in (
                        ("stocks_update", state_ts),
                        ("cz_update", state_ts),
                        ("sp_update", state_ts),
                        ("oi_update", oi_ts),
                    )
                    if ts is not None and ts != sent_ts.get(event) and manager.wanted(event)
                ]
                if not due:
                    continue

                # stocks_update / sp_update / oi_update carry datetimes too
                # ("updated_at"); json.dumps in the broadcaster rejected them, so
                # Sector Scope never got a live frame. Encode them like cz_update.
                from app.core.jsonresponse import to_ist_jsonable

                if "stocks_update" in due:
                    stocks = await build_stocks_payload(orch)      # plain JSON types already
                    await manager.broadcast(
                        {
                            "event": "stocks_update",
                            "updated_at": stocks["updated_at"],
                            "count": stocks["count"],
                            "sp_finalized": stocks["sp_finalized"],
                            "active_timeframe": stocks["active_timeframe"],
                            "board": stocks["board"],
                            "stocks": stocks["stocks"],
                        }
                    )
                    sent_ts["stocks_update"] = state_ts
                if "cz_update" in due:
                    # The CZ rows hold datetimes; the broadcaster's json.dumps
                    # rejected them ("payload not serializable (cz_update)"), so
                    # the scanner never got a live frame and fell back to slow
                    # REST polling. Encode them exactly like the /api/cz REST
                    # response (IST ISO strings) so both paths render the same.
                    from app.core.jsonresponse import to_ist_jsonable

                    await manager.broadcast(
                        to_ist_jsonable(
                            {
                                "event": "cz_update",
                                "updated_at": state_ts,
                                "status": cz_status(orch, _dt_ws.now(_IST_WS)),
                                "cz": await build_cz_payload(orch),
                            }
                        )
                    )
                    sent_ts["cz_update"] = state_ts
                if "sp_update" in due:
                    await manager.broadcast(
                        to_ist_jsonable({"event": "sp_update", **build_sp_meta(orch)})
                    )
                    sent_ts["sp_update"] = state_ts

                if "oi_update" in due:
                    await manager.broadcast(
                        to_ist_jsonable(
                            {
                                "event": "oi_update",
                                "updated_at": oi_ts,
                                "stocks": build_oi_payload(orch)["stocks"],
                            }
                        )
                    )
                    sent_ts["oi_update"] = oi_ts

                await asyncio.sleep(MIN_PUSH_GAP)
            except Exception:
                logger.exception("full-state broadcast failed")
                await asyncio.sleep(MIN_PUSH_GAP)

    app.state.tasks.append(asyncio.create_task(broadcast_full_state()))

    # Warm-up ping: Render's free tier idles the instance after ~15 min with no
    # inbound traffic. A periodic hit on our own external /api/health counts as
    # inbound traffic, so the instance stays awake once it is running. Runs on
    # the event loop (not the scheduler thread) so it never contends with the
    # engine jobs.
    async def warm_ping():
        cfg = get_settings()
        if not cfg.warm_ping_enabled:
            return
        url = cfg.warm_ping_target
        if not url:
            logger.info("warm ping: no external URL configured; disabled")
            return
        import httpx

        client = httpx.AsyncClient(timeout=8)
        try:
            # The first one soon after the start. It used to wait a whole interval: with the
            # time since the last ping before the restart that was over 15 minutes, and Render
            # put the server to sleep from 09:11 to 10:38 on a market day (28 Dec 2026).
            wait = min(60, cfg.warm_ping_interval_seconds)
            while True:
                await asyncio.sleep(wait)
                wait = cfg.warm_ping_interval_seconds
                try:
                    r = await client.get(f"{url}/api/health")
                    if r.status_code != 200:
                        logger.warning("warm ping returned status %s", r.status_code)
                    else:
                        logger.info("warm ping ok (status %s)", r.status_code)
                except Exception:
                    logger.warning("warm ping failed", exc_info=True)
        finally:
            await client.aclose()

    app.state.tasks.append(asyncio.create_task(warm_ping()))

    # News page: the calendars' sources (NSE, BLS, Fed, RBI ...) are asked on a timer
    # and kept in the database, so a reader never waits for them and a source that
    # does not answer for a while does not empty the page.
    async def news_calendars():
        from app.services.calendar_prices import fno_symbols
        from app.services.market_calendar import keep_fresh

        await asyncio.sleep(30)     # after the start-up work
        await fno_symbols(source)
        await keep_fresh()

    if not settings.replay_mode:
        app.state.tasks.append(asyncio.create_task(news_calendars()))

    # Idle flusher: close out any 1-min candle whose minute has already passed
    # even if the symbol didn't tick again (sparse stocks) and the final 15:29
    # candle that no 15:30 tick would otherwise flush. Complements the tick path,
    # which only flushes minute X when a tick for X+1 arrives.
    if hasattr(source, "flush_stale_building"):
        from datetime import datetime as _dtf

        from app.core.timeframes import IST as _ISTf

        async def flush_stale():
            while True:
                await asyncio.sleep(5)
                try:
                    source.flush_stale_building(_dtf.now(_ISTf))
                except Exception:
                    logger.exception("stale-building flush failed")

        app.state.tasks.append(asyncio.create_task(flush_stale()))

    # WebSocket watchdog + REST fallback (live mode only). If the WS feed
    # stalls (no candle for ~2 min) during market hours, poll LTP snapshots via
    # REST to keep building candles so SP/breakout/CZ never go blind.
    if hasattr(source, "fetch_ltp_snapshot"):
        from datetime import datetime as _dt

        from app.core.timeframes import IST as _IST
        from app.core.timeframes import MARKET_CLOSE as _MC
        from app.core.timeframes import MARKET_OPEN as _MO

        STALL_SECONDS = 90

        def _market_open_now() -> bool:
            now = _dt.now(_IST)
            return _MO <= now.time() <= _MC and is_trading_day(now.date())

        async def feed_watchdog():
            # Poll every 15s so, once stalled, REST snapshots arrive frequently
            # enough to build usable 1-min candles for SP/CZ/breakout.
            last_restart = 0.0
            while True:
                await asyncio.sleep(15)
                try:
                    if not _market_open_now():
                        continue
                    age = orch.feed_health()["seconds_since_last_candle"]
                    if age is None or age > STALL_SECONDS:
                        # Reconnect the socket too (at most every 5 min); REST
                        # alone kept a dead feed dead for the whole session.
                        if hasattr(source, "restart_ws") and _time.monotonic() - last_restart > 300:
                            last_restart = _time.monotonic()
                            source.restart_ws()
                        snap = await source.fetch_ltp_snapshot()
                        if snap:
                            orch.ingest_ltp_snapshot(snap)
                            logger.warning(
                                "WS stalled (age=%ss) -> REST fallback fed %d LTPs",
                                age,
                                len(snap),
                            )
                except Exception:
                    logger.exception("feed watchdog failed")

        app.state.tasks.append(asyncio.create_task(feed_watchdog()))

    # OI refresh (live mode only -- replay has no futures OI). Polls the
    # batched getMarketData FULL feed every 60s and reclassifies buildup.
    if hasattr(source, "fetch_oi"):
        app.state.oi_status = {"last_error": None, "last_count": 0, "runs": 0}

        async def refresh_oi():
            nonlocal oi_measured_on
            # Small initial delay so the WS login settles before we fetch OI.
            # Jitter so this heavy loop doesn't phase-align with the other sweeps.
            await asyncio.sleep(20 + random.uniform(0, 10))
            from datetime import datetime as _dtoi
            from app.core.timeframes import IST as _ISToi
            from app.core.timeframes import MARKET_CLOSE as _MCoi
            from app.core.timeframes import MARKET_OPEN as _MOoi
            from app.db import repository

            last_oi_bucket = None  # last 5-min bucket persisted
            while True:
                try:
                    if is_market_open():
                        if oi_measured_on != session_day() and settings.persistence_enabled:
                            # A session began since we started: measure from the last close.
                            orch.set_prev_day_oi(await repository.load_latest_oi_baseline())
                            oi_measured_on = session_day()
                        oi_raw = await source.fetch_oi()
                        app.state.oi_status["runs"] += 1
                        app.state.oi_status["last_count"] = len(oi_raw)
                        if oi_raw:
                            orch.update_oi(oi_raw)
                            app.state.oi_status["last_error"] = None
                            # Persist a 5-minute OI snapshot: the refresh runs every
                            # 60s but we only write when the 5-min bucket rolls over,
                            # so a day is ~16k rows (not ~78k). Market hours only.
                            if settings.persistence_enabled and settings.persist_candles:
                                now = _dtoi.now(_ISToi)
                                in_session = is_trading_day(now.date()) and _MOoi <= now.time() <= _MCoi
                                bucket = floor_to_bucket(now)
                                if in_session and bucket != last_oi_bucket:
                                    try:
                                        n = await repository.save_oi_5m(bucket, oi_raw)
                                        last_oi_bucket = bucket
                                        logger.info(
                                            "Persisted %d OI rows @ %s", n, bucket.strftime("%H:%M")
                                        )
                                    except Exception:
                                        logger.exception("OI 5m persist failed")
                except Exception as e:
                    app.state.oi_status["last_error"] = repr(e)
                    if is_rate_limited(e):
                        logger.warning("OI refresh rate-limited; backing off")
                    else:
                        logger.exception("OI refresh failed")
                await asyncio.sleep(60 + random.uniform(0, 5))

        app.state.tasks.append(asyncio.create_task(refresh_oi()))

    # Options OI analytics (index options: PCR, Max Pain, strike-wise chain).
    # Heavier fetch -> every 60s, only the index options the dashboard shows.
    if hasattr(source, "fetch_option_chain"):
        # Every index that actually has tradable options (NSE NFO + BSE BFO).
        # Prioritise the main traded indices first (NIFTY 50, BANK NIFTY, SENSEX, FIN NIFTY)
        _ALL_OPT_KEYS = list(OPT_UNDERLYING.keys())
        _PRIORITY_ORDER = ["NIFTY 50", "BANK NIFTY", "SENSEX", "FIN NIFTY", "MIDCPNIFTY"]
        OPT_INDICES = [i for i in _PRIORITY_ORDER if i in _ALL_OPT_KEYS] + [
            i for i in _ALL_OPT_KEYS if i not in _PRIORITY_ORDER
        ]

        # When the 3-min collector runs it is the ONLY job that REST-fetches and
        # persists index chains: this loop then reads just the free WS cache.
        # Two jobs on one Angel OI key (this one every 30s) blew the rate limit.
        _collector_on = bool(
            settings.oi_collector_enabled
            and settings.persistence_enabled
            and settings.persist_candles
            and hasattr(source, "fetch_option_chain_multi")
            and hasattr(source, "get_available_expiries")
        )

        # Cache for available expiries per index (refreshed daily)
        _expiry_cache: dict[str, list[str]] = {}
        _expiry_cache_date: dict[str, date] = {}

        async def refresh_oi_analytics():
            from datetime import datetime as _dtoa, date as _date, time as _timeoa
            from app.core.timeframes import IST as _IStoa
            from app.core.timeframes import MARKET_CLOSE as _MCoa
            from app.core.timeframes import MARKET_OPEN as _MOoa
            from app.db import repository as _repo_oa
            from app.engine import sensex_oi as _sensex_oi

            # No chain fetch before 09:15 (the loop's fetch window enforces it),
            # but the pre-open branch below loads the prev-close baseline.
            await asyncio.sleep(5)

            last_idx_oi_bucket = None  # last 3-min bucket persisted
            last_stored_1540_oa_date = None
            _FETCH_END_TIME_OA = _timeoa(15, 41)
            # Prev-close OI is loaded from here so the 09:15 bucket already has
            # a real change baseline instead of being stored as "unavailable".
            # From 08:15 the official exchange close (getOIData, ~2 REST calls
            # per strike) is fetched while no market-hours loop needs the budget.
            _PREOPEN_OA = _timeoa(8, 15)
            prev_close_day = None
            official_run_day = None
            prev_close_inflight: set[str] = set()
            prev_close_failed_at: dict[str, float] = {}  # key -> monotonic time
            _PREV_CLOSE_RETRY_S = 600

            async def _load_prev_close(index: str, expiry: str) -> None:
                key = f"{index}:{expiry}"
                try:
                    # 1. The previous session's closing chain we stored ourselves:
                    #    one DB read, ready before 09:15, same totals Sensibull shows.
                    if settings.persistence_enabled:
                        try:
                            pc = await _repo_oa.load_index_prev_close_oi(index, expiry, _dtoa.now(_IStoa).date())
                        except Exception:
                            logger.exception("Stored prev-close OI read failed for %s", key)
                            pc = None
                        if pc:
                            orch.prev_close_oi[key] = pc["strikes"]
                            orch.prev_close_date[key] = pc["day"]
                            prev_close_failed_at.pop(key, None)
                            logger.info(
                                "Prev-close OI loaded for %s from %s close %s %s (%d strikes)",
                                key, pc.get("source", "stored"), pc["day"],
                                pc["bucket"].strftime("%H:%M") if pc.get("bucket") else "EOD",
                                len(pc["strikes"]),
                            )
                            return
                    # 2. Not stored (new expiry / missed session): Angel getOIData daily close.
                    base = await source.prev_day_oi(index, expiry)
                    if base:
                        orch.prev_close_oi[key] = base
                        day = getattr(source, "prev_oi_date", {}).get(key)
                        if day is not None:
                            orch.prev_close_date[key] = day
                        prev_close_failed_at.pop(key, None)
                        logger.info("Prev-close OI loaded for %s (%d strikes)", key, len(base))
                        if settings.persistence_enabled and _repo_oa.official_prev_close_usable(base):
                            try:
                                await _repo_oa.save_official_prev_close(
                                    index, expiry, _dtoa.now(_IStoa).date(), day, base
                                )
                            except Exception:
                                logger.exception("official prev-close save failed for %s", key)
                    else:
                        prev_close_failed_at[key] = _time.monotonic()
                        logger.warning("Prev-close OI empty for %s; retry in %ds", key, _PREV_CLOSE_RETRY_S)
                except Exception:
                    prev_close_failed_at[key] = _time.monotonic()
                    logger.exception("Prev-close OI load failed for %s", key)
                finally:
                    prev_close_inflight.discard(key)

            async def _load_official_prev_closes(day) -> None:
                """Pre-open: official exchange close for every target expiry, main indices first.

                Sequential on purpose (the general pool paces it). Each result is
                checked against our own stored close and persisted, so a restart
                during market hours reads it back from the DB instead of
                re-spending ~2 REST calls per strike.
                """
                if not (settings.persistence_enabled and hasattr(source, "prev_day_oi")):
                    return
                # Up to 3 passes: a pass that failed on a throttle resumes from
                # source.prev_day_oi's per-contract memo, and finished expiries
                # are skipped by the stored-official check below.
                for _pass in range(3):
                    await _official_pass(day)
                    if _dtoa.now(_IStoa).time() >= _MOoa:
                        return

            async def _official_pass(day) -> None:
                for index in OPT_INDICES:
                    try:
                        if not (_expiry_cache.get(index) and _expiry_cache_date.get(index) == day):
                            _expiry_cache[index] = await source.get_available_expiries(index)
                            _expiry_cache_date[index] = day
                        expiries = await resolve_target_expiries(source, index, _expiry_cache[index])
                    except Exception:
                        logger.exception("Official prev-close: expiries failed for %s", index)
                        continue
                    for expiry in expiries:
                        key = f"{index}:{expiry}"
                        if _dtoa.now(_IStoa).time() >= _MOoa:
                            logger.info("Official prev-close: market open, stopping pre-open fetch")
                            return
                        try:
                            if await _repo_oa.load_official_prev_close(index, expiry, day):
                                continue  # already fetched today (restart)
                            base = await source.prev_day_oi(index, expiry)
                            stored = await _repo_oa.load_index_prev_close_oi(index, expiry, day)
                            stored_strikes = stored["strikes"] if stored and stored.get("source") == "stored" else None
                            if not _repo_oa.official_prev_close_usable(base, stored_strikes):
                                logger.warning(
                                    "Official prev-close for %s rejected (empty or far from stored close); keeping stored",
                                    key,
                                )
                                continue
                            close_day = getattr(source, "prev_oi_date", {}).get(key)
                            await _repo_oa.save_official_prev_close(index, expiry, day, close_day, base)
                            if index in _sensex_oi.INDICES:  # without the strikes it gets wrong
                                base = (await _repo_oa.load_index_prev_close_oi(index, expiry, day) or {}).get("strikes") or base
                            orch.prev_close_oi[key] = base
                            if close_day is not None:
                                orch.prev_close_date[key] = close_day
                            logger.info("Official prev-close OI stored for %s (%d strikes)", key, len(base))
                        except Exception:
                            logger.exception("Official prev-close fetch failed for %s", key)

            def _ensure_prev_close(index: str, expiry: str) -> None:
                # Once per (index, expiry, day), in the background: ~2 calls per
                # strike, so it must never stall the 3-min collection. A failed
                # load waits before retrying, else this loop re-fires it every 30s.
                key = f"{index}:{expiry}"
                if (not expiry or key in orch.prev_close_oi or key in prev_close_inflight
                        or not hasattr(source, "prev_day_oi")
                        or _time.monotonic() - prev_close_failed_at.get(key, -1e9) < _PREV_CLOSE_RETRY_S):
                    return
                prev_close_inflight.add(key)
                app.state.tasks.append(asyncio.create_task(_load_prev_close(index, expiry)))

            while True:
                now = _dtoa.now(_IStoa)
                today = now.date()
                in_fetch_window = (
                    is_trading_day(today) and _MOoa <= now.time() <= _FETCH_END_TIME_OA
                )
                pre_open = is_trading_day(today) and _PREOPEN_OA <= now.time() < _MOoa
                if (in_fetch_window or pre_open) and prev_close_day != today:
                    orch.prev_close_oi.clear()
                    orch.prev_close_date.clear()
                    prev_close_failed_at.clear()
                    prev_close_day = today
                if pre_open and official_run_day != today:
                    official_run_day = today
                    app.state.tasks.append(asyncio.create_task(_load_official_prev_closes(today)))
                if pre_open:
                    for index in OPT_INDICES:
                        try:
                            if not (_expiry_cache.get(index) and _expiry_cache_date.get(index) == today):
                                _expiry_cache[index] = await source.get_available_expiries(index)
                                _expiry_cache_date[index] = today
                            for _exp in await resolve_target_expiries(source, index, _expiry_cache[index]):
                                _ensure_prev_close(index, _exp)
                        except Exception:
                            logger.exception("Pre-open prev-close OI scheduling failed for %s", index)
                if in_fetch_window:
                    # --- FETCH ---
                    # Never skip a bucket for budget: wait (bounded) for
                    # headroom, then fetch -- the REST gate queues calls, so a
                    # busy budget only delays this bucket, it can't drop it.
                    if hasattr(source, "wait_for_rest_budget"):
                        await source.wait_for_rest_budget(max_wait=45.0)
                    budget_ok = True
                    fetched_analytics_this_bucket: dict[str, dict] = {}
                    for index in OPT_INDICES:
                        try:
                            # 1. Prefer WS RAM cache (SmartWebSocketV2 SNAP_QUOTE mode 3)
                            ram_chain = getattr(source, "get_live_option_chain", lambda i: None)(index)
                            if ram_chain and ram_chain.get("strikes"):
                                _ensure_prev_close(index, ram_chain.get("expiry", ""))
                                # Index spot from the indices feed, not the option cache.
                                ram_chain["spot"] = orch.indices.get(index, {}).get("ltp") or ram_chain.get("spot", 0.0)
                                await asyncio.to_thread(orch.update_oi_analytics, index, ram_chain)  # CPU-heavy: keep the loop free
                                fetched_analytics_this_bucket[index] = orch.state.oi_analytics.get(index, ram_chain)
                                continue

                            if _collector_on:
                                # Collector owns REST; just make sure the expiries it
                                # fetched get their prev-close baseline.
                                for _k in list(orch.state.oi_analytics):
                                    if _k.startswith(f"{index}:"):
                                        _ensure_prev_close(index, _k.split(":", 1)[1])
                                continue

                            # 2. Fallback to REST fetch if RAM cache is cold
                            if budget_ok:
                                spot = orch.indices.get(index, {}).get("ltp", 0.0)

                                if _expiry_cache.get(index) and _expiry_cache_date.get(index) == today:
                                    all_expiries = _expiry_cache[index]
                                else:
                                    all_expiries = await source.get_available_expiries(index)
                                    _expiry_cache[index] = all_expiries
                                    _expiry_cache_date[index] = today

                                target_expiries = await resolve_target_expiries(source, index, all_expiries)

                                for _exp in target_expiries:
                                    _ensure_prev_close(index, _exp)
                                if target_expiries and hasattr(source, "fetch_option_chain_multi"):
                                    chain = await source.fetch_option_chain_multi(
                                        index, target_expiries, strikes_around=None, spot=spot
                                    )
                                    if chain.get("strikes_by_expiry"):
                                        await asyncio.to_thread(orch.update_oi_analytics, index, chain)  # CPU-heavy: keep the loop free
                                        fetched_analytics_this_bucket[index] = orch.state.oi_analytics.get(index, chain)
                                else:
                                    chain = await source.fetch_option_chain(index, strikes_around=None, spot=spot)
                                    if chain.get("strikes"):
                                        await asyncio.to_thread(orch.update_oi_analytics, index, chain)  # CPU-heavy: keep the loop free
                                        fetched_analytics_this_bucket[index] = orch.state.oi_analytics.get(index, chain)
                        except Exception as e:
                            if is_rate_limited(e):
                                logger.warning("OI analytics rate-limited for %s; backing off", index)
                            else:
                                logger.exception("OI analytics refresh failed for %s", index)

                    # --- PERSIST ---
                    if settings.persistence_enabled and settings.persist_candles and not _collector_on:
                        bucket = floor_to_bucket(now)
                        is_1540 = bucket.time().hour == 15 and bucket.time().minute == 40

                        should_persist = False
                        if is_1540:
                            if last_stored_1540_oa_date != today and now.time() <= _FETCH_END_TIME_OA:
                                should_persist = True
                        else:
                            if now.time() <= _MCoa and bucket != last_idx_oi_bucket:
                                should_persist = True

                        # Never stamp data onto a bucket that ended while the
                        # REST fallback was running: that bucket stays missing.
                        if should_persist and not is_1540 and floor_to_bucket(_dtoa.now(_IStoa)) != bucket:
                            logger.warning(
                                "index-OI %s bucket ended before its data arrived; left missing",
                                bucket.strftime("%H:%M"),
                            )
                            from app.db import ops_repo as _ops_oa
                            for _idx in fetched_analytics_this_bucket:
                                await _ops_oa.record_bucket(
                                    "index_oi", _idx, bucket, "missed",
                                    note="REST fallback finished after the bucket ended",
                                )
                            should_persist = False

                        if should_persist:
                            try:
                                snapshot = {}
                                for index in OPT_INDICES:
                                    if index in fetched_analytics_this_bucket:
                                        data = fetched_analytics_this_bucket[index]
                                        if data and data.get("expiry"):
                                            snapshot[index] = data

                                if snapshot:
                                    n = await _repo_oa.save_index_oi_5m(bucket, snapshot)
                                    if n > 0:
                                        last_idx_oi_bucket = bucket
                                        if is_1540:
                                            last_stored_1540_oa_date = today
                                        await _warm_oi_bucket_cache(bucket, snapshot, source)
                                        logger.info(
                                            "Persisted %d index-OI strike rows @ %s",
                                            n,
                                            bucket.strftime("%H:%M"),
                                        )
                            except Exception:
                                logger.exception("index-OI 3m persist failed")
                await asyncio.sleep(30)

        app.state.tasks.append(asyncio.create_task(refresh_oi_analytics()))

    if (
        settings.oi_collector_enabled
        and settings.persistence_enabled
        and settings.persist_candles
        and hasattr(source, "fetch_option_chain_multi")
        and hasattr(source, "get_available_expiries")
    ):
        from datetime import date as _date_col

        from app.core.timeframes import IST as _ISTcol
        from app.core.timeframes import MARKET_CLOSE as _MCcol
        from app.core.timeframes import MARKET_OPEN as _MOcol
        from app.db import repository as _repo_col

        _col_opt_indices = [i for i in _PRIORITY_ORDER if i in _ALL_OPT_KEYS] + [
            i for i in _ALL_OPT_KEYS if i not in _PRIORITY_ORDER
        ]
        _col_expiry_cache: dict[str, list[str]] = {}
        _col_expiry_cache_date: dict[str, _date_col] = {}

        # index -> bucket the fast WS snapshot already stored (read by the main loop).
        _ws_fast_done: dict[str, object] = {}
        # Bucket whose fast WS pass is over. Until then the main loop waits: it used to
        # start seconds later and store the very same chains a second time.
        _ws_fast_pass: dict[str, object] = {"done": None}

        async def snapshot_ws_chains_on_time():
            """Store every WebSocket-backed index chain at the START of each 3-min bucket.

            Why (Dec 2026): the main collector loop is sequential, so a slow REST
            pass for other indices delayed the WS snapshot -- NIFTY's "14:00"
            bucket was actually read at 14:02:45 and 13:48 / 13:57 were missed.
            OI moves lakhs within a minute (put +20 L between 12:00 and 12:03),
            so a late read showed different interval changes than Sensibull.
            The WS chain lives in RAM (no Angel REST budget), so it is read right
            at the bucket start here, independently of the REST loop.
            """
            from datetime import datetime as _dtw, time as _tw, timedelta as _tdw

            from app.core.timeframes import OI_BUCKET_MINUTES as _OBM
            from app.db import ops_repo as _ops_w

            last = None
            await asyncio.sleep(10)
            while True:
                try:
                    now = _dtw.now(_ISTcol)
                    if not is_trading_day(now.date()) or not (_MOcol <= now.time() <= _tw(15, 41)):
                        await asyncio.sleep(5)
                        continue
                    bucket = floor_to_bucket(now)
                    if bucket == last:
                        nxt = bucket + _tdw(minutes=_OBM)
                        await asyncio.sleep(max(0.5, min(10.0, (nxt - _dtw.now(_ISTcol)).total_seconds() + 0.5)))
                        continue
                    snap: dict[str, dict] = {}
                    for index in list(_col_opt_indices):
                        ws_chain = getattr(source, "get_live_option_chain", lambda i: None)(index)
                        if not (ws_chain and ws_chain.get("strikes")):
                            continue
                        chain = {
                            "index": index,
                            "expiries": [ws_chain.get("expiry", "")],
                            "spot": orch.indices.get(index, {}).get("ltp") or ws_chain.get("spot", 0.0),
                            "strikes_by_expiry": {ws_chain.get("expiry", ""): ws_chain.get("strikes", [])},
                            "as_of": ws_chain.get("as_of"),
                        }
                        try:
                            await asyncio.to_thread(orch.update_oi_analytics, index, chain)
                            d = orch.state.oi_analytics.get(index, chain)
                            if d and d.get("expiry"):
                                snap[index] = d
                        except Exception:
                            logger.exception("OI on-time WS snapshot failed for %s", index)
                    last = bucket
                    if not snap:
                        _ws_fast_pass["done"] = bucket
                        continue
                    read_at = _dtw.now(_ISTcol)
                    n = await _repo_col.save_index_oi_5m(bucket, snap)
                    _ws_fast_done.update(dict.fromkeys(snap, bucket))
                    _ws_fast_pass["done"] = bucket
                    for _i, _d in snap.items():
                        await _ops_w.record_bucket(
                            "index_oi", _i, bucket, "complete" if n > 0 else "partial",
                            rows_stored=len(_d.get("strikes") or []), finished_at=read_at,
                            note="ws on-time",
                        )
                    if n > 0:
                        logger.info("OI on-time WS snapshot: %d rows @ %s read %s (%s)",
                                    n, bucket.strftime("%H:%M"), read_at.strftime("%H:%M:%S"), ",".join(snap))
                        await _warm_oi_bucket_cache(bucket, snap, source)
                        try:
                            from app.services.oi_history import schedule_rewarm as _hr
                            from app.services.oi_dashboard import schedule_rewarm as _dr
                            _hr(app, orch, snap.keys())
                            _dr(app, orch, snap.keys())
                        except Exception:
                            logger.exception("OI on-time WS snapshot: rewarm failed")
                except Exception:
                    logger.exception("OI on-time WS snapshot cycle failed")
                    await asyncio.sleep(5)

        async def collect_full_oi_history():
            nonlocal _col_opt_indices
            await asyncio.sleep(15)  # Fast startup alignment
            import time as _t_col
            from datetime import datetime as _dtcol, time as _timecol, timedelta as _td_col

            from app.core.timeframes import OI_BUCKET_MINUTES
            from app.data.angel_pool import DeadlineExceeded
            from app.db import ops_repo as _ops_repo

            last_stored_1540_date = None
            _FETCH_END_TIME = _timecol(15, 41)
            # Indices stored for `done_bucket`. An index that failed (rate limit,
            # timeout) is retried every 10s until its bucket ends, instead of
            # the whole bucket being given up after one try.
            done_bucket = None
            done: set[str] = set()
            stamped_ahead: dict[str, object] = {}  # index -> later bucket a slow REST fetch was stored under
            tries: dict[str, int] = {}
            _MAX_TRIES = 3  # per index per bucket; caps calls if Angel keeps failing

            while True:
                try:
                    now = _dtcol.now(_ISTcol)
                    today = now.date()
                    in_fetch_window = (
                        is_trading_day(today) and _MOcol <= now.time() <= _FETCH_END_TIME
                    )
                    if not in_fetch_window:
                        await asyncio.sleep(10)
                        continue

                    bucket = floor_to_bucket(now)
                    is_1540_bucket = bucket.time().hour == 15 and bucket.time().minute == 40
                    if bucket != done_bucket:
                        # Record every index the ending bucket never got: a past
                        # OI value cannot be fetched later, so it is marked
                        # missed instead of disappearing silently.
                        if done_bucket is not None:
                            for _idx in _col_opt_indices:
                                if _idx not in done:
                                    await _ops_repo.record_bucket(
                                        "index_oi", _idx, done_bucket, "missed",
                                        note=f"{tries.get(_idx, 0)} attempt(s), no data before bucket end",
                                    )
                        # An index already stored for this bucket by a REST fetch
                        # that finished late in the previous cycle is done.
                        done_bucket, tries = bucket, {}
                        done = {i for i, b in stamped_ahead.items() if b == bucket}
                        stamped_ahead.clear()

                    if _ws_fast_pass["done"] != bucket and (now - bucket).total_seconds() < 45:
                        await asyncio.sleep(1)
                        continue
                    # Already stored on time by snapshot_ws_chains_on_time.
                    done |= {i for i, b in _ws_fast_done.items() if b == bucket}

                    if is_1540_bucket:
                        if last_stored_1540_date == today:
                            # 15:40 bucket already successfully stored for today; stop fetching/updating
                            await asyncio.sleep(10)
                            continue
                        if now.time() > _FETCH_END_TIME:
                            # 15:40->15:41 window passed without real data; stop attempting
                            await asyncio.sleep(10)
                            continue
                    else:
                        if now.time() > _MCcol or all(
                            i in done or tries.get(i, 0) >= _MAX_TRIES for i in _col_opt_indices
                        ):
                            await asyncio.sleep(10)
                            continue

                    _col_opt_indices = _col_opt_indices[1:] + _col_opt_indices[:1]

                    async def _persist(snap: dict, stamp, started=None) -> bool:
                        snap = {i: d for i, d in snap.items() if d and d.get("expiry")}
                        if not snap:
                            return False
                        collected = _dtcol.now(_ISTcol)
                        # Newest wins: never overwrite a complete bucket with an
                        # older response.
                        for _i in list(snap):
                            if await _ops_repo.newer_complete_exists("index_oi", _i, stamp, collected):
                                snap.pop(_i)
                        if not snap:
                            return False
                        try:
                            n = await _repo_col.save_index_oi_5m(stamp, snap)
                        except Exception as _e:
                            for _i in snap:
                                await _ops_repo.record_bucket(
                                    "index_oi", _i, stamp, "partial", started_at=started,
                                    note=f"db write failed: {_e!r}"[:200],
                                )
                            raise
                        for _i, _d in snap.items():
                            _rows = len(_d.get("strikes") or [])
                            await _ops_repo.record_bucket(
                                "index_oi", _i, stamp, "complete" if n > 0 and _rows else "partial",
                                rows_stored=_rows, started_at=started, finished_at=collected,
                            )
                        if n <= 0:
                            return False
                        logger.info(
                            "OI history collector: persisted %d index-OI strike rows @ %s (%s)",
                            n, stamp.strftime("%H:%M"), ",".join(snap),
                        )
                        await _warm_oi_bucket_cache(stamp, snap, source)
                        from app.services.oi_history import schedule_rewarm
                        schedule_rewarm(app, orch, snap.keys())
                        try:
                            from app.services.oi_dashboard import schedule_rewarm as _dash_rewarm
                            _dash_rewarm(app, orch, snap.keys())
                        except Exception:
                            logger.exception("oi dashboard: rewarm schedule failed")
                        return True

                    # Phase 1 -- WS snap-quote chains cost no REST budget: store
                    # them for this bucket right away. They used to wait behind
                    # the REST indices below, and a throttled REST pass (60s pool
                    # waits) pushed the save 15-30 min late, leaving holes
                    # ("no data") in the build-up heatmap.
                    ws_snap: dict[str, dict] = {}
                    rest_todo: list[str] = []
                    for index in _col_opt_indices:
                        if index in done or tries.get(index, 0) >= _MAX_TRIES:
                            continue
                        ws_chain = getattr(source, "get_live_option_chain", lambda i: None)(index)
                        if not (ws_chain and ws_chain.get("strikes")):
                            # Right after a (re)start the stream needs a minute or two for
                            # the whole chain: worth waiting for while the bucket has time.
                            _ends = now.replace(hour=15, minute=41, second=0) if is_1540_bucket \
                                else bucket + _td_col(minutes=OI_BUCKET_MINUTES)
                            if (_ends - now).total_seconds() > 75 and \
                                    getattr(source, "option_chain_warming", lambda i: False)(index):
                                continue
                            rest_todo.append(index)
                            continue
                        tries[index] = tries.get(index, 0) + 1
                        try:
                            chain = {
                                "index": index,
                                "expiries": [ws_chain.get("expiry", "")],
                                "spot": orch.indices.get(index, {}).get("ltp") or ws_chain.get("spot", 0.0),
                                "strikes_by_expiry": {ws_chain.get("expiry", ""): ws_chain.get("strikes", [])},
                                "as_of": ws_chain.get("as_of"),
                            }
                            await asyncio.to_thread(orch.update_oi_analytics, index, chain)  # CPU-heavy: keep the loop free
                            ws_snap[index] = orch.state.oi_analytics.get(index, chain)
                        except Exception:
                            logger.exception("OI history collector (WS) failed for %s", index)
                    if await _persist(ws_snap, bucket):
                        done |= {i for i, d in ws_snap.items() if d and d.get("expiry")}

                    # Phase 2 -- REST chains, each stored as soon as it arrives,
                    # stamped with the bucket it actually finished in (data
                    # fetched at 10:47 is not the 10:33 bucket).
                    for index in rest_todo:
                        tries[index] = tries.get(index, 0) + 1
                        try:
                            if (
                                _col_expiry_cache.get(index)
                                and _col_expiry_cache_date.get(index) == today
                            ):
                                all_expiries = _col_expiry_cache[index]
                            else:
                                all_expiries = await source.get_available_expiries(index)
                                _col_expiry_cache[index] = all_expiries
                                _col_expiry_cache_date[index] = today
                            target_expiries = await resolve_target_expiries(source, index, all_expiries)
                            if not target_expiries:
                                done.add(index)  # nothing to fetch for this index
                                continue
                            spot = orch.indices.get(index, {}).get("ltp", 0.0)
                            # Index OI is priority 1 in the router; the deadline
                            # (bucket end - 10 s) stops a fetch that could only
                            # arrive after its bucket.
                            _started = _dtcol.now(_ISTcol)
                            _bucket_end = bucket + _td_col(minutes=OI_BUCKET_MINUTES)
                            _deadline = _t_col.monotonic() + max(
                                1.0, (_bucket_end - _started).total_seconds() - 10.0)
                            chain = await source.fetch_option_chain_multi(
                                index, target_expiries, strikes_around=None, spot=spot,
                                retry_on_rate_limit=True, deadline=_deadline,
                            )
                            if not chain.get("strikes_by_expiry"):
                                continue
                            await asyncio.to_thread(orch.update_oi_analytics, index, chain)  # CPU-heavy: keep the loop free
                            stamp = floor_to_bucket(_dtcol.now(_ISTcol))
                            if stamp != bucket and stamp.time() > _MCcol:
                                stamp = bucket  # finished after the close: keep its own bucket
                            if await _persist({index: orch.state.oi_analytics.get(index, chain)}, stamp, _started):
                                if stamp == bucket:
                                    done.add(index)
                                else:
                                    stamped_ahead[index] = stamp
                        except DeadlineExceeded:
                            logger.warning(
                                "OI history collector: %s could not be fetched before the %s bucket ended",
                                index, bucket.strftime("%H:%M"),
                            )
                        except Exception as e:
                            if is_rate_limited(e):
                                logger.warning(
                                    "OI history collector rate-limited for %s; backing off", index
                                )
                            else:
                                logger.exception("OI history collector failed for %s", index)

                    if is_1540_bucket:
                        if done >= set(_col_opt_indices):
                            last_stored_1540_date = today
                            logger.info("OI history collector: stored REAL 15:40 final index-OI bucket @ %s",
                                        bucket.strftime("%H:%M"))
                        elif not ws_snap and not done:
                            logger.warning(
                                "OI history collector: 15:40 bucket fetch returned no valid data; will retry within 15:40-15:41 window"
                            )
                except Exception:
                    logger.exception("OI history collector cycle failed")
                await asyncio.sleep(10)

        app.state.tasks.append(asyncio.create_task(collect_full_oi_history()))
        app.state.tasks.append(asyncio.create_task(snapshot_ws_chains_on_time()))
        async def capture_final_close_oi():
            """Store each index's FINAL post-close option chain as the day's last bucket.

            Why (Dec 2026): a collector pass takes ~4-5 min, so the last bucket it
            managed to store was 15:36 (written at 15:40:57) and the fetch window
            closes at 15:41. OI keeps falling into the close and the exchange's
            final OI arrives after it, so the page ended on a stale reading
            (NIFTY 25900 put 51.6 L vs the final 46.38 L that Angel's own option
            chain and Sensibull show). That stale bucket was also tomorrow's
            "previous close" baseline.

            After the close the REST budget is idle: fetch the full chain once at
            15:45+ and again from 16:15 (late exchange updates), and store it OVER
            the 15:40 bucket. It used to go beside it as 15:39, and every reader
            takes the newest bucket: on 23 Dec 2026 a half-filled 15:40 chain (the
            server had restarted at 15:37) stayed the day's close, and would have
            been the next day's baseline.
            Only on a day the collector actually stored data (never on holidays).
            """
            from datetime import datetime as _dtf, time as _tf

            from app.db import ops_repo as _ops_f

            passes = (_tf(15, 45), _tf(16, 15))
            done_passes: dict = {}  # date -> set of pass indexes stored
            await asyncio.sleep(30)
            while True:
                try:
                    now = _dtf.now(_ISTcol)
                    today = now.date()
                    due = [i for i, t in enumerate(passes)
                           if now.time() >= t and i not in done_passes.get(today, set())]
                    if not is_trading_day(today) or now.time() > _tf(23, 30) or not due:
                        await asyncio.sleep(60)
                        continue
                    # The list rotates, so its first entry can be an index that never trades.
                    _main = [i for i in _PRIORITY_ORDER if i in _col_opt_indices]
                    if today not in {await _repo_col.latest_index_oi_date(i, min_buckets=1) for i in _main}:
                        done_passes.setdefault(today, set()).update(range(len(passes)))  # holiday / no data today
                        continue
                    stamp = now.replace(hour=15, minute=40, second=0, microsecond=0)
                    stored = []
                    for index in _col_opt_indices:
                        try:
                            all_exp = await source.get_available_expiries(index)
                            targets = await resolve_target_expiries(source, index, all_exp)
                            if not targets:
                                continue
                            chain = await source.fetch_option_chain_multi(
                                index, targets, strikes_around=None,
                                spot=orch.indices.get(index, {}).get("ltp", 0.0),
                                retry_on_rate_limit=True,
                            )
                            if not chain.get("strikes_by_expiry"):
                                continue
                            # A mostly-zero answer (e.g. BFO AB1012) must never
                            # replace the day's close.
                            from app.engine.oi_prev_close import official_prev_close_usable as _usable
                            if not all(
                                _usable({r["strike"]: r for r in rows})
                                for rows in chain["strikes_by_expiry"].values() if rows
                            ):
                                logger.warning("Final close OI: %s answer mostly empty, skipped", index)
                                continue
                            await asyncio.to_thread(orch.update_oi_analytics, index, chain)
                            snap = {index: orch.state.oi_analytics.get(index, chain)}
                            snap = {i: d for i, d in snap.items() if d and d.get("expiry")}
                            if not snap:
                                continue
                            n = await _repo_col.save_index_oi_5m(stamp, snap)
                            await _ops_f.record_bucket(
                                "index_oi", index, stamp, "complete" if n > 0 else "partial",
                                rows_stored=n, finished_at=_dtf.now(_ISTcol),
                                note="final post-close chain",
                            )
                            if n > 0:
                                stored.append(index)
                                await _warm_oi_bucket_cache(stamp, snap, source)
                        except Exception:
                            logger.exception("Final close OI: %s failed", index)
                    # Every pass already due is covered by this one fetch.
                    done_passes.setdefault(today, set()).update(due)
                    logger.info("Final close OI pass %d stored for %s @ 15:40: %s",
                                due[-1] + 1, today, ", ".join(stored) or "none")
                    if stored:
                        try:
                            from app.services.oi_history import schedule_rewarm as _hr
                            from app.services.oi_dashboard import schedule_rewarm as _dr
                            _hr(app, orch, stored)
                            _dr(app, orch, stored)
                        except Exception:
                            logger.exception("Final close OI: rewarm failed")
                except Exception:
                    logger.exception("Final close OI cycle failed")
                    await asyncio.sleep(60)

        app.state.tasks.append(asyncio.create_task(capture_final_close_oi()))

        # Warm the valid-expiry cache in the BACKGROUND so a cold boot never makes
        # the first history request block on an Angel scrip-master download (that
        # was a ~20s synchronous call in the request path). Non-blocking.
        try:
            from app.engine.oi_backfill import warm_valid_expiries

            for _idx in OPT_INDICES:
                warm_valid_expiries(app, _idx)
        except Exception:
            logger.exception("failed to warm OI valid-expiry cache")

    # Per-stock option-chain OI (Total Call/Put OI per F&O stock, FULL nearest
    # expiry chain, in SHARES) + per-strike detail + own spot/futures prices.
    #
    # Two tiers, because Angel caps quotes at 5000 calls/hour per account and one
    # full-chain pass over every F&O stock is ~240 calls (~12k contracts):
    #   * SWEEP  -- every stock, a new pass at most every STOCK_OI_SWEEP_MINUTES
    #               (back-to-back if a pass runs long). Saved in chunks as it goes.
    #   * FOCUS  -- the stock(s) open on the Stock OI page (+ STOCK_OI_FOCUS_SYMBOLS),
    #               full chain every STOCK_OI_FOCUS_INTERVAL_SECONDS (~3 calls each).
    # Every row is stamped with the IST MINUTE its quotes actually arrived (never
    # the minute a long pass started), so the timeline is honest.
    # Write-time checks: incomplete symbols are dropped inside the fetch, and a
    # total that jumps > STOCK_OI_JUMP_PCT vs the last saved row is held back
    # until the next pass confirms it (stock_oi_ingest.screen_jumps).
    if hasattr(source, "fetch_stock_option_oi"):
        from datetime import datetime as _dts
        from datetime import time as _tm

        from app.core.timeframes import IST as _ISTs
        from app.core.timeframes import MARKET_OPEN as _MOs
        from app.db import repository as _repo_s
        from app.services import stock_oi_focus as _focus
        from app.services.stock_oi_ingest import bucket_of, screen_jumps

        _soi_last_saved: dict[str, float] = {}
        _soi_pending: dict[str, float] = {}
        _soi_day: dict[str, object] = {"day": None}

        def _soi_in_session(now) -> bool:
            # Stock F&O trade until 15:45; a pass may finish a few minutes later
            # and is then stamped 15:45 (bucket_of clamps), capturing the close.
            return is_trading_day(now.date()) and _MOs <= now.time() <= _tm(15, 55)

        def _soi_spots() -> dict[str, float]:
            return {
                s: r.get("ltp", 0.0)
                for s, r in (getattr(orch, "_latest_oi_raw", {}) or {}).items()
                if r.get("ltp")
            }

        async def _soi_save(data: dict, tier: str) -> int:
            """Screen + persist rows stamped with the minute they arrived."""
            now = _dts.now(_ISTs)
            if _soi_day["day"] != now.date():
                _soi_last_saved.clear()
                _soi_pending.clear()
                _soi_day["day"] = now.date()
            bucket = bucket_of(now, 1)
            accepted, flagged = screen_jumps(data or {}, _soi_last_saved, _soi_pending, settings.stock_oi_jump_pct)
            if flagged:
                logger.warning(
                    "stock-OI %s %s: total OI jump > %.0f%% held for confirmation: %s",
                    tier, bucket.strftime("%H:%M"), settings.stock_oi_jump_pct, ",".join(flagged[:15]),
                )
            if not (accepted and settings.persistence_enabled and settings.persist_candles):
                return 0
            try:
                n = await _repo_s.save_stock_option_oi(bucket, accepted)
            except Exception as _e:
                from app.db import ops_repo as _ops_s
                for sym in accepted:
                    await _ops_s.record_bucket(f"stock_oi_{tier}", sym, bucket, "partial",
                                               note=f"db write failed: {_e!r}"[:200])
                raise
            from app.db import ops_repo as _ops_s
            for sym, rec in accepted.items():
                _soi_last_saved[sym] = float(rec["call_oi"]) + float(rec["put_oi"])
            if n > 0:
                await _ops_s.record_complete(f"stock_oi_{tier}", list(accepted), bucket)
            else:
                for sym in accepted:
                    await _ops_s.record_bucket(f"stock_oi_{tier}", sym, bucket, "partial")
            for sym in flagged:
                await _ops_s.record_bucket(f"stock_oi_{tier}", sym, bucket, "partial",
                                           note="OI jump held for confirmation")
            return n

        async def refresh_stock_option_oi():
            """SWEEP tier: every F&O stock's full chain."""
            import time as _t

            if settings.persistence_enabled:
                try:
                    await _repo_s.purge_legacy_stock_option_oi()
                    await _repo_s.ensure_stock_option_oi_baseline()
                except Exception:
                    logger.exception("stock-OI: startup purge / baseline backfill failed")
                # Replace the captured close with NSE's official one if it is out
                # (the instance often restarts, so do not rely on the cron alone).
                from app.services.nse_bhavcopy import apply_latest_official_baselines as _bhav

                await _bhav()

            # Jitter so the heaviest sweep doesn't phase-align with the others.
            await asyncio.sleep(40 + random.uniform(0, 10))  # let refresh_oi populate spots first
            interval = max(1, settings.stock_oi_sweep_minutes) * 60
            last_start: float | None = None
            last_day = None
            close_done = False
            closes_done = None          # the session whose closing OI is complete for the next one
            closes_retry_at = 0.0

            async def _complete_closes(now) -> None:
                """Between two sessions: read the closing OI a stock still lacks for its
                next expiry (all of them after an expiry day). See stock_oi_rollover."""
                nonlocal closes_done, closes_retry_at
                from app.services import stock_oi_rollover as _roll

                day = _roll.readable_close(now)
                if (day is None or day == closes_done or not settings.persistence_enabled
                        or _t.monotonic() < closes_retry_at):
                    return
                closes_retry_at = _t.monotonic() + 900
                try:
                    from app.data.angel_pool import angel_budget_share as _share
                    from app.data.angel_pool import angel_priority as _prio_c

                    with _share("stock_oi", settings.stock_oi_budget_share), _prio_c(5):
                        r = await _roll.store_missing_closes(source, now)
                    if r["saved"] >= r["missing"]:
                        closes_done = day
                except Exception as e:  # tried again in 15 minutes
                    logger.warning("stock-OI: closing OI for the next session not complete: %r", e)

            while True:
                now = _dts.now(_ISTs)
                if last_day != now.date():
                    last_start, last_day, close_done = None, now.date(), False
                # ONE closing pass records the close and writes tomorrow's
                # baseline (a fallback: NSE's bhavcopy replaces it ~18:00). It
                # starts at 16:00, not 15:45: the exchange's final OI lands a few
                # minutes after the close (Dec 8 2026: a 15:31 read was stale).
                closing = is_trading_day(now.date()) and _tm(16, 0) <= now.time() <= _tm(17, 0)
                if closing:
                    due = not close_done
                else:
                    due = _soi_in_session(now) and (
                        last_start is None or _t.monotonic() - last_start >= interval
                    )
                if not due:
                    await _complete_closes(now)
                    await asyncio.sleep(10)
                    continue
                last_start = _t.monotonic()
                saved = 0

                async def _on_chunk(kept, dropped):
                    nonlocal saved
                    saved += await _soi_save(kept, "sweep")
                    if dropped:
                        from app.db import ops_repo as _ops_c
                        _b = bucket_of(_dts.now(_ISTs), 1)
                        for _sym in dropped:
                            await _ops_c.record_bucket("stock_oi_sweep", _sym, _b, "partial",
                                                       note="incomplete chain (failed batch)")

                try:
                    # Only the stocks of STOCK_OI_SECTORS (None = every F&O stock):
                    # the whole universe does not fit the Angel quote budget.
                    from app.services.sectorial_oi_service import sweep_symbols as _sweep_syms

                    from app.data.angel_pool import angel_budget_share as _share
                    from app.data.angel_pool import angel_priority as _prio_s

                    # Oldest data first. A restart begins a new pass: in a fixed
                    # order the first stocks were refreshed again each time and
                    # the last ones went without data for hours.
                    try:
                        last_saved = await _repo_s.stock_option_oi_last_saved(now.date())
                    except Exception:
                        logger.warning("stock-OI: last-saved lookup failed; default order", exc_info=True)
                        last_saved = None
                    # Capped share + lowest live priority: other pages first.
                    with _share("stock_oi", settings.stock_oi_budget_share), _prio_s(4):
                        data = await source.fetch_stock_option_oi(
                            _soi_spots(), symbols=_sweep_syms(), on_chunk=_on_chunk,
                            chunk_size=max(1, settings.stock_oi_save_chunk), last_saved=last_saved,
                        )
                    logger.info(
                        "stock-OI sweep%s: %d symbols complete, %d rows saved in %.0fs",
                        " (closing)" if closing else "", len(data or {}), saved, _t.monotonic() - last_start,
                    )
                    if closing:
                        close_done = True
                        if settings.persistence_enabled:
                            n = await _repo_s.save_stock_option_oi_baseline(
                                await _repo_s.load_stock_option_oi_close_today()
                            )
                            logger.info("stock-OI: saved %d closing baselines for tomorrow", n)
                except Exception as e:
                    if is_rate_limited(e):
                        logger.warning("stock-OI sweep rate-limited; backing off")
                    else:
                        logger.exception("stock-OI sweep failed: %r", e)
                    await asyncio.sleep(15)

        async def refresh_focus_stock_oi():
            """FOCUS tier: the stock(s) being viewed, full chain every minute."""
            import time as _t

            from app.services import stock_oi_backfill as _bf

            _bf.register_source(source)
            await asyncio.sleep(30 + random.uniform(0, 5))
            period = max(15, settings.stock_oi_focus_interval_seconds)
            fixed = _focus.fixed_symbols(settings.stock_oi_focus_symbols)
            restored_day = None
            while True:
                started = _t.monotonic()
                now = _dts.now(_ISTs)
                sticky = now.date() if settings.stock_oi_focus_sticky_day else None
                if sticky and restored_day != now.date() and settings.persistence_enabled:
                    # After a restart, keep collecting the stocks that were
                    # being collected every minute earlier today.
                    restored_day = now.date()
                    try:
                        from app.db import ops_repo as _ops_f

                        prior = await _ops_f.recent_keys("stock_oi_focus", now.date(), settings.stock_oi_focus_max)
                        if prior:
                            _focus.restore(prior, now.date())
                            logger.info("stock-OI focus restored after restart: %s", ",".join(prior))
                    except Exception:
                        logger.warning("stock-OI focus restore failed", exc_info=True)
                syms = (
                    _focus.active(settings.stock_oi_focus_ttl_seconds, settings.stock_oi_focus_max, fixed, sticky)
                    if _soi_in_session(now) else []
                )
                if syms:
                    try:
                        from app.data.angel_pool import angel_budget_share as _share
                        from app.data.angel_pool import angel_priority as _prio
                        # stock a user is viewing: ahead of the full sweep, but
                        # inside the same stock-OI share of the Angel budget
                        with _share("stock_oi", settings.stock_oi_budget_share), _prio(2):
                            data = await source.fetch_stock_option_oi(_soi_spots(), symbols=set(syms))
                        n = await _soi_save(data, "focus")
                        logger.info(
                            "stock-OI focus %s: %d/%d saved (%.1fs)",
                            ",".join(syms), n, len(syms), _t.monotonic() - started,
                        )
                        # Fill what was never collected today (before the
                        # first view / an outage) in the background.
                        if n:
                            for _s in syms:
                                _bf.schedule(_s)
                    except Exception as e:
                        if is_rate_limited(e):
                            logger.warning("stock-OI focus rate-limited; retrying next cycle")
                        else:
                            logger.exception("stock-OI focus failed: %r", e)
                await asyncio.sleep(max(5.0, period - (_t.monotonic() - started)))

        async def fill_stock_oi_gaps():
            """Every 5 minutes: whatever stock has a quarter of an hour without a reading today
            (a pass that left it out, a restart) is rebuilt from the exchange's OI history,
            whether someone opened it or not. See stock_oi_backfill."""
            from app.data.angel_pool import angel_budget_share as _share
            from app.data.angel_pool import angel_priority as _prio_g
            from app.services import stock_oi_backfill as _bf_d
            from app.services import stock_oi_rollover as _roll

            await asyncio.sleep(300)    # one pass first: it tells which contracts traded at all
            while True:
                now = _dts.now(_ISTs)
                t = now.time()
                # not between the close and the closing pass: the final OI is still landing
                if (settings.persistence_enabled and is_trading_day(now.date())
                        and (_MOs <= t <= _tm(15, 45) or _tm(16, 30) <= t <= _tm(23, 30))):
                    try:
                        n = await _bf_d.schedule_day(now)
                        if n:
                            logger.info("stock-OI: %d stocks have gaps today; filling them from the OI history", n)
                    except Exception:
                        logger.exception("stock-OI: looking for the day's gaps failed")
                    try:
                        with _share("stock_oi", settings.stock_oi_budget_share), _prio_g(5):
                            await _roll.complete_close_strikes(source, now)
                    except Exception:
                        logger.exception("stock-OI: completing the previous close failed")
                await asyncio.sleep(300)

        app.state.tasks.append(asyncio.create_task(refresh_stock_option_oi()))
        app.state.tasks.append(asyncio.create_task(refresh_focus_stock_oi()))
        app.state.tasks.append(asyncio.create_task(fill_stock_oi_gaps()))

        # Sectorial OI (15 sector aggregates): independent 5-min per-contract
        # snapshots for /api/sectorial-oi. Reuses the stock-OI OPTSTK chain cache.
        # Off by default: the sector endpoints aggregate `stock_option_oi`, so
        # this second sweep of the same contracts only spent REST budget.
        if settings.sectorial_snapshot_collector:
            from app.services.sectorial_oi_service import sectorial_service as _sectorial_svc

            app.state.tasks.append(asyncio.create_task(
                _sectorial_svc.run_collector(
                    source, lambda: getattr(orch, "_latest_oi_raw", {})
                )
            ))

    # Candle persistence is BUFFERED and flushed in batches -- one DB connection
    # per flush, not one per candle. A task-per-candle exhausted the Neon pool
    # (QueuePool limit reached) under 210-stock live load.
    candle_buffer: list = []
    # Live minutes completed by a late piece (merged in the book): the first
    # piece is already stored, and the normal flush is ON CONFLICT DO NOTHING,
    # so these go out with overwrite=True.
    merged_buffer: list = []
    if settings.persistence_enabled and settings.persist_candles:
        from app.db import repository

        async def flush_candles():
            while True:
                await asyncio.sleep(10)
                if merged_buffer:
                    fixes = merged_buffer[:]
                    merged_buffer.clear()
                    try:
                        await repository.save_candles_bulk(fixes, overwrite=True)
                    except Exception:
                        logger.exception("merged-candle flush failed (%d candles)", len(fixes))
                        # Retry next cycle (in front, keeping order) instead of
                        # dropping the completed minutes; the upsert is
                        # idempotent and de-duplicates per (symbol, start).
                        merged_buffer[:0] = fixes
                        if len(merged_buffer) > 50_000:  # never grow without bound
                            del merged_buffer[: len(merged_buffer) - 50_000]
                if not candle_buffer:
                    continue
                batch = candle_buffer[:]
                candle_buffer.clear()
                try:
                    await repository.save_candles_bulk(batch)
                except Exception:
                    logger.exception("candle batch flush failed (%d candles)", len(batch))
                    # Re-queue (in front, keeping order) so a DB blip retries next
                    # cycle instead of losing the window. save_candles_bulk is
                    # ON CONFLICT DO NOTHING, so a partial-then-retry can't dup.
                    candle_buffer[:0] = batch

        app.state.tasks.append(asyncio.create_task(flush_candles()))

        # Sector Scope & Stocks: the closing auction's prices, once it is over.
        from app.api.routes.dashboard import show_day_close
        from app.services.day_close import worker as _day_close_worker

        app.state.tasks.append(asyncio.create_task(
            _day_close_worker(app, lambda day, closes: show_day_close(app, day, closes))))

        # ... and the earlier volumes of stocks that have just joined F&O.
        from app.api.routes.dashboard import show_day_volumes
        from app.services.day_volumes import worker as _day_volumes_worker

        app.state.tasks.append(asyncio.create_task(
            _day_volumes_worker(app, lambda day: show_day_volumes(app, day))))

    # Supervised consume loop: a crash in the stream (or a clean end in live
    # mode) must NOT kill this task permanently -- that would leave the app up
    # but serving frozen state forever. Restart with a short delay. Replay is
    # finite, so it exits after one pass instead of looping the recorded day.
    while True:
        try:
            async for candle in source.stream_minute_candles():
                stored = orch.ingest_minute(candle)
                if settings.persistence_enabled and settings.persist_candles:
                    if stored is not None and stored is not candle:
                        merged_buffer.append(stored)   # completes an earlier piece
                    else:
                        candle_buffer.append(candle)
                await chart_manager.push_candle(stored or candle)
        except Exception:
            logger.exception("candle stream crashed")
        if settings.replay_mode:
            break
        logger.warning("candle stream ended; restarting in 5s")
        await asyncio.sleep(5)


def _start_loop_stall_watchdog(loop: asyncio.AbstractEventLoop, threshold: float = 3.0) -> None:
    """Log what the event loop is running whenever it stalls past `threshold`s.

    Render restarts the instance when /api/health misses its 5s timeout, which
    only happens while sync code holds the loop. This names that code in the
    logs (one stack per stall) instead of leaving it to guesswork.
    """
    import sys
    import threading
    import traceback

    loop_thread = threading.get_ident()  # called from the loop's own thread
    last_beat = [_time.monotonic()]

    def _beat() -> None:
        last_beat[0] = _time.monotonic()

    def _watch() -> None:
        reported = False
        while True:
            _time.sleep(1)
            try:
                loop.call_soon_threadsafe(_beat)
            except RuntimeError:  # loop closed on shutdown
                return
            lag = _time.monotonic() - last_beat[0]
            if lag > threshold and not reported:
                frame = sys._current_frames().get(loop_thread)
                stack = "".join(traceback.format_stack(frame)[-15:]) if frame else "<no frame>"
                logger.warning("event loop blocked ~%.1fs; running:\n%s", lag, stack)
                reported = True
            elif lag <= threshold:
                reported = False

    threading.Thread(target=_watch, name="loop-stall-watchdog", daemon=True).start()


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    orch = Orchestrator()
    app.state.orchestrator = orch
    app.state.data_source = _make_data_source(settings)
    app.state.tasks = []

    # Auth needs the DB (users/otp), so the schema is ensured whenever a DB is
    # configured. Retry briefly, then let the app boot even if the DB is still
    # down -- e.g. a cold start landing during provider maintenance. A hard
    # failure here would take the WHOLE service down (health + non-DB routes
    # too); instead we come up and serve non-DB traffic. In prod the tables
    # already exist (create_all is a no-op on an existing schema), so once the
    # DB is reachable again the DB-backed paths work without re-running this;
    # only a brand-new empty DB that was unreachable at boot would need a
    # restart to create tables.
    from app.core.app_settings import load_settings_from_db
    from app.db.session import init_models
    from app.services.market_calendar import HOLIDAYS

    for _attempt in range(3):
        try:
            await init_models()
            await load_settings_from_db()
            break
        except Exception:
            logger.exception("init_models failed (attempt %d/3)", _attempt + 1)
            if _attempt < 2:
                await asyncio.sleep(5)
    else:
        logger.error(
            "DB unreachable at startup -- booting anyway; DB-backed "
            "features resume when the DB is reachable"
        )
    # What is restored and what runs depends on whether today is a trading day.
    if not settings.replay_mode:
        await HOLIDAYS.ready(8)

    # Exact SP: every stock tick carries the exchange's day open/high/low.
    if hasattr(app.state.data_source, "on_day_quote"):
        app.state.data_source.on_day_quote = orch.sp_tracker.on_quote
    if settings.persistence_enabled:
        try:
            from app.core.timeframes import IST as _IST_SP
            from app.db.repository import get_system_setting

            from datetime import datetime as _dt_sp, timedelta as _td_sp

            # Before today's open (or on a weekend / holiday) the board shows the
            # last session, so its exact slots are restored too; otherwise the
            # same day's SP changes to tick-built values after a restart.
            _day = _dt_sp.now(_IST_SP).date()
            for _back in range(6):
                _raw = await get_system_setting(f"sp_slots:{_day.isoformat()}")
                if _raw:
                    logger.info("SP slots restored from DB: %d (%s)",
                                orch.sp_tracker.load(_day, _raw), _day)
                    break
                _day -= _td_sp(days=1)
        except Exception:
            logger.exception("SP slots restore failed (continuing)")
        try:
            from app.db.repository import get_system_setting
            from app.services.sp_official import SLOTS_SETTING

            _n = orch.sp_official.load(await get_system_setting(SLOTS_SETTING))
            logger.info("Official SP candles restored from DB: %d stocks (%s)", _n, orch.sp_official.trade_date)
        except Exception:
            logger.exception("official SP candles restore failed (continuing)")
        try:
            from app.db.persistence import load_breakout_zones

            _n = await load_breakout_zones(orch, session_day())
            if _n:
                logger.info("Breakout zones restored from DB: %d", _n)
        except Exception:
            logger.exception("breakout zones restore failed (continuing)")
        try:
            from app.db.persistence import load_cz_marks

            _n = await load_cz_marks(orch, session_day())
            if _n:
                logger.info("CZ hour marks restored from DB: %d stocks", _n)
        except Exception:
            logger.exception("CZ hour marks restore failed (continuing)")
        # Until _consume_feed has rebuilt today from the DB, the zones are incomplete.
        orch.restoring = True

    # The scheduler runs jobs in a worker THREAD (no event loop there), so the
    # broadcast must be marshalled onto the main loop via call_soon_threadsafe --
    # asyncio.create_task() would raise "no running event loop" from the thread.
    main_loop = asyncio.get_running_loop()
    _start_loop_stall_watchdog(main_loop)

    # Set whenever an engine job finishes; the full-state WS push in
    # _consume_feed waits on it, so a fresh breakout reaches the browser as
    # soon as the scan that found it returns.
    if getattr(app.state, "state_dirty", None) is None:
        app.state.state_dirty = asyncio.Event()
    state_dirty = app.state.state_dirty

    def on_update(event: str):
        payload = {"event": event, "updated_at": str(orch.state.updated_at)}
        try:
            main_loop.call_soon_threadsafe(
                lambda: main_loop.create_task(manager.broadcast(payload))
            )
            # Wake the full-state broadcaster now instead of letting it sleep
            # out its safety tick. Event.set() is not thread-safe on its own,
            # so it goes through the loop like the broadcast above.
            main_loop.call_soon_threadsafe(state_dirty.set)
        except Exception:
            logger.exception("on_update broadcast dispatch failed")

    # Write-behind persistence hook (returns a coroutine the scheduler schedules).
    def on_persist(event: str):
        if not settings.persistence_enabled:
            return None
        from app.db.persistence import persist_for

        return persist_for(event, orch)

    scheduler = build_scheduler(
        orch,
        on_update=on_update,
        on_persist=on_persist,
        loop=main_loop,
        source=app.state.data_source,
    )
    scheduler.start()
    app.state.scheduler = scheduler

    # _consume_feed (loads instruments + rehydrates candles +
    # recomputes the pipeline) is the heavy lifter — ~10-20s on cold start.
    # It must NOT run before yield: that blocks the event loop and the
    # frontend's 60s timeout fires before the server can accept a single
    # request. Start it after yield so the server is live immediately.
    app.state.tasks.append(asyncio.create_task(_consume_feed(app)))

    logger.info(
        "DOGE backend started (replay=%s, persistence=%s)",
        settings.replay_mode,
        settings.persistence_enabled,
    )

    # Startup status report: make it visible in the terminal that Redis + the
    # OI history collector are (or aren't) doing their job, so a misconfig is
    # caught immediately instead of silently serving uncached data.
    from app.db.cache import ping_oi_history_cache

    redis_ok, redis_detail = await ping_oi_history_cache()
    logger.info("[REDIS] %s (REDIS_URL=%s)", redis_detail, settings.redis_url or "<unset>")
    if redis_ok:
        logger.info("[REDIS] OI history cache TTL=%ss | serving all users from Redis", settings.oi_history_cache_ttl)
    logger.info(
        "[OI COLLECTOR] enabled=%s | interval=%ss | persists ALL tradable expiries so history skips the live-fetch fallback",
        settings.oi_collector_enabled,
        settings.oi_collector_interval_seconds,
    )

    # Initialise a counter the health endpoint can serve in O(1)
    # instead of iterating every candle in memory on every request.
    app.state.candles_ingested_count = 0

    try:
        yield
    finally:
        # Close the Angel WebSockets FIRST, bounded to 3s: if Render kills the
        # process before the rest of shutdown finishes, sockets left open keep
        # using the account's 3-socket limit and the next process is refused.
        close_ws = getattr(app.state.data_source, "close_ws", None)
        if close_ws is not None:
            try:
                closed = await asyncio.wait_for(asyncio.to_thread(close_ws), timeout=3)
                logger.info("Shutdown: closed %d Angel WebSocket(s)", closed)
            except Exception:
                logger.exception("Shutdown: closing Angel WebSockets failed")
        scheduler.shutdown(wait=False)
        for t in app.state.tasks:
            t.cancel()
        if app.state.tasks:
            await asyncio.gather(*app.state.tasks, return_exceptions=True)
        await app.state.data_source.close()
        # Close the optional Redis client (no-op when never opened) so uvicorn
        # doesn't complain about a lingering loop handle on shutdown.
        try:
            from app.db.cache import aclose_oi_history_cache

            await aclose_oi_history_cache()
        except Exception:
            logger.exception("Redis cache shutdown failed")
        if settings.persistence_enabled:
            from app.db.session import dispose_engine

            await dispose_engine()
        logger.info("DOGE backend stopped")


from app.core.jsonresponse import ISTJSONResponse  # noqa: E402

# ISTJSONResponse converts every datetime in every response to IST (+05:30) so
# the client always sees Indian Standard Time, never UTC.
app = FastAPI(
    title="DOGE Trading Dashboard API",
    version="0.1.0",
    lifespan=lifespan,
    default_response_class=ISTJSONResponse,
)

# CORS -- required so a browser-based frontend on another origin can call the
# API. Configurable via CORS_ORIGINS (defaults to "*" for development).
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402

# Response cache sits INSIDE GZip (it stores the uncompressed body; GZip
# compresses on the way out) and INSIDE CORS (CORS must stay outermost so
# preflight is handled before anything else). Middleware order = reverse of
# add_middleware order, so register cache first, then GZip, then CORS last.
from app.middleware.cache import ResponseCacheMiddleware  # noqa: E402

app.add_middleware(ResponseCacheMiddleware, ttl_seconds=get_settings().response_cache_ttl)
app.add_middleware(GZipMiddleware, minimum_size=1000)

_cors = get_settings().cors_origin_list
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors,
    allow_origin_regex=get_settings().cors_origin_regex or None,
    allow_credentials="*" not in _cors,  # cannot use credentials with wildcard
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Retry-After"],  # lets the frontend honour 429 cooldowns
)

from fastapi import Depends  # noqa: E402

app.include_router(account_router, prefix="/api", dependencies=[Depends(get_current_user)])
app.include_router(auth_router, prefix="/api")
# All dashboard DATA endpoints require a valid access token -- attaching the
# dependency at include time gates every route in the router at once (no
# per-endpoint edits, and a new route can't accidentally ship unprotected).
app.include_router(dashboard_router, prefix="/api", dependencies=[Depends(get_current_user)])
# OI lives in its own package (app/api/routes/oi/). Paths are absolute inside
# those modules, so no prefix here.
app.include_router(oi_router, dependencies=[Depends(get_current_user)])
app.include_router(mpi_router, prefix="/api", dependencies=[Depends(get_current_user)])
app.include_router(dmpe_router, dependencies=[Depends(get_current_user)])
app.include_router(sectorial_oi_router, dependencies=[Depends(get_current_user)])
app.include_router(stock_oi_analytics_router, dependencies=[Depends(get_current_user)])
app.include_router(journal_router, prefix="/api")
app.include_router(signals_router)  # auth handled per-route inside signals.py
app.include_router(watchlist_router)  # auth handled per-route inside watchlist.py
app.include_router(chat_router)  # auth handled per-route inside chat.py
app.include_router(trade_sharing_router)  # auth + membership checked per-route
app.include_router(news_router)  # auth handled per-route inside news.py
# Static files (locally downloaded logos etc.)
import os as _os  # noqa: E402

_static_dir = _os.path.join(_os.path.dirname(__file__), "static")
app.mount("/static", StaticFiles(directory=_static_dir), name="static")


@app.get("/api/version")
async def version():
    """Deploy marker -- confirms which build is actually running.

    `commit` comes from RENDER_GIT_COMMIT (injected by Render at deploy time),
    so one curl definitively answers "which code is live?" -- a hardcoded label
    can't (it only changes when someone remembers to bump it).
    """
    import os
    from app.core.config import get_settings

    return {
        "build": "equity-prices-cz-closed-hours-v7",
        "commit": os.environ.get("RENDER_GIT_COMMIT", "unknown")[:12],
        "price_source": "futures" if get_settings().use_futures_prices else "equity",
        "auth": "purpose-scoped-otp-v2",
    }


@app.api_route("/api/health", methods=["GET", "HEAD"])
async def health():
    orch: Orchestrator = app.state.orchestrator
    # Cached counter: _bg_boot updates this after rehydration so
    # the health endpoint stays O(1) — no full-candle-book iteration.
    return {
        "status": "ok",
        "instruments": len(orch.instruments),
        "direction": orch.state.market_direction.value,
        "sp_finalized": orch.state.sp_finalized,
        "updated_at": orch.state.updated_at,
        "oi": getattr(app.state, "oi_status", {"note": "replay mode / no OI"}),
        "oi_stocks": len(orch.state.stock_oi),
        "candles_ingested": getattr(app.state, "candles_ingested_count", 0),
        "stocks_with_price": sum(1 for p in orch.last_prices.values() if p > 0),
    }


async def _fetch_market_status_from_nse():
    """
    Fetch live market status from NSE APIs with proper session handling.
    Returns dict with status data or None on failure.
    """
    from datetime import datetime, time
    from zoneinfo import ZoneInfo
    import httpx

    IST = ZoneInfo("Asia/Kolkata")
    now = datetime.now(IST)
    today_str = now.date().isoformat()

    MARKET_OPEN = time(9, 15)
    MARKET_CLOSE = time(15, 30)

    live_status = None

    # NSE session priming + content-encoding handling live in nse_client, so
    # market status and the News-page calendars share one hardened client.
    from app.services import market_calendar, nse_client

    # 1. Holiday name (if today is a holiday), from the list the News page keeps.
    # It is saved in the database and has a second source, so a holiday is also
    # known while NSE refuses our server (asking NSE here showed "open" on those days).
    await market_calendar.HOLIDAYS.ready()
    holiday_name = market_calendar.closed_days().get(today_str)

    # 2. Live market status
    try:
        data = await nse_client.fetch_json("/api/marketStatus")
        if isinstance(data, dict):
            for market in data.get("marketState", []):
                if market.get("market") in ["Capital Market", "Equity", "F&O", "Equity Derivatives"]:
                    status = (market.get("marketStatus") or "").strip().lower()
                    if status in ["open", "close", "closed", "pre-open", "pre_open", "preopen"]:
                        live_status = "PRE_OPEN" if "pre" in status else status.upper()
                        break
        else:
            logger.warning("NSE marketStatus unavailable")
    except Exception as e:
        logger.warning(f"NSE marketStatus error: {e}")

    if live_status is None and holiday_name is None:
        # NSE completely blocked - fall back to local schedule calculation
        logger.info("NSE API blocked/unreachable, falling back to local schedule calculation")
        return _calculate_local_market_status(now, IST, MARKET_OPEN, MARKET_CLOSE)

    if live_status == "OPEN":
        next_close = datetime.combine(now.date(), MARKET_CLOSE, tzinfo=IST)
        return {
            "status": "open",
            "source": "nse_api",
            "is_trading_day": True,
            "next_change": next_close.isoformat(),
            "message": "Market open (NSE: OPEN)",
            "holiday_name": None,
        }

    if live_status == "PRE_OPEN":
        next_open = datetime.combine(now.date(), MARKET_OPEN, tzinfo=IST)
        return {
            "status": "pre-open",
            "source": "nse_api",
            "is_trading_day": True,
            "next_change": next_open.isoformat(),
            "message": "Pre-open session (NSE: PRE_OPEN)",
            "holiday_name": None,
        }

    if holiday_name:
        next_open = _next_trading_day_open(now, None, MARKET_OPEN, IST)
        return {
            "status": "closed",
            "source": "nse_api" if live_status else "fallback_schedule",
            "is_trading_day": False,
            "next_change": next_open.isoformat() if next_open else None,
            "message": f"Market holiday: {holiday_name}",
            "holiday_name": holiday_name,
        }

    if now.weekday() >= 5:
        next_open = _next_trading_day_open(now, None, MARKET_OPEN, IST)
        return {
            "status": "closed",
            "source": "nse_api",
            "is_trading_day": False,
            "next_change": next_open.isoformat() if next_open else None,
            "message": "Weekend - market closed (NSE: CLOSED)",
            "holiday_name": None,
        }

    current_time = now.time()
    if current_time < MARKET_OPEN:
        next_open = datetime.combine(now.date(), MARKET_OPEN, tzinfo=IST)
        return {
            "status": "pre-open",
            "source": "nse_api",
            "is_trading_day": True,
            "next_change": next_open.isoformat(),
            "message": "Pre-open session (before 09:15 IST)",
            "holiday_name": None,
        }
    else:
        next_open = _next_trading_day_open(now, None, MARKET_OPEN, IST)
        return {
            "status": "post-close",
            "source": "nse_api",
            "is_trading_day": True,
            "next_change": next_open.isoformat() if next_open else None,
            "message": "Market closed (post-market, NSE: CLOSED)",
            "holiday_name": None,
        }


@app.api_route("/api/market-status", methods=["GET", "HEAD"])
async def market_status():
    """
    Public market status endpoint - no auth required.
    Uses in-memory cache with adaptive TTL based on next_change timestamp.
    """
    import time as _time
    global _market_status_cache
    now_ts = _time.time()

    # Return cached data if still valid
    if _market_status_cache["data"] and now_ts < _market_status_cache["expires_at"]:
        cached = _market_status_cache["data"].copy()
        cached["source"] = cached.get("source", "nse_api") + "_cached"
        return cached

    # Cache miss or expired - fetch fresh from NSE
    fresh_data = await _fetch_market_status_from_nse()

    # The fallback logic is now handled inside _fetch_market_status_from_nse()
    # when NSE is blocked, it returns local schedule calculation with source="fallback_schedule"

    if fresh_data is None:
        # NSE APIs failed - return error but don't cache the failure
        return {
            "status": "unknown",
            "source": "nse_api_failed",
            "is_trading_day": None,
            "next_change": None,
            "message": "Unable to fetch market status from NSE",
            "holiday_name": None,
        }

    # The holiday dates go along, so the pages' own clocks know them too.
    from app.services.market_calendar import closed_days
    fresh_data["holidays"] = list(closed_days())

    # Calculate adaptive TTL from next_change timestamp
    next_change_str = fresh_data.get("next_change")
    if next_change_str:
        try:
            from datetime import datetime
            from zoneinfo import ZoneInfo
            IST = ZoneInfo("Asia/Kolkata")
            next_change = datetime.fromisoformat(next_change_str.replace('Z', '+00:00'))
            now_ist = datetime.now(IST)
            # TTL = time until next_change, clamped to [30s, 5min]
            ttl_seconds = max(30, min(300, (next_change - now_ist).total_seconds()))
        except Exception:
            # Fallback: 30s during market hours, 5min outside
            from app.core.timeframes import IST as IST_TF
            from datetime import time as dt_time
            now_ist = datetime.now(IST_TF)
            MARKET_OPEN = dt_time(9, 15)
            MARKET_CLOSE = dt_time(15, 30)
            is_open = MARKET_OPEN <= now_ist.time() < MARKET_CLOSE and now_ist.weekday() < 5
            ttl_seconds = 30 if is_open else 300
    else:
        # No next_change - default to 30s
        ttl_seconds = 30

    _market_status_cache["data"] = fresh_data
    _market_status_cache["expires_at"] = now_ts + ttl_seconds

    return fresh_data


def _next_trading_day_open(now: datetime, holiday_name: str | None, open_time: time, IST) -> datetime | None:
    """Find next trading day 09:15 - the next weekday that is not a listed holiday."""
    from datetime import timedelta, datetime as dt_datetime
    from app.services.market_calendar import closed_days
    shut = closed_days()
    next_day = now.date() + timedelta(days=1)
    for _ in range(14):
        if next_day.weekday() < 5 and next_day.isoformat() not in shut:
            return dt_datetime.combine(next_day, open_time, tzinfo=IST)
        next_day += timedelta(days=1)
    return None


def _calculate_local_market_status(now: datetime, IST, MARKET_OPEN: time, MARKET_CLOSE: time) -> dict:
    """
    Calculate market status based on local schedule (IST timezone).
    Used as fallback when NSE APIs are blocked/unreachable.
    """
    from datetime import datetime as dt_datetime
    current_time = now.time()
    weekday = now.weekday()  # 0=Monday, 5=Saturday, 6=Sunday

    # Weekend check
    if weekday >= 5:
        next_open = _next_trading_day_open(now, None, MARKET_OPEN, IST)
        return {
            "status": "closed",
            "source": "fallback_schedule",
            "is_trading_day": False,
            "next_change": next_open.isoformat() if next_open else None,
            "message": "Weekend - market closed (local schedule)",
            "holiday_name": None,
        }

    # Pre-open session (before 09:15)
    if current_time < MARKET_OPEN:
        next_open = dt_datetime.combine(now.date(), MARKET_OPEN, tzinfo=IST)
        return {
            "status": "pre-open",
            "source": "fallback_schedule",
            "is_trading_day": True,
            "next_change": next_open.isoformat(),
            "message": "Pre-open session (before 09:15 IST, local schedule)",
            "holiday_name": None,
        }

    # Market open (09:15 - 15:30)
    if MARKET_OPEN <= current_time < MARKET_CLOSE:
        next_close = dt_datetime.combine(now.date(), MARKET_CLOSE, tzinfo=IST)
        return {
            "status": "open",
            "source": "fallback_schedule",
            "is_trading_day": True,
            "next_change": next_close.isoformat(),
            "message": "Market open (local schedule)",
            "holiday_name": None,
        }

    # Post-close (after 15:30)
    next_open = _next_trading_day_open(now, None, MARKET_OPEN, IST)
    return {
        "status": "post-close",
        "source": "fallback_schedule",
        "is_trading_day": True,
        "next_change": next_open.isoformat() if next_open else None,
        "message": "Market closed (post-market, local schedule)",
        "holiday_name": None,
    }


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await manager.connect(ws)
    try:
        while True:
            await ws.receive_text()  # keepalive; we only push
    except WebSocketDisconnect:
        await manager.disconnect(ws)


@app.websocket("/ws/chart")
async def ws_chart_endpoint(ws: WebSocket):
    """Per-symbol live candle feed (see app/api/chart_ws.py for the protocol)."""
    import json

    from app.api.chart_ws import chart_manager

    await chart_manager.connect(ws)
    try:
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except Exception:
                continue  # ignore malformed frames
            if not isinstance(msg, dict):
                continue
            action = msg.get("action")
            symbols = msg.get("symbols") or []
            if isinstance(symbols, str):
                symbols = [symbols]
            if not isinstance(symbols, list):
                continue
            symbols = [s.strip().upper() for s in symbols if isinstance(s, str) and s and s.strip()]
            if action == "subscribe":
                await chart_manager.subscribe(ws, symbols)
            elif action == "unsubscribe":
                await chart_manager.unsubscribe(ws, symbols)
    except WebSocketDisconnect:
        await chart_manager.disconnect(ws)
