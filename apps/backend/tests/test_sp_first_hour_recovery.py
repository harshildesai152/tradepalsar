"""SP Structure board: the first hour must be recoverable after a late boot.

Regression cover for 2026-12-18, when the backend was down for 09:15-10:15,
booted at 10:25 with only the PREVIOUS session rehydrated, and the SP Structure
board stayed blank for most of the universe for the rest of the day.

Three things had to be true for that to happen, and each is pinned here:

1. a book holding yesterday reports yesterday as its `trading_date`, and its
   `hour_candle(0)` is yesterday's -- so any "do we have the first hour?" check
   that skips the date comparison answers YES for a stock that has nothing for
   today (this is what made the backfill retry rounds break out immediately);
2. with the book on yesterday and the tick tracker on today, every slot of the
   board resolves to None -- the blank row the trader saw;
3. once today's 09:15-10:15 one-minute candles are backfilled from the broker,
   every slot resolves, from the BROKER source, and `slots_complete` flips --
   which is the signal the repair job stops on.
"""
from datetime import timedelta

from app.core.timeframes import IST
from app.engine.sp_live import (
    SLOT_COUNT,
    SRC_BROKER,
    SpTracker,
    resolve_slots,
    slots_complete,
)
from tests.conftest import DAY, book_from_minutes, minute_candle

TODAY = DAY + timedelta(days=1)          # the session the trader is looking at
YESTERDAY = DAY                          # the session rehydration brought back


def _at(day, h, m, s=0):
    return IST.localize(day.replace(hour=h, minute=m, second=s))


def _session_minutes(symbol, day, from_h, from_m, count, base=100.0):
    """`count` consecutive 1-min candles on `day`, drifting up by 1 per minute."""
    out = []
    for i in range(count):
        total = from_h * 60 + from_m + i
        c = minute_candle(symbol, total // 60, total % 60,
                          base + i, base + i + 2, base + i - 1, base + i + 1)
        # minute_candle is pinned to conftest.DAY; move it onto `day`.
        shift = day - DAY
        out.append(c.model_copy(update={"start": c.start + shift, "end": c.end + shift}))
    return out


def test_book_left_on_yesterday_still_reports_a_first_hour():
    """Why the date guard in the backfill's "missing first hour" check matters."""
    book = book_from_minutes("ACME", _session_minutes("ACME", YESTERDAY, 9, 15, 60))

    assert book.trading_date == YESTERDAY.date()
    # The trap: the zone is present, but it is YESTERDAY's.
    assert book.hour_candle(0) is not None
    assert book.trading_date != TODAY.date()


def test_board_row_is_blank_when_today_lost_its_first_hour():
    """Book on yesterday + ticks that only start after 10:15 -> nothing to show."""
    book = book_from_minutes("ACME", _session_minutes("ACME", YESTERDAY, 9, 15, 60))
    tracker = SpTracker()
    # First tick of today arrives at 10:25 -- after every 5M slot has closed.
    tracker.on_quote("ACME", _at(TODAY, 10, 25), 105.0, 100.0, 106.0, 99.0)

    r = resolve_slots(book, tracker, "ACME", _at(TODAY, 11, 16))

    assert r["date"] == TODAY.date()          # today, not the stale book session
    assert r["done"] == SLOT_COUNT            # all 12 closes are in the past
    assert all(s is None for s in r["slots"])  # ... and every one of them empty
    assert not slots_complete(r, TODAY.date())


def test_broker_backfill_of_the_first_hour_fills_every_slot():
    """What the repair job achieves: a full, broker-exact row, hours later."""
    book = book_from_minutes("ACME", _session_minutes("ACME", YESTERDAY, 9, 15, 60))
    tracker = SpTracker()
    tracker.on_quote("ACME", _at(TODAY, 10, 25), 105.0, 100.0, 106.0, 99.0)

    # getCandleData still serves 09:15-10:15 at 11:16; ingest it as authoritative.
    for c in _session_minutes("ACME", TODAY, 9, 15, 60):
        book.add_minute(c, live=False)

    r = resolve_slots(book, tracker, "ACME", _at(TODAY, 11, 16))

    assert r["date"] == TODAY.date()
    assert r["done"] == SLOT_COUNT
    assert all(s is not None for s in r["slots"])
    assert r["src"] == [SRC_BROKER] * SLOT_COUNT   # exact, not tick-built
    assert slots_complete(r, TODAY.date())

    # The 09:20 slot is the cumulative 09:15-09:20 candle: open of 09:15, the
    # highest high and lowest low of those five minutes, close of 09:19.
    o, h, lo, c = r["slots"][0]
    assert (o, h, lo, c) == (100.0, 106.0, 99.0, 105.0)


def test_slots_complete_rejects_a_row_from_another_session():
    """A complete row for YESTERDAY must not count as today's row being done."""
    book = book_from_minutes("ACME", _session_minutes("ACME", YESTERDAY, 9, 15, 60))

    r = resolve_slots(book, None, "ACME", _at(TODAY, 11, 16))

    assert r["date"] == YESTERDAY.date()
    assert slots_complete(r, YESTERDAY.date())
    assert not slots_complete(r, TODAY.date())


def test_slots_complete_rejects_a_partial_row():
    """One missing closed slot keeps the stock on the repair job's list."""
    book = book_from_minutes("ACME", _session_minutes("ACME", TODAY, 9, 15, 60))

    r = resolve_slots(book, None, "ACME", _at(TODAY, 11, 16))
    assert slots_complete(r, TODAY.date())

    holed = dict(r, slots=[None] + list(r["slots"][1:]))
    assert not slots_complete(holed, TODAY.date())


# --- the job that does the recovering ----------------------------------------

class _Src:
    """Minimal data source: having the attribute is what arms the job."""

    async def fetch_historical_candles(self, *a, **k):
        return 0


def test_first_hour_repair_job_is_registered_for_the_whole_session():
    """It must keep running after 10:15 -- a boot at 11:05 has to be covered."""
    from app.engine.orchestrator import Orchestrator
    from app.scheduler.schedule import build_scheduler

    sch = build_scheduler(Orchestrator(), source=_Src())
    assert "sp_first_hour_repair" in {j.id for j in sch.get_jobs()}

    trigger = str(sch.get_job("sp_first_hour_repair").trigger)
    assert "hour='9-15'" in trigger      # not just the first hour
    assert "minute='*/3'" in trigger
