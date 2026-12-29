"""APScheduler wiring -- fires the engine at the documented IST moments.

Schedule (all IST, weekdays):
  09:20  -> SP 5M rank SET (initial, locked)
  09:25  -> SP 10M (observe; rank unchanged)
  09:30  -> SP 15M (observe)
  09:45  -> SP 30M (observe)
  10:15  -> SP 1H FINAL rank
  10:15-15:59 (every 15s)    -> Breakout Filter scan
  10:15-11:16 (every 5s)     -> quick Breakout scan, pushes only a new break
  11:00-15:59 (every 15s)    -> Consolidation Zone scan (:10 :25 :40 :55), and quick
                                looks at :13 :17 :21 :33 that push only a change
  10:08-15:08 (hourly, :08)  -> pre-sweep: books+DB broker-exact before :15 calcs (6 min)
  09:25-15:30 (every 2 min)  -> high/low differ-detector: targeted repairs
  15:35  -> post-close reconcile: overwrite today's candles from getCandleData
  16:00  -> EOD: OI baseline snapshot + candle TTL cleanup

Sector Scope is refreshed every 30s during the session (it drives direction
and the SP bullish/bearish inversion).
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

import asyncio

from app.core.timeframes import CZ_START, IST, is_trading_day
from app.engine.orchestrator import Orchestrator

logger = logging.getLogger(__name__)


def build_scheduler(
    orch: Orchestrator,
    on_update: Callable[[str], None] | None = None,
    on_persist: Callable[[str], "object"] | None = None,
    loop: "asyncio.AbstractEventLoop | None" = None,
    source: "object | None" = None,
) -> AsyncIOScheduler:
    """Create (but do not start) the scheduler bound to an orchestrator.

    `on_update(event)`  -- sync hook for WebSocket broadcast after each job.
    `on_persist(event)` -- async coroutine-returning hook for DB write-behind.
    `loop` -- the MAIN event loop; jobs run in a worker thread with no loop, so
              coroutines must be marshalled back onto it via call_soon_threadsafe
              (asyncio.get_running_loop() inside a job raises "no running loop").
    `source` -- the live data source (AngelOneDataSource); enables the 15:35
              post-close candle reconcile. None/replay -> job is a no-op.
    """
    scheduler = AsyncIOScheduler(timezone=IST)

    def job(name: str, fn: Callable[[], None]):
        def wrapped():
            if not is_trading_day(datetime.now(IST).date()):
                return      # a holiday: the last session stays as it ended
            try:
                fn()
                logger.info("scheduler: ran %s", name)
                if on_update:
                    on_update(name)
                if on_persist and loop is not None:
                    coro = on_persist(name)
                    if coro is not None:
                        loop.call_soon_threadsafe(lambda: loop.create_task(coro))
            except Exception:
                logger.exception("scheduler job %s failed", name)
        return wrapped

    def cron(**kw) -> CronTrigger:
        return CronTrigger(day_of_week="mon-fri", timezone=IST, **kw)

    # Sector Scope: keep direction fresh through the session.
    scheduler.add_job(
        job("sector_scope", orch.run_sector_scope),
        CronTrigger(day_of_week="mon-fri", hour="9-15", second="*/30", timezone=IST),
        id="sector_scope",
    )

    # SP snapshots.
    scheduler.add_job(job("sp_5m", lambda: orch.run_sp(finalized=False)),
                      cron(hour=9, minute=20), id="sp_5m")
    scheduler.add_job(job("sp_10m", lambda: orch.run_sp(finalized=False)),
                      cron(hour=9, minute=25), id="sp_10m")
    scheduler.add_job(job("sp_15m", lambda: orch.run_sp(finalized=False)),
                      cron(hour=9, minute=30), id="sp_15m")
    scheduler.add_job(job("sp_30m", lambda: orch.run_sp(finalized=False)),
                      cron(hour=9, minute=45), id="sp_30m")
    scheduler.add_job(job("sp_1h_final", lambda: orch.run_sp(finalized=True)),
                      cron(hour=10, minute=15), id="sp_1h_final")

    # SP reconcile: 1 minute after each snapshot, re-fetch getCandleData up to the
    # snapshot close, inject broker-exact candles, re-run SP, and overwrite
    # sp_ranking. The fetch is incremental (hwm → snapshot close): earlier minutes
    # were already made exact by the prior reconcile, so each pull re-downloads
    # only the new slice, never the whole 09:15→close window again.
    #
    # Why: WS tick aggregation can produce different H/L/close at minute
    # boundaries vs Angel's official OHLC. The pre-sweep at 10:08 fixes the 1H
    # books, but snapshots at 9:20-9:45 have no repair before they run. Each
    # reconcile takes ~90s (210 symbols × 0.45s pace) and serialises behind
    # sweep_lock so it never conflicts with the hl-detector or pre-sweep.
    # Each SP reconcile must finish before the next snapshot needs the lock: on
    # 2026-12-09 the 09:21 reconcile ran 77 min under REST throttling (210
    # symbols, up to ~30s of budget wait each) and every later reconcile queued
    # behind it, so no SP was ever repaired. Past the deadline the fetch is
    # cancelled; minutes already pulled stay in the books and SP is re-run with
    # them (a partial repair beats none). The 1H one gets a longer window.
    SP_RECONCILE_BUDGET_S = {False: 4 * 60, True: 15 * 60}

    async def _sp_reconcile(sp_end_h: int, sp_end_m: int, finalized: bool) -> None:
        if source is None or not hasattr(source, "fetch_historical_candles"):
            return
        now = _now_in_session()
        if now is None:
            return
        to  = now.replace(hour=sp_end_h, minute=sp_end_m, second=0, microsecond=0)
        frm = _incr_from(now, to)
        # Snapshot finalization state BEFORE the slow fetch so we can detect
        # if sp_1h_final fired while we were waiting (rare but possible under
        # heavy rate-limit backoffs). Writing FINAL phase with incomplete books
        # would corrupt the FINAL SP rank; bail instead.
        finalized_before = orch.state.sp_finalized

        collected: list = []
        async with sweep_lock:
            if frm is not None:  # None -> books already exact through the close
                failed = getattr(source, "failed_candle_fetches", None)
                failed_before = len(failed) if failed is not None else 0
                complete = False
                try:
                    await asyncio.wait_for(
                        source.fetch_historical_candles(
                            frm, to, on_candles=_repair_sink(collected), pace=0.45),
                        timeout=SP_RECONCILE_BUDGET_S[finalized],
                    )
                    # failed_candle_fetches only grows during the pass unless the
                    # recovery worker drained it meanwhile -- then we can't tell,
                    # so treat the pass as incomplete (safe: next job re-fetches).
                    complete = failed is None or len(failed) == failed_before
                except asyncio.TimeoutError:
                    logger.warning(
                        "sp_reconcile: %ds budget used up (09:15-%02d:%02d); "
                        "re-running SP with the %d candles fetched so far",
                        SP_RECONCILE_BUDGET_S[finalized], sp_end_h, sp_end_m, len(collected))
                except Exception:
                    logger.exception("sp_reconcile failed (%s-%02d:%02d)",
                                     frm.strftime("%H:%M"), sp_end_h, sp_end_m)
                    if not collected:
                        return
                try:
                    await _save_chunked(collected)
                except Exception:
                    logger.exception("sp_reconcile: saving repaired candles failed")
                # Only a complete pass may move the high-water mark: symbols that
                # were skipped or cut off must be re-fetched by the next job.
                if complete:
                    _advance_hwm(now, to)

        if orch.state.sp_finalized != finalized_before:
            logger.warning(
                "sp_reconcile: finalization changed during fetch — skipping re-run "
                "to avoid overwriting FINAL SP (09:15-%02d:%02d)", sp_end_h, sp_end_m)
            return

        # Engine runs in a thread (as the sync cron jobs already do) so the event
        # loop keeps answering /api/health on Render's 0.1 CPU.
        await asyncio.to_thread(orch.run_sp, finalized)
        logger.info("sp_reconcile: re-ran SP from broker candles (09:15-%02d:%02d)", sp_end_h, sp_end_m)
        if on_update:
            on_update("sp_reconcile")
        from app.db.persistence import repersist_sp
        await repersist_sp(orch)

    # Fire 1 minute after each SP snapshot so the WS-based value is stored
    # first; the reconcile then overwrites it with broker-exact data.
    # AsyncIOScheduler accepts async coroutines directly (same as _pre_sweep).
    async def _sp_5m_reconcile():  await _sp_reconcile(9,  20, False)
    async def _sp_10m_reconcile(): await _sp_reconcile(9,  25, False)
    async def _sp_15m_reconcile(): await _sp_reconcile(9,  30, False)
    async def _sp_30m_reconcile(): await _sp_reconcile(9,  45, False)
    async def _sp_1h_reconcile():  await _sp_reconcile(10, 15, True)

    # Exact-SP slots (exchange day OHLC per 5M close) -> DB every minute of the
    # first hour, so a restart inside it keeps the closed slots exact.
    async def _save_sp_slots():
        from app.core.config import get_settings
        if not get_settings().persistence_enabled:
            return
        day, raw = orch.sp_tracker.dump()
        if day is None or raw is None:
            return
        try:
            from app.db.repository import set_system_setting
            await set_system_setting(f"sp_slots:{day.isoformat()}", raw)
        except Exception:
            logger.exception("saving SP slots failed")

    scheduler.add_job(_save_sp_slots, cron(hour=9, minute="16-59"), id="sp_slots_save_9", misfire_grace_time=50)
    scheduler.add_job(_save_sp_slots, cron(hour=10, minute="0-20"), id="sp_slots_save_10", misfire_grace_time=50)

    scheduler.add_job(_sp_5m_reconcile,  cron(hour=9,  minute=21), id="sp_5m_reconcile",  misfire_grace_time=120)
    scheduler.add_job(_sp_10m_reconcile, cron(hour=9,  minute=26), id="sp_10m_reconcile", misfire_grace_time=120)
    scheduler.add_job(_sp_15m_reconcile, cron(hour=9,  minute=31), id="sp_15m_reconcile", misfire_grace_time=120)
    scheduler.add_job(_sp_30m_reconcile, cron(hour=9,  minute=46), id="sp_30m_reconcile", misfire_grace_time=120)
    # 1H FINAL: pre-sweep at 10:08 covers 9:15-10:08; this reconcile closes
    # the remaining 10:08-10:15 gap that the pre-sweep can't reach in time.
    scheduler.add_job(_sp_1h_reconcile,  cron(hour=10, minute=16), id="sp_1h_reconcile",  misfire_grace_time=120)

    # --- SP Structure: every stock's first hour, guaranteed -------------------
    # Every value on the SP Structure board is the SP of ONE candle running
    # 09:15 -> a 5M close, so a stock with no 09:15-10:15 candles has literally
    # nothing to show and the board renders a dot.
    #
    # Those candles normally come from live ticks, but the process is not always
    # up for the whole first hour -- Render spin-down, a redeploy, a crash. The
    # reconciles above are fixed-time cron jobs, so a process that was DOWN at
    # 09:21/09:26/09:31/09:46/10:16 never runs them and never catches up: on
    # 2026-12-18 the backend booted at 10:25 and the board stayed blank for most
    # of the universe for the rest of the session.
    #
    # getCandleData still serves that window hours later, so this job re-pulls
    # exactly 09:15 -> min(now, 10:15) for the stocks still missing it and keeps
    # going until the universe is complete. Deliberately narrow:
    #   * only the symbols whose board row is actually incomplete,
    #   * only the first-hour window (a small payload per call, not hwm->now),
    #   * capped attempts per symbol, so a stock Angel has no data for cannot
    #     spin forever,
    #   * no calls at all on a healthy day, because every row is already full.
    SP_FH_MAX_ATTEMPTS = 6
    # Turns at sweep_lock are scarce while the REST budget is throttled, so a
    # pass that wins one should make real progress: ~200 symbols at this pace
    # plus rate-limit backoff does not fit in a couple of minutes. Still
    # bounded, and still incremental -- symbols already filled drop off the
    # next pass's list.
    SP_FH_BUDGET_S = 6 * 60
    # asyncio.Lock is FIFO, so waiting here simply means "take the next turn".
    # Just under the 3-minute cadence: long enough to outlast one hl-detector
    # repair (every 2 minutes, slow under throttling), short enough that a pass
    # never queues behind a second one.
    SP_FH_LOCK_WAIT_S = 165
    SP_FH_CLOSE = (10, 15)
    sp_fh: dict = {"date": None, "settled": set(), "attempts": {},
                   "closed_reset": False, "reported": None}

    def _sp_fh_scan(now, upto) -> tuple[list[str], int]:
        """(symbols worth re-fetching, how many rows are incomplete in total).

        A row is complete when every slot closed by `upto` carries a candle --
        the board's own definition, via `slots_complete`, including the
        carry-forward that fills a 5M slot an illiquid stock did not trade in.
        The two numbers differ once a symbol has used up its retry budget: the
        count still reports it as incomplete so the log stays honest, while the
        fetch list stops chasing it.

        Pure read: settling a symbol is the caller's decision, because a row
        that is complete through 09:40 is not yet complete through 10:15.
        """
        from app.engine.sp_live import slots_complete

        if sp_fh["date"] != now.date():
            sp_fh.update(date=now.date(), settled=set(), attempts={},
                         closed_reset=False, reported=None)
        today = now.date()
        out, incomplete = [], 0
        for inst in orch.instruments:
            sym = inst.symbol
            if sym in sp_fh["settled"]:
                continue
            if slots_complete(orch.resolved_slots(sym, upto), today):
                continue
            incomplete += 1
            if sp_fh["attempts"].get(sym, 0) < SP_FH_MAX_ATTEMPTS:
                out.append(sym)
        return out, incomplete

    def _sp_fh_report(incomplete: int, total: int, upto) -> None:
        """Log the board's coverage, but only when it has actually moved.

        Without this the job is silent exactly when the operator most wants to
        know where it got to -- a pass that finds nothing to do looks identical
        to a pass that never ran.
        """
        if sp_fh["reported"] == incomplete:
            return
        sp_fh["reported"] = incomplete
        if incomplete:
            logger.info("sp first-hour: %d/%d rows complete through %s",
                        total - incomplete, total, upto.strftime("%H:%M"))
        else:
            logger.info("sp first-hour: all %d rows complete through %s",
                        total, upto.strftime("%H:%M"))

    async def _sp_first_hour_repair():
        if source is None or not hasattr(source, "fetch_historical_candles"):
            return
        now = _now_in_session()
        if now is None:
            return
        frm = now.replace(hour=9, minute=15, second=0, microsecond=0)
        full = now.replace(hour=SP_FH_CLOSE[0], minute=SP_FH_CLOSE[1], second=0, microsecond=0)
        to = min(now, full)
        if (to - frm).total_seconds() < 300:
            return  # not even the 09:20 slot has closed; nothing to repair yet
        if to >= full and not sp_fh["closed_reset"]:
            # The first hour has now CLOSED, so this is the decisive window.
            # Give every symbol a fresh retry budget: attempts spent while the
            # hour was still forming must not leave a stock permanently
            # unrepairable just because the rate limiter was busy at 09:40.
            sp_fh["attempts"] = {}
            sp_fh["closed_reset"] = True
        # Scanning the books is a pure in-memory read, so it runs BEFORE the
        # sweep lock: coverage gets reported on every pass even when the lock
        # is busy, which is what makes the board's state visible in the logs.
        # Off the event loop, though -- it walks ~200 books.
        total = len(orch.instruments)
        missing, incomplete = await asyncio.to_thread(_sp_fh_scan, now, to)
        _sp_fh_report(incomplete, total, to)
        if not missing:
            return

        # Only the FETCH needs the lock. Wait for it rather than skipping: the
        # hl-detector runs every 2 minutes and under REST throttling a single
        # run can hold the lock for most of that, so a pass that gave up the
        # moment it found the lock busy would almost never get a turn.
        try:
            await asyncio.wait_for(sweep_lock.acquire(), timeout=SP_FH_LOCK_WAIT_S)
        except asyncio.TimeoutError:
            logger.info("sp first-hour repair: sweep busy, retrying in 3 min "
                        "(%d rows still incomplete)", incomplete)
            return

        collected: list = []
        try:
            for sym in missing:
                sp_fh["attempts"][sym] = sp_fh["attempts"].get(sym, 0) + 1
            try:
                await asyncio.wait_for(
                    source.fetch_historical_candles(
                        frm, to, symbols=missing,
                        on_candles=_repair_sink(collected), pace=0.15),
                    timeout=SP_FH_BUDGET_S,
                )
            except asyncio.TimeoutError:
                logger.warning(
                    "sp first-hour repair: %ds budget used up; keeping the %d "
                    "candles fetched so far", SP_FH_BUDGET_S, len(collected))
            except Exception:
                logger.exception("sp first-hour repair failed")
            if collected:
                try:
                    await _save_chunked(collected)
                except Exception:
                    logger.exception("sp first-hour repair: saving candles failed")
        finally:
            sweep_lock.release()
        if not collected:
            return

        # Settle only against the CLOSED first hour. A symbol the broker has
        # answered for whose row still has a hole had no trade in that 5M slot
        # -- that is the exchange's own answer, and no re-fetch changes it, so
        # retire it instead of burning the retry budget on it every pass.
        answered = {c.symbol for c in collected}
        still, incomplete = await asyncio.to_thread(_sp_fh_scan, now, to)
        if to >= full:
            sp_fh["settled"].update(answered)
        logger.info(
            "sp first-hour repair: %d candles for %d symbols (09:15-%s); "
            "%d answered by the broker, %d left to retry",
            len(collected), len(missing), to.strftime("%H:%M"),
            len(answered), len(set(still) - answered))
        sp_fh["reported"] = None          # the counts moved; let the next pass say so
        _sp_fh_report(incomplete, total, to)
        # Recompute SP off the repaired books so the ranks and the board agree.
        # Phase follows the clock exactly as the reconciles do: before 10:15 the
        # rank is still INITIAL, after it the 1H rank is FINAL -- and a FINAL
        # rank computed from a complete first hour is the correct one.
        from app.core.timeframes import SP_SNAPSHOTS, Timeframe
        await asyncio.to_thread(
            orch.run_sp, now.time() >= SP_SNAPSHOTS[Timeframe.H1])
        from app.db.persistence import repersist_sp
        await repersist_sp(orch)
        if on_update:
            on_update("sp_first_hour_repair")

    # Every 3 minutes through the session: the first pass lands ~3 min after a
    # mid-session boot and later passes mop up whatever the rate limiter
    # skipped. It no-ops (zero API calls) as soon as every row is complete.
    scheduler.add_job(
        _sp_first_hour_repair,
        CronTrigger(day_of_week="mon-fri", hour="9-15", minute="*/3", timezone=IST),
        id="sp_first_hour_repair",
        misfire_grace_time=60,
        max_instances=1,
        coalesce=True,
    )

    # SP Structure: every stock's official first-hour candles, locked for the day.
    # Forty seconds past the minute, when the minute that just ended is published.
    # Once all are locked a look costs one pass over a dictionary.
    if hasattr(source, "fetch_historical_candles"):
        from app.core.config import get_settings
        from app.services.sp_official import OfficialCandles

        scheduler.add_job(
            OfficialCandles(orch, get_settings().persistence_enabled, on_update).step,
            CronTrigger(second=40, timezone=IST),
            id="sp_official",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=15,
        )

    # Breakout Filter: scan every 15s from 10:15 to session close. A break can
    # print any time after the 1H zone forms, so the scan must keep running all
    # day, not stop at 11:00.
    #
    # Why 15s and not once a minute: a 1-minute candle closes on the minute but
    # reaches the book a second or two later, so a once-a-minute scan that fired
    # at :00 only saw that close at the NEXT minute -- the board showed a break
    # up to ~60s after it happened. At 15s the worst case is ~15s. The scan is
    # memoised per book revision (see build_breakout_filter), so the three extra
    # passes a minute only touch symbols that actually printed a new candle.
    scheduler.add_job(
        job("breakout_filter", orch.run_breakout_filter),
        CronTrigger(
            day_of_week="mon-fri", hour=10, minute="15-59", second="0,15,30,45", timezone=IST
        ),
        id="breakout_10",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=10,
    )
    scheduler.add_job(
        job("breakout_filter", orch.run_breakout_filter),
        CronTrigger(
            day_of_week="mon-fri", hour="11-15", minute="*", second="0,15,30,45", timezone=IST
        ),
        id="breakout_rest",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=10,
    )

    # Quick breakout scan, every 5s while the Sector Scope panel's window
    # (10:15-11:15) is open: between two regular scans, look again and push only
    # if a break appeared. A quiet pass costs a dictionary lookup per stock and
    # sends and writes nothing.
    def _breakout_quick():
        try:
            if not orch.run_breakout_quick():
                return
        except Exception:
            logger.exception("scheduler job breakout_quick failed")
            return
        if on_update:
            on_update("breakout_filter")
        if on_persist and loop is not None:
            coro = on_persist("breakout_filter")
            if coro is not None:
                loop.call_soon_threadsafe(lambda: loop.create_task(coro))

    for _bq_id, _bq_hour, _bq_minute in (("breakout_quick_10", 10, "15-59"), ("breakout_quick_11", 11, "0-16")):
        scheduler.add_job(
            _breakout_quick,
            CronTrigger(day_of_week="mon-fri", hour=_bq_hour, minute=_bq_minute,
                        second="5,10,20,25,35,40,50,55", timezone=IST),
            id=_bq_id,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=4,
        )

    # Consolidation Zone: scan every 15s from 11:15 to session close.
    # ponytail: was */5 — breakouts were silently delayed up to 5 min for every stock.
    #
    # Then it was once a minute, which was still too slow for the same reason
    # the Breakout Filter above runs at 15s: a 1-minute candle closes on the
    # minute but only reaches the book a second or two later, so the scan that
    # fired at :00 did not see that close until the NEXT minute. Prod logs on
    # 2026-12-17 showed the scan itself finishing at :12-:16 past the minute
    # (it re-walked every candle of ~200 books, unmemoised), so a CZ break
    # could print on screen up to ~76s after it actually happened — which is
    # what made zones look like they appeared late or were skipped entirely.
    # run_cz is now memoised per book revision (see Orchestrator._cz_scan_cache),
    # so these four passes a minute only rescan symbols that printed a new or
    # repaired candle: a repeat pass over unchanged books measured 247x cheaper
    # than a cold one.
    #
    # Not on the minute itself: the stored minute is complete some 5-10 s later, so
    # a scan at :00 found nothing new, and it ran together with the breakout,
    # sector, MPI and DMPE jobs -- the moment the 0.1-CPU instance misses health
    # checks. :10 sees the new minute at once.
    scheduler.add_job(
        job("cz", orch.run_cz),
        CronTrigger(
            day_of_week="mon-fri", hour="11-15", minute="*", second="10,25,40,55", timezone=IST
        ),
        id="cz",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=10,
    )

    # A closed minute is complete (its last trade processed) some 10-20 s later, so
    # look again right then: a break reaches the page at :15 instead of :25-:28. Sends
    # and writes nothing unless a zone moved.
    def _cz_quick():
        try:
            orch.run_cz()
            if not orch.cz_changed:
                return
        except Exception:
            logger.exception("scheduler job cz_quick failed")
            return
        if on_update:
            on_update("cz")
        if on_persist and loop is not None:
            coro = on_persist("cz")
            if coro is not None:
                loop.call_soon_threadsafe(lambda: loop.create_task(coro))

    scheduler.add_job(
        _cz_quick,
        CronTrigger(day_of_week="mon-fri", hour="11-15", minute="*", second="13,17,21,33", timezone=IST),
        id="cz_quick",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3,
    )

    # --- live accuracy layers (pre-sweep + high/low differ-detector) ----------
    # Both repair the IN-MEMORY books (what SP/CZ actually read) via
    # ingest_minute -- add_minute replaces same-start candles -- AND upsert the
    # DB with overwrite=True on (symbol, start), so rows are updated in place,
    # never duplicated.

    sweep_lock = asyncio.Lock()      # detector defers to a running sweep
    hl_suspects: set[str] = set()    # debounce state across detector runs
    hl_asked: dict[str, tuple] = {}  # stock -> the exchange's day (high, low) at its last repair
    hl_running = False               # re-entrancy guard for the hl-detector

    # Shared reconcile high-water mark: the instant through which the in-memory
    # books + DB are already broker-exact (filled by a getCandleData sweep, not
    # tick-sampled). The universe reconcile jobs -- the SP reconciles, the hourly
    # pre-sweep, and the post-close pass -- re-fetch only (hwm -> their target]
    # instead of the whole day from 09:15 every time: candles before the hwm were
    # already made exact by an earlier job, and getCandleData never revises a
    # settled minute, so re-downloading them is pure bandwidth waste. Reset to the
    # 09:15 open each new IST day; advanced ONLY after a successful fetch+save, so
    # a failed sweep self-heals (the next job re-fetches the wider gap).
    # NB: this narrows the PAYLOAD per getCandleData call (fewer minutes), not the
    # call COUNT (still one per symbol) -- exactly the bandwidth lever, and it
    # leaves the rate-limit budget and sweep wall-time unchanged.
    reconcile_hwm: dict = {"date": None, "to": None}

    def _incr_from(now, target_to):
        """Start instant for an incremental universe fetch that must leave the
        books broker-exact through target_to. Returns None when they already are
        (caller skips the fetch entirely)."""
        day_open = now.replace(hour=9, minute=15, second=0, microsecond=0)
        if reconcile_hwm["date"] != now.date() or reconcile_hwm["to"] is None:
            return day_open  # new IST day, or never swept -> from the open
        if reconcile_hwm["to"] >= target_to:
            return None      # already broker-exact through the target
        return reconcile_hwm["to"]

    def _advance_hwm(now, target_to):
        cur = reconcile_hwm["to"] if reconcile_hwm["date"] == now.date() else None
        reconcile_hwm["date"] = now.date()
        reconcile_hwm["to"] = max(target_to, cur) if cur else target_to

    def _now_in_session() -> "object | None":
        from datetime import datetime as _dt
        now = _dt.now(IST)
        from app.core.timeframes import MARKET_CLOSE, MARKET_OPEN
        if not is_trading_day(now.date()) or not (MARKET_OPEN <= now.time() <= MARKET_CLOSE):
            return None
        return now

    def _repair_sink(collected: list):
        """Sink for fetch_historical_candles: fix books now, collect for a
        batched persist. Collect (not one save per symbol) because a 210-symbol
        sweep firing 210 concurrent save_candles_bulk calls each grabbed a pooled
        connection and overran the DB pool (5 + 10 overflow) -- the in-memory
        books got repaired but the DB writes partially timed out."""
        def _sink(candles):
            for c in candles:
                orch.ingest_minute(c, source="reconcile")
            collected.extend(candles)
        return _sink

    async def _save_chunked(candles: list) -> None:
        """Persist reconcile candles a chunk at a time -- one connection in
        flight, not one per symbol -- so a full-universe sweep can't exhaust the
        pool. save_candles_bulk upserts any mix of symbols in a single statement."""
        from app.db.repository import save_candles_bulk
        for i in range(0, len(candles), 5000):
            await save_candles_bulk(candles[i:i + 5000], overwrite=True)

    # Hourly pre-sweep (:08): re-fetch the un-reconciled tail (hwm->now) for the
    # whole universe so the :15 hour-close consumers (SP 1H final, breakout zone,
    # CZ bases) compute on broker-exact candles AT their scheduled time. Only the
    # just-closed hour is pulled -- earlier hours were made exact by prior sweeps
    # and are unchanged -- so a 15:08 sweep fetches ~1h of candles, not ~6h.
    # Started at :08 and cut off at :14. The final few minutes of the hour stay
    # WS-built (they haven't closed yet) -- the detector below heals those.
    #
    # The cut-off matters: on 24 Dec 2026 the 10:08 sweep, throttled to ~20 s a
    # stock, held the lock past 11:23. Until then no other repair ran, including
    # the CZ close-call one at 11:16, and its candles were lost in the restart
    # because they are saved at the end. So: a budget, the stocks with the fewest
    # exact minutes first (each sweep gets on where the last one stopped), and
    # the high-water mark moves only when every stock was really fetched.
    PRE_SWEEP_BUDGET_S = 6 * 60         # from the start, waiting for the lock included
    PRE_SWEEP_BATCH = 15

    async def _pre_sweep():
        if source is None or not hasattr(source, "fetch_historical_candles"):
            return
        now = _now_in_session()
        if now is None:
            return
        swept = False
        started = asyncio.get_running_loop().time()
        async with sweep_lock:
            frm = _incr_from(now, now)
            budget = PRE_SWEEP_BUDGET_S - (asyncio.get_running_loop().time() - started)
            if budget < 30:
                logger.info("pre-sweep: skipped, another repair ran until now")
                return
            collected: list = []
            if frm is None:
                swept = True  # books already broker-exact through now
            else:
                failed = getattr(source, "failed_candle_fetches", None)
                failed_before = len(failed) if failed is not None else 0

                def _by_need() -> list[str]:
                    done = {sym: book.exact_count() for sym, book in list(orch.books.items())}
                    return sorted((i.symbol for i in orch.instruments), key=lambda sym: done.get(sym, 0))

                async def _fetch_all():
                    order = await asyncio.to_thread(_by_need)
                    for i in range(0, len(order), PRE_SWEEP_BATCH):
                        await source.fetch_historical_candles(
                            frm, now, symbols=order[i:i + PRE_SWEEP_BATCH],
                            on_candles=_repair_sink(collected), pace=0.45)

                try:
                    complete = False
                    try:
                        await asyncio.wait_for(_fetch_all(), timeout=budget)
                        complete = failed is None or len(failed) == failed_before
                    except asyncio.TimeoutError:
                        pass
                    await _save_chunked(collected)
                    if complete:
                        _advance_hwm(now, now)
                    logger.info("pre-sweep: %d candles of %d stocks reconciled into books+DB "
                                "(from %s)%s", len(collected), len({c.symbol for c in collected}),
                                frm.strftime("%H:%M"), "" if complete else "; the rest next time")
                    swept = bool(collected)
                except Exception:
                    logger.exception("pre-sweep failed")
        if swept and now.time() >= CZ_START:
            await asyncio.to_thread(orch.run_cz)
            logger.info("pre-sweep: re-ran CZ after book repair")
            if on_update:
                on_update("cz")
            if on_persist:
                coro = on_persist("cz")
                if coro is not None:
                    await coro

    # The exchange's F&O list, before the open: a stock on its first F&O day comes
    # in and one that left goes, on every page, without a restart.
    async def _refresh_fno_list():
        if not hasattr(source, "_todays_fno"):  # replay
            return
        before = {(i.symbol, i.sector) for i in orch.instruments}
        try:
            instruments = await source.load_instruments(fresh=True)
        except Exception:
            logger.exception("F&O list refresh failed; keeping the current one")
            return
        if not instruments:
            return
        orch.set_instruments(instruments)
        if {(i.symbol, i.sector) for i in instruments} != before:
            from app.db.persistence import persist_instruments
            await persist_instruments(orch)
            if source._ws_threads_started:
                source.restart_ws()  # subscribe the new stocks

    async def _before_open():
        from app.services import scz_groups
        await _refresh_fno_list()
        await scz_groups.refresh(orch)

    scheduler.add_job(
        _before_open,
        CronTrigger(day_of_week="mon-fri", hour=9, minute=2, timezone=IST),
        id="fno_list_refresh",
        misfire_grace_time=600,
    )

    # Official previous-close option OI (NSE F&O bhavcopy, published ~18:00):
    # the base of every stock / sector "OI change", the same one Sensibull uses.
    # Retried through the evening and once more before the open; idempotent.
    async def _official_prev_close():
        from app.core.config import get_settings as _gs
        if not _gs().persistence_enabled:
            return
        from app.services.nse_bhavcopy import apply_latest_official_baselines
        await apply_latest_official_baselines()

    scheduler.add_job(
        _official_prev_close,
        CronTrigger(day_of_week="mon-fri", hour="18-22", minute=20, timezone=IST),
        id="official_prev_close_evening",
        misfire_grace_time=1800,
    )
    scheduler.add_job(
        _official_prev_close,
        CronTrigger(day_of_week="mon-fri", hour=8, minute="35,55", timezone=IST),
        id="official_prev_close_morning",
        misfire_grace_time=900,
    )

    scheduler.add_job(
        _pre_sweep,
        CronTrigger(day_of_week="mon-fri", hour="10-15", minute=8, timezone=IST),
        id="pre_sweep",
        misfire_grace_time=120,
    )

    # High/low differ-detector (every 2 min): 5 batched FULL-quote calls give the
    # exchange's official day-high/low for all 210 stocks. Any symbol whose book
    # missed an extreme gets a targeted 1-call getCandleData refetch. Debounced
    # over two consecutive runs: a fresh extreme printed in the still-building
    # minute isn't in the book yet and would otherwise false-positive.
    async def _hl_detector():
        nonlocal hl_running
        from datetime import time as _time
        # If the previous invocation's repair is still running (a rare slow run
        # with many rate-limit backoffs), skip this tick outright -- the next
        # one heals the same suspects. This keeps a long repair from overlapping
        # itself and tripping APScheduler's max-instances WARNING.
        if hl_running:
            return
        if source is None or not hasattr(source, "fetch_day_high_low"):
            return
        now = _now_in_session()
        if now is None or now.time() < _time(9, 25):
            return  # books too thin at the open -> every symbol would mismatch
        if sweep_lock.locked():
            return  # a sweep is already repairing everything
        hl_running = True
        try:
            try:
                feed = await source.fetch_day_high_low()
            except Exception:
                logger.exception("hl-detector: quote fetch failed")
                return
            def _compare() -> list[str]:
                mismatched: list[str] = []
                for sym, (hi, lo) in feed.items():
                    book = orch.books.get(sym)
                    hl = book.day_high_low() if book is not None else None
                    if hl is None:
                        continue
                    # Asked already and the day range did not move since: the broker's
                    # candles simply do not contain that price (e.g. a pre-open trade).
                    # Asking again every 2 min kept the same stocks in all ten slots.
                    if (hl[0] < hi - 0.001 or hl[1] > lo + 0.001) and hl_asked.get(sym) != (hi, lo):
                        mismatched.append(sym)
                return mismatched

            # ~210 books: off the event loop, which the health check needs.
            mismatched = await asyncio.to_thread(_compare)
            to_fix = [s for s in mismatched if s in hl_suspects][:10]
            hl_suspects.clear()
            hl_suspects.update(mismatched)

            # CZ zones the broker's candle should settle now (see cz_unconfirmed):
            # a crossed edge without a recorded break would otherwise wait for the
            # hourly sweep, and a break a few paise past the edge could be false
            # until then. Not debounced (unlike hl suspects): one hit is enough.
            # They get at least half of the slots; the cap protects the API budget
            # (the account pool still spaces every call).
            cz_candidates = await asyncio.to_thread(orch.cz_unconfirmed)
            to_fix = list(dict.fromkeys(cz_candidates[:8] + to_fix + cz_candidates[8:]))[:15]
            if not to_fix:
                return
            frm = now.replace(hour=9, minute=15, second=0, microsecond=0)
            fixed = False
            async with sweep_lock:
                collected: list = []
                try:
                    await source.fetch_historical_candles(
                        frm, now, symbols=to_fix, on_candles=_repair_sink(collected),
                        pace=0.3)
                    await _save_chunked(collected)
                    got = {c.symbol for c in collected}
                    hl_asked.update({sym: feed[sym] for sym in to_fix if sym in got and sym in feed})
                    logger.info("hl-detector: repaired %s", to_fix)
                    fixed = True
                except Exception:
                    logger.exception("hl-detector: repair failed for %s", to_fix)
            if fixed and now.time() >= CZ_START:
                await asyncio.to_thread(orch.run_cz)
                logger.info("hl-detector: re-ran CZ after repair of %s", to_fix)
                if on_update:
                    on_update("cz")
                if on_persist:
                    coro = on_persist("cz")
                    if coro is not None:
                        await coro
        finally:
            hl_running = False

    scheduler.add_job(
        _hl_detector,
        CronTrigger(day_of_week="mon-fri", hour="9-15", minute="*/2", timezone=IST),
        id="hl_detector",
        # Overlap is prevented inside _hl_detector by the hl_running flag: a
        # queued tick that fires while a slow repair is still running returns
        # immediately. max_instances=2 gives that guard room to run (so the
        # overlapping tick is admitted and no-ops) instead of APScheduler
        # rejecting it with a "maximum number of running instances reached"
        # WARNING. coalesce collapses any backlog into a single run.
        max_instances=2,
        coalesce=True,
        misfire_grace_time=60,
    )

    # CZ close-call repair (11:16 ... 15:16, and 15:31): a CZ decision is made
    # at each hour close on live-built candles, and only the :08 pre-sweep (up
    # to 53 min later) makes the last minutes of that hour broker-exact. Where a
    # decision hangs on a value within 0.1% of a base edge (an hour low 948.40
    # against a base low 948.00, or a breaking close a few paise past the edge),
    # one missed tick decides between "zone formed" and "new base" -- or a
    # breakout that never happened. Re-fetch just those symbols broker-exact a
    # minute after the close and re-run CZ, so the scanner shows the true
    # decision within ~1-2 minutes. Cheap: a handful of symbols, capped.
    CZ_REPAIR_BATCH = 8
    cz_repair_running = False

    async def _cz_close_call_repair():
        nonlocal cz_repair_running
        if cz_repair_running:
            return
        if source is None or not hasattr(source, "fetch_historical_candles"):
            return
        now = _now_in_session()
        if now is None or now.time() < CZ_START:
            return
        cz_repair_running = True
        try:
            suspects = await asyncio.to_thread(orch.cz_close_calls)
            if not suspects:
                logger.info("cz close-call repair: every zone decision is clear")
                return
            # In small batches: at the throttled 10-20 s a stock, 40 of them take
            # minutes. Each batch goes on the page at once, and the lock is free in
            # between for the other repairs.
            frm = now.replace(hour=9, minute=15, second=0, microsecond=0)
            logger.info("cz close-call repair: %d close call(s): %s", len(suspects), ", ".join(suspects[:40]))
            for i in range(0, len(suspects[:40]), CZ_REPAIR_BATCH):
                batch = suspects[i:min(i + CZ_REPAIR_BATCH, 40)]
                collected: list = []
                async with sweep_lock:
                    try:
                        await source.fetch_historical_candles(
                            frm, now, symbols=batch, on_candles=_repair_sink(collected), pace=0.3)
                        await _save_chunked(collected)
                    except Exception:
                        logger.exception("cz close-call repair failed for %s", batch)
                        continue
                await asyncio.to_thread(orch.run_cz)
                logger.info("cz close-call repair: re-fetched %s", batch)
                if on_update:
                    on_update("cz")
                if on_persist:
                    coro = on_persist("cz")
                    if coro is not None:
                        await coro
        finally:
            cz_repair_running = False

    for _cz_id, _cz_trigger in (
        ("cz_close_call_repair", CronTrigger(
            day_of_week="mon-fri", hour="11-15", minute=16, timezone=IST)),
        ("cz_close_call_repair_close", CronTrigger(
            day_of_week="mon-fri", hour=15, minute=31, timezone=IST)),
    ):
        scheduler.add_job(
            _cz_close_call_repair, _cz_trigger, id=_cz_id,
            max_instances=2, coalesce=True, misfire_grace_time=120,
        )

    # Post-close reconcile (15:35 IST): overwrite today's stored 1-min candles
    # with Angel's authoritative getCandleData OHLCV (equity or futures per
    # USE_FUTURES_PRICES). Live WS candles are tick-sampled and can miss an
    # extreme by a tick; this daily pass makes the stored day EXACTLY match the
    # broker's chart without any manual reconcile.
    async def _post_close_reconcile():
        from app.core.config import get_settings
        if source is None or not hasattr(source, "fetch_historical_candles"):
            return  # replay mode / no live source
        cfg = get_settings()
        if not (cfg.persistence_enabled and cfg.persist_candles):
            return
        from datetime import datetime as _dt

        now = _dt.now(IST)
        if not is_trading_day(now.date()):
            return
        to = now.replace(hour=15, minute=30, second=0, microsecond=0)
        # The 15:08 pre-sweep already made 09:15->15:08 broker-exact; this pass
        # only needs the 15:08->15:30 tail. hwm reflects real exactness, so if any
        # intraday sweep failed, frm falls back earlier and this fills the gap.
        frm = _incr_from(now, to)
        if frm is None:
            logger.info("post-close reconcile: books already broker-exact "
                        "through 15:30; skipped")
            return
        collected: list = []

        def _sink(candles):
            collected.extend(candles)

        async with sweep_lock:
            try:
                total = await source.fetch_historical_candles(frm, to, on_candles=_sink)
                await _save_chunked(collected)
                _advance_hwm(now, to)
                logger.info("post-close reconcile: %d candles overwritten from "
                            "getCandleData (from %s)", total, frm.strftime("%H:%M"))
            except Exception:
                logger.exception("post-close reconcile failed")

    scheduler.add_job(
        _post_close_reconcile,
        CronTrigger(day_of_week="mon-fri", hour=15, minute=35, timezone=IST),
        id="post_close_reconcile",
        misfire_grace_time=3600,
    )

    # MPI + DMPE: recompute every minute during market hours (09:15-15:30).
    scheduler.add_job(
        job("mpi", orch.run_mpi),
        CronTrigger(day_of_week="mon-fri", hour="9-15", minute="*", timezone=IST),
        id="mpi",
        misfire_grace_time=60,
    )
    scheduler.add_job(
        job("dmpe", orch.run_dmpe),
        CronTrigger(day_of_week="mon-fri", hour="9-15", minute="*", timezone=IST),
        id="dmpe",
        misfire_grace_time=60,
    )

    # Daily post-market job (16:00 IST): snapshot today's OI as tomorrow's
    # baseline, then delete 1-minute candles older than the retention window.
    async def _eod():
        from app.core.config import get_settings
        if not get_settings().persistence_enabled:
            return
        from app.db.repository import (
            cleanup_old_candles,
            cleanup_old_index_oi,
            load_stock_option_oi_close_today,
            save_oi_baseline,
            save_stock_option_oi_baseline,
        )
        # Save today's closing OI per stock as the next-day baseline.
        oi_today = {s.symbol: s.oi for s in orch.state.stock_oi if s.oi}
        if oi_today:
            await save_oi_baseline(oi_today)
        # Same for per-stock option-chain Call/Put OI totals (timed OI module).
        stk_oi_close = await load_stock_option_oi_close_today()
        if stk_oi_close:
            await save_stock_option_oi_baseline(stk_oi_close)
        await cleanup_old_candles()
        # Prune index option-chain OI beyond its short trading-day window.
        await cleanup_old_index_oi()

    scheduler.add_job(
        _eod,
        CronTrigger(hour=16, minute=0, timezone=IST),
        id="eod_job",
    )

    # Market-open job (09:20 IST): once the new session starts writing rows,
    # delete the previous day's per-stock OI so only the last trading day is
    # kept. Self-correcting -- if today has no rows yet it's a no-op.
    async def _prune_stock_oi():
        from app.core.config import get_settings
        if not get_settings().persistence_enabled:
            return
        from app.db.repository import cleanup_stock_option_oi, ensure_stock_option_oi_baseline
        # Capture yesterday's per-strike close as the baseline BEFORE its rows go
        # (covers an EOD job missed while the instance was asleep).
        await ensure_stock_option_oi_baseline()
        await cleanup_stock_option_oi()

    scheduler.add_job(
        _prune_stock_oi,
        CronTrigger(hour=9, minute=20, timezone=IST),
        id="stock_oi_prune_job",
        misfire_grace_time=300,
    )

    return scheduler
