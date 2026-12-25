"""Centralized Angel SmartAPI call funnel with multi-account rate-limit failover.

WHY THIS EXISTS
---------------
Angel throttles the REST endpoints (getMarketData, getCandleData) hard, and it
throttles PER ACCOUNT. Two things follow:

  1. Every REST call in the app must pass through ONE chokepoint, so concurrent
     loops (index refresh 15s, OI 60s, watchdog, hl-detector, pre-sweep, SP
     reconciles, restart backfill) can't collectively burst past the limit.
  2. A second Angel account is a second independent budget. When account A is
     throttled, switching to B recovers immediately instead of dropping cycles.

Before this module the gate existed but was enforced BY CALL SITES -- each of
~8 places remembered to `await self._rest_gate.wait()` before poking the SDK.
That is enforcement by convention: adding a call path meant remembering the
ritual, and forgetting it silently bypassed the limiter. Retry/relogin logic was
also duplicated (and divergent) between the two network methods.

Now the transport owns all of it. Callers say "run this SDK call" via
`AngelAccountPool.execute()` and cannot bypass gating, retry, relogin, or
failover even by accident.

DESIGN
------
Each account owns its own `_RateGate` (Angel's budget is per-account, so a
shared gate across two accounts would throttle both at the single-account rate
and gain nothing) and its own lazily-created, lazily-relogged SmartConnect
client.

ROUTING (Dec 2026): LEAST-LOADED, BEFORE THE LIMIT. The pool used to be sticky:
one account took every call until Angel throttled it, and only then did the
next account get work -- so the switch always came AFTER a limit was hit, and
the extra accounts idled. Now every call is routed, before it is sent, to the
account that can take it soonest:

  * budgets are tracked per account AND per endpoint family (quote, candle,
    other) on top of a combined per-account budget, because Angel publishes
    separate per-endpoint caps;
  * an account whose budget for that endpoint is more than 80% used is not
    picked while another account has headroom (the soft threshold), so no
    account is driven into its limit;
  * among the rest, the one whose spacing has elapsed first wins (ties: most
    headroom), which rotates calls across accounts naturally;
  * every account is logged in up front (lazily on first use, then reused), so
    moving to another account costs no login time.

A throttle (AB1021 / 429) cools only that account x endpoint for
`cooldown_seconds`, then runs it at half speed for `reduced_seconds`. An Akamai
"Access Denied" page is an IP-level block: switching accounts on the same IP
would not help, so that endpoint pauses on EVERY account and the call fails
fast instead of hopping.

Waiting callers are served by priority (0 = page request ... 4 = backfill), so
a backfill can never hold up an index-OI bucket. A caller may pass a deadline;
if no account can take the call before it, `DeadlineExceeded` is raised rather
than delivering data late.
"""
from __future__ import annotations

import asyncio
import contextvars
import heapq
import itertools
import logging
import random
import threading
import time
from collections import deque
from contextlib import contextmanager
from typing import Any, Callable

logger = logging.getLogger(__name__)

# Per-account REST pacing. Angel's caps per client code are ~3/s burst,
# 180/min and -- the one that actually bites -- 5,000/HOUR per endpoint. The
# old 0.34s / 180-per-min pacing allowed 10,800/hour, so a busy session spent
# the hourly allowance in ~28 min and Angel then rejected everything (AB1021).
# Defaults: one call every 0.75s (= 80/min = 4,800/hour), plus explicit
# per-minute and per-hour buckets as a hard ceiling. Calls that hit a bucket
# WAIT in the queue; they are never dropped. Override via ANGEL_REST_* env.
_MIN_REQUEST_INTERVAL = 0.75  # seconds between any two REST calls, per account
_MAX_REQUESTS_PER_MIN = 80
_MAX_REQUESTS_PER_HOUR = 4800
# Per-endpoint caps per account: (min spacing s, per minute, per hour). Well
# under Angel's published 10/s-500/min-5000/h (quote) and 3/s-180/min-5000/h
# (candles) because Angel throttles below its own numbers in practice.
_DEFAULT_ENDPOINT_LIMITS: dict[str, tuple[float, int, int]] = {
    "quote": (1.5, 30, 2000),
    "candle": (1.0, 60, 2000),
}
# Fraction of an endpoint budget that must remain for an account to be picked
# while another account has more (0.2 = stop assigning at 80% used).
_SOFT_HEADROOM = 0.2
_REDUCED_SECONDS = 600.0      # half speed after a throttle's cool-down
_ACCESS_DENIED_PAUSE = 120.0  # IP-level block: pause the endpoint everywhere
# Default priority by endpoint family when the caller sets none.
_FAMILY_PRIORITY = {"candle": 4, "quote": 3, "other": 3}

# Priority for calls made inside a `with angel_priority(p):` block.
_PRIORITY: contextvars.ContextVar[int | None] = contextvars.ContextVar("angel_priority", default=None)


@contextmanager
def angel_priority(p: int):
    """Run the enclosed Angel REST calls at priority `p` (0 = most urgent)."""
    token = _PRIORITY.set(p)
    try:
        yield
    finally:
        _PRIORITY.reset(token)


# Budget share for calls made inside `with angel_budget_share(name, share):`.
_SHARE: contextvars.ContextVar[tuple[str, float] | None] = contextvars.ContextVar("angel_share", default=None)


@contextmanager
def angel_budget_share(workload: str, share: float):
    """Cap the enclosed calls to `share` (0..1) of EVERY account's budget.

    All calls under the same `workload` name count against one cap per
    account x endpoint, so a heavy background job (the all-stocks OI sweep)
    can never use more than that share and the rest of each account's budget
    always stays free for the other pages. A call over its share WAITS; it is
    never dropped and never borrows the rest.
    """
    share = max(0.01, min(1.0, float(share)))
    token = _SHARE.set((workload, share))
    try:
        yield
    finally:
        _SHARE.reset(token)


class DeadlineExceeded(RuntimeError):
    """No account could take the call before the caller's deadline."""


def endpoint_family(op: str) -> str:
    """Map an op label to the Angel endpoint whose budget it spends."""
    low = op.lower()
    if "candle" in low:
        return "candle"
    if "marketdata" in low or "ltp" in low or "quote" in low:
        return "quote"
    return "other"


def is_access_denied(err: object) -> bool:
    """True on Akamai's HTML 'Access Denied' page (an IP-level block).

    Distinct from Angel's own "Access denied because of exceeding access rate"
    throttle text, which `is_rate_limited` handles.
    """
    text = str(err).lower()
    if "exceeding access rate" in text:
        return False
    return (
        "<title>access denied</title>" in text
        or "<h1>access denied</h1>" in text
        or "you don't have permission to access" in text
    )
# rest_budget_low() thresholds in callers were written for a 180/min bucket;
# they are scaled to the configured per-minute capacity.
_THRESHOLD_BASE_PER_MIN = 180.0

_MAX_ATTEMPTS = 4


def is_rate_limited(err: object) -> bool:
    """True when `err` is Angel's throttle signal, in any of its three shapes.

    Angel surfaces a throttle inconsistently:
      - a plain-text "Access denied because of exceeding access rate" body,
        which the SDK fails to JSON-parse and re-raises as a parse error;
      - a well-formed dict {'status': False, 'errorcode': 'AB1021'};
      - an exception whose message carries either of the above.
    Treating only one shape as a throttle is what let the others fall through as
    "no data" while every loop kept hammering at full rate.
    """
    text = ""
    if isinstance(err, dict):
        code = str(err.get("errorcode") or err.get("errorCode") or "")
        if code.upper() == "AB1021":
            return True
        text = f"{err.get('message', '')} {err.get('data', '')}"
    else:
        text = str(err)
    low = text.lower()
    return (
        "exceeding access rate" in low
        or "access denied because of exceeding" in low
        or "ab1021" in low
        or "rate limit" in low
        or "too many requests" in low
    )


def is_invalid_token(err: object) -> bool:
    """True on Angel's expired-session signal (AG8001 / 'Invalid Token').

    Angel expires the SmartAPI session daily; afterwards every call returns
    AG8001. The pool recovers by re-logging in and retrying once.
    """
    if isinstance(err, dict):
        code = str(err.get("errorcode") or err.get("errorCode") or "")
        if code.upper() in {"AG8001", "AG8002"}:
            return True
        text = str(err.get("message", ""))
    else:
        text = str(err)
    low = text.lower()
    return "invalid token" in low or "ag8001" in low or "ag8002" in low


class _Bucket:
    """Token bucket: `capacity` tokens, refilled evenly over `period` seconds."""

    def __init__(self, capacity: int, period: float) -> None:
        self.capacity = float(max(1, capacity))
        self.tokens = self.capacity
        self.rate = self.capacity / period
        self.last = time.monotonic()

    def refill(self, now: float) -> None:
        self.tokens = min(self.capacity, self.tokens + (now - self.last) * self.rate)
        self.last = now

    def peek(self, now: float) -> float:
        """Tokens available at `now`, without changing state."""
        return min(self.capacity, self.tokens + max(0.0, now - self.last) * self.rate)

    def wait_seconds(self) -> float:
        if self.tokens >= 1.0:
            return 0.0
        return float("inf") if self.rate <= 0 else (1.0 - self.tokens) / self.rate


class _PriorityLock:
    """Async mutex whose waiters are woken lowest-priority-number first.

    asyncio.Lock is FIFO, so a 210-call backfill queued first would hold every
    index-OI call behind it. Ties keep arrival order.
    """

    def __init__(self) -> None:
        self._locked = False
        self._waiters: list[tuple[int, int, asyncio.Future]] = []
        self._seq = itertools.count()
        self._enqueued: dict[int, float] = {}

    async def acquire(self, priority: int = 3) -> None:
        if not self._locked and not self._waiters:
            self._locked = True
            return
        fut = asyncio.get_running_loop().create_future()
        seq = next(self._seq)
        self._enqueued[seq] = time.monotonic()
        heapq.heappush(self._waiters, (priority, seq, fut))
        try:
            await fut
        except BaseException:
            # Granted the lock but cancelled before resuming: hand it on.
            if fut.done() and not fut.cancelled():
                self.release()
            raise

    # Anti-starvation: every AGING_SECONDS a waiter has queued counts as one
    # priority level better, so a backfill (4) waiting 2 min outranks a fresh
    # index-OI call (1) and low-priority work always moves.
    AGING_SECONDS = 30.0

    def release(self) -> None:
        self._waiters = [w for w in self._waiters if not w[2].done()]
        if self._waiters:
            now = time.monotonic()
            best = min(
                self._waiters,
                key=lambda w: (w[0] - (now - self._enqueued.get(w[1], now)) / self.AGING_SECONDS, w[1]),
            )
            self._waiters.remove(best)
            heapq.heapify(self._waiters)
            self._enqueued.pop(best[1], None)
            best[2].set_result(True)  # ownership passes straight to that waiter
            return
        self._locked = False


class _RateGate:
    """Async gate: minimum spacing + per-minute bucket + per-hour bucket.

    One per account (combined) and one per account x endpoint family. Sleeps out
    whatever time remains before the next call is allowed (a call is delayed,
    never dropped); monotonic clock so it's immune to NTP steps.
    """

    def __init__(
        self,
        min_interval: float = _MIN_REQUEST_INTERVAL,
        max_per_min: int = _MAX_REQUESTS_PER_MIN,
        max_per_hour: int = _MAX_REQUESTS_PER_HOUR,
    ) -> None:
        self._min_interval = min_interval
        self._lock = _PriorityLock()
        self._next_allowed = 0.0
        self._minute = _Bucket(max_per_min, 60.0)
        self._hour = _Bucket(max_per_hour, 3600.0)

    @property
    def per_min_capacity(self) -> float:
        return self._minute.capacity

    def _refill(self, now: float) -> None:
        self._minute.refill(now)
        self._hour.refill(now)

    def headroom(self, now: float) -> float:
        """Fraction (0..1) of the tighter budget still free at `now`."""
        return min(self._minute.peek(now) / self._minute.capacity,
                   self._hour.peek(now) / self._hour.capacity)

    def ready_in(self, now: float, slow: float = 1.0) -> float:
        """Seconds until this gate would let one more call through."""
        spacing = max(0.0, self._next_allowed + self._min_interval * (slow - 1.0) - now)
        bucket = 0.0
        for b in (self._minute, self._hour):
            t = b.peek(now)
            if t < 1.0:
                bucket = max(bucket, float("inf") if b.rate <= 0 else (1.0 - t) / b.rate)
        return max(spacing, bucket)

    async def wait(self, priority: int = 3, slow: float = 1.0) -> None:
        """Block until one more call is allowed, then spend a token.

        `slow` > 1 stretches the spacing (reduced mode after a throttle).
        """
        await self._lock.acquire(priority)
        try:
            while True:
                now = time.monotonic()
                self._refill(now)
                bucket_wait = max(self._minute.wait_seconds(), self._hour.wait_seconds())
                if bucket_wait > 0:
                    await asyncio.sleep(min(bucket_wait, 60.0))
                    continue
                wait_for = self._next_allowed + self._min_interval * (slow - 1.0) - now
                if wait_for > 0:
                    await asyncio.sleep(wait_for)
                    continue
                self._minute.tokens -= 1.0
                self._hour.tokens -= 1.0
                self._next_allowed = time.monotonic() + self._min_interval
                return
        finally:
            self._lock.release()

    async def tokens_available(self) -> float:
        """Calls this gate may allow right now (tighter bucket). Non-consuming."""
        now = time.monotonic()
        self._refill(now)
        return min(self._minute.tokens, self._hour.tokens)


class _Account:
    """One Angel login: credentials, SmartConnect client, gates, health."""

    def __init__(
        self,
        cfg: dict[str, str],
        pacing: dict | None = None,
        endpoint_limits: dict[str, tuple[float, int, int]] | None = None,
    ) -> None:
        self.name = cfg["name"]
        self.api_key = cfg["api_key"]
        self.client_id = cfg["client_id"]
        self.password = cfg["password"]
        self.totp_secret = cfg["totp_secret"]
        self.gate = _RateGate(**(pacing or {}))  # combined budget for the account
        self.gates: dict[str, _RateGate] = {
            fam: _RateGate(min_interval=iv, max_per_min=pm, max_per_hour=ph)
            for fam, (iv, pm, ph) in (endpoint_limits or {}).items()
        }
        self._pacing = pacing or {}
        self._limits = endpoint_limits or {}
        # (workload, family) -> gate holding that workload's share of the budget
        self.share_gates: dict[tuple[str, str], _RateGate] = {}
        self._client: Any = None
        self._login_lock = asyncio.Lock()
        # monotonic deadlines: family ("*" = every endpoint) -> unusable until.
        self._cooling: dict[str, float] = {}
        self._reduced: dict[str, float] = {}
        self.inflight = 0  # calls picked for this account, not yet sent
        self.auth_failures = 0
        self.auth_status = "not_logged_in"

    # Back-compat: the soonest-blocking cool-down across endpoints.
    @property
    def cooling_until(self) -> float:
        return max(self._cooling.values(), default=0.0)

    @cooling_until.setter
    def cooling_until(self, value: float) -> None:
        self._cooling = {"*": value} if value else {}

    @property
    def masked_id(self) -> str:
        cid = self.client_id or ""
        return f"{cid[:2]}***{cid[-2:]}" if len(cid) > 4 else "***"

    def share_gate(self, workload: str, share: float, family: str) -> _RateGate:
        """This account's gate for `workload`'s share of the `family` budget."""
        key = (workload, family)
        gate = self.share_gates.get(key)
        if gate is None:
            if family in self._limits:
                iv, pm, ph = self._limits[family]
            else:
                iv = self._pacing.get("min_interval", _MIN_REQUEST_INTERVAL)
                pm = self._pacing.get("max_per_min", _MAX_REQUESTS_PER_MIN)
                ph = self._pacing.get("max_per_hour", _MAX_REQUESTS_PER_HOUR)
            gate = _RateGate(
                min_interval=iv / share,
                max_per_min=max(1, int(pm * share)),
                max_per_hour=max(1, int(ph * share)),
            )
            self.share_gates[key] = gate
        return gate

    def cooling_for(self, family: str) -> float:
        return max(self._cooling.get(family, 0.0), self._cooling.get("*", 0.0))

    def is_available(self, now: float, family: str | None = None) -> bool:
        if family is None:
            return now >= self.cooling_until
        return now >= self.cooling_for(family)

    def is_reduced(self, now: float, family: str) -> bool:
        return now < self._reduced.get(family, 0.0)

    def park(self, seconds: float, family: str = "*", reduced_for: float = 0.0) -> None:
        """Mark this account unusable for `family` for `seconds`."""
        until = time.monotonic() + seconds
        self._cooling[family] = max(self._cooling.get(family, 0.0), until)
        if reduced_for:
            self._reduced[family] = max(self._reduced.get(family, 0.0), until + reduced_for)

    # loginByPassword is capped at 1/s: logins across ALL accounts are spaced.
    _LOGIN_SPACING = 1.5
    _login_gate = threading.Lock()
    _last_login_at = 0.0

    def _login_sync(self):
        """Blocking SmartAPI login. Run in a worker thread by `client()`."""
        import pyotp
        from SmartApi import SmartConnect  # type: ignore

        from app.data.angel_log_redact import install as _redact_angel_logs
        from app.data.angel_http import install as _keep_connections

        _redact_angel_logs()  # SDK logs request headers (API key) on errors
        _keep_connections()

        cls = _Account
        with cls._login_gate:
            wait = cls._LOGIN_SPACING - (time.monotonic() - cls._last_login_at)
            if wait > 0:
                time.sleep(wait)
            try:
                client = SmartConnect(api_key=self.api_key)
                totp = pyotp.TOTP(self.totp_secret).now()
                data = client.generateSession(self.client_id, self.password, totp)
            finally:
                cls._last_login_at = time.monotonic()
        if not data.get("status"):
            raise RuntimeError(
                f"Angel login failed for account '{self.name}': {data.get('message')}"
            )
        logger.info("Angel REST session established (account=%s %s)", self.name, self.masked_id)
        return client

    async def client(self, *, force: bool = False):
        """Return a logged-in client, creating/refreshing it as needed.

        `force=True` discards the current (dead) client and logs in fresh --
        used to recover from an expired session. Serialised per account so
        concurrent loops hitting an expired session don't double-login.
        """
        async with self._login_lock:
            if force:
                self._client = None
            if self._client is None:
                try:
                    self._client = await asyncio.to_thread(self._login_sync)
                except Exception:
                    # Auth failure: keep this account out of rotation with
                    # backoff 60 s, 120 s ... 15 min; the others carry on.
                    self.auth_failures += 1
                    pause = min(900.0, 60.0 * 2 ** (self.auth_failures - 1))
                    self.park(pause, "*")
                    self.auth_status = "auth_failed"
                    logger.warning("Angel login failed (account=%s %s); out of rotation for %.0fs",
                                   self.name, self.masked_id, pause)
                    raise
                self.auth_failures = 0
                self.auth_status = "ok"
            return self._client


class _Stats:
    """Per account x endpoint counters: live rates for the ops endpoint, and
    per-minute aggregates that a background task drains into Postgres."""

    def __init__(self) -> None:
        self.calls: dict[tuple[str, str], deque] = {}
        self.totals: dict[tuple[str, str], dict[str, int]] = {}
        # (epoch minute, account, endpoint, outcome) -> latencies in ms
        self._minutes: dict[tuple[int, str, str, str], list[float]] = {}

    def record(self, acct: str, family: str, outcome: str, latency_ms: float = 0.0) -> None:
        key = (acct, family)
        now = time.monotonic()
        q = self.calls.setdefault(key, deque())
        q.append(now)
        while q and now - q[0] > 3600:
            q.popleft()
        t = self.totals.setdefault(key, {"ok": 0, "throttled": 0, "denied": 0, "error": 0, "auth": 0})
        t[outcome] = t.get(outcome, 0) + 1
        minute = int(time.time() // 60)
        self._minutes.setdefault((minute, acct, family, outcome), []).append(latency_ms)

    def drain_minutes(self) -> list[dict]:
        """Pop every completed minute as rows for `angel_request_log`."""
        from datetime import datetime, timezone

        current = int(time.time() // 60)
        rows = []
        for key in [k for k in self._minutes if k[0] < current]:
            lat = sorted(self._minutes.pop(key))
            minute, acct, family, outcome = key
            p95 = lat[min(len(lat) - 1, int(0.95 * len(lat)))] if lat else 0.0
            rows.append({
                "minute": datetime.fromtimestamp(minute * 60, tz=timezone.utc),
                "account": acct, "endpoint": family, "status": outcome,
                "count": len(lat), "p95_ms": round(p95, 1),
            })
        return rows

    def rates(self, acct: str, family: str) -> dict[str, int]:
        now = time.monotonic()
        q = self.calls.get((acct, family), deque())
        return {
            "last_second": sum(1 for x in q if now - x <= 1),
            "last_minute": sum(1 for x in q if now - x <= 60),
            "last_hour": len(q),
        }


class AngelAccountPool:
    """The single funnel for every Angel REST call in the app.

    Callers never touch a SmartConnect client directly; they hand a callable to
    `execute()` and the pool guarantees routing, spacing, budget, retry,
    session recovery and failover across every configured account.
    """

    def __init__(
        self,
        accounts: list[dict[str, str]],
        cooldown_seconds: int = 60,
        name: str = "Angel",
        min_interval: float = _MIN_REQUEST_INTERVAL,
        max_per_min: int = _MAX_REQUESTS_PER_MIN,
        max_per_hour: int = _MAX_REQUESTS_PER_HOUR,
        endpoint_limits: dict[str, tuple[float, int, int]] | None = None,
        soft_headroom: float = _SOFT_HEADROOM,
        reduced_seconds: float = _REDUCED_SECONDS,
        access_denied_pause: float = _ACCESS_DENIED_PAUSE,
    ) -> None:
        self.name = name
        pacing = {"min_interval": min_interval, "max_per_min": max_per_min, "max_per_hour": max_per_hour}
        limits = _DEFAULT_ENDPOINT_LIMITS if endpoint_limits is None else endpoint_limits
        self._accounts = [_Account(a, pacing, limits) for a in accounts]
        self._cooldown = float(cooldown_seconds)
        self._soft = soft_headroom
        self._reduced_seconds = reduced_seconds
        self._denied_pause = access_denied_pause
        # Preferred account on exact ties (last one picked).
        self._active = 0
        self._switch_lock = asyncio.Lock()
        self.stats = _Stats()
        self._last_all_limited_log = 0.0
        self._inflight: dict[Any, asyncio.Future] = {}
        if self._accounts:
            logger.info(
                "[%s] Angel account pool: %d account(s) [%s]",
                self.name,
                len(self._accounts), ", ".join(a.name for a in self._accounts),
            )

    @property
    def configured(self) -> bool:
        return bool(self._accounts)

    def _require_accounts(self) -> None:
        if not self._accounts:
            raise RuntimeError(
                "Angel One credentials missing. Set ANGEL_API_KEY, "
                "ANGEL_CLIENT_ID, ANGEL_PASSWORD and ANGEL_TOTP_SECRET in .env, "
                "or run with REPLAY_MODE=true."
            )

    def _score(self, idx: int, acct: _Account, family: str, now: float) -> tuple[float, float, float]:
        """(seconds until it can send, -headroom, tie-break) -- lower is better."""
        slow = 2.0 if acct.is_reduced(now, family) else 1.0
        ep = acct.gates.get(family)
        ready = acct.gate.ready_in(now)
        head = acct.gate.headroom(now)
        if ep is not None:
            ready = max(ready, ep.ready_in(now, slow))
            head = min(head, ep.headroom(now))
            ready += acct.inflight * ep._min_interval * slow
        else:
            ready += acct.inflight * acct.gate._min_interval
        sh = _SHARE.get()
        if sh is not None:  # a capped workload goes where ITS share is free soonest
            ready = max(ready, acct.share_gate(sh[0], sh[1], family).ready_in(now))
        return ready, -head, 0.0 if idx == self._active else 1.0

    async def _acquire(self, family: str = "other", deadline: float | None = None) -> _Account:
        """Pick the account to send this call on, BEFORE any limit is reached.

        Eligible = not cooling for this endpoint. Accounts with more than 80% of
        an endpoint budget used are skipped while any other has headroom; among
        the rest the one that can send soonest wins. When every account is
        cooling, wait for the soonest (or raise past the caller's deadline).
        """
        self._require_accounts()
        while True:
            async with self._switch_lock:
                now = time.monotonic()
                cands = [(i, a) for i, a in enumerate(self._accounts) if a.is_available(now, family)]
                if cands:
                    roomy = [
                        (i, a) for i, a in cands
                        if -self._score(i, a, family, now)[1] >= self._soft
                    ]
                    pool = roomy or cands
                    idx, acct = min(pool, key=lambda ia: self._score(ia[0], ia[1], family, now))
                    self._active = idx
                    acct.inflight += 1
                    return acct
                sleep_for = min(a.cooling_for(family) for a in self._accounts) - now
            if deadline is not None and now + max(sleep_for, 0.0) > deadline:
                raise DeadlineExceeded(f"no Angel account free for {family} before the deadline")
            if now - self._last_all_limited_log > 30:
                self._last_all_limited_log = now
                logger.warning(
                    "[%s] All %d Angel account(s) cooling for %s; waiting %.1fs",
                    self.name, len(self._accounts), family, max(sleep_for, 0.1),
                )
            await asyncio.sleep(max(sleep_for, 0.1))

    async def _wait_gates(self, acct: _Account, family: str, priority: int,
                          deadline: float | None) -> None:
        slow = 2.0 if acct.is_reduced(time.monotonic(), family) else 1.0

        sh = _SHARE.get()

        async def _both():
            if sh is not None:
                # the workload's own share first: it waits here, without
                # holding the account's real gates that other pages need
                await acct.share_gate(sh[0], sh[1], family).wait(priority, slow)
            ep = acct.gates.get(family)
            if ep is not None:
                await ep.wait(priority, slow)
            await acct.gate.wait(priority)

        try:
            if deadline is None:
                await _both()
            else:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise DeadlineExceeded(f"deadline passed before {family} call")
                try:
                    await asyncio.wait_for(_both(), timeout=remaining)
                except asyncio.TimeoutError as e:
                    raise DeadlineExceeded(f"{family} call could not be sent before the deadline") from e
        finally:
            acct.inflight = max(0, acct.inflight - 1)

    def _on_throttle(self, acct: _Account, family: str) -> None:
        acct.park(self._cooldown, family, reduced_for=self._reduced_seconds)
        self.stats.record(acct.name, family, "throttled")
        logger.warning(
            "[%s] Angel account '%s' throttled on %s; cooling %.0fs, then half speed %.0fs",
            self.name, acct.name, family, self._cooldown, self._reduced_seconds,
        )

    def _on_access_denied(self, acct: _Account, family: str) -> None:
        for a in self._accounts:
            a.park(self._denied_pause, family)
        self.stats.record(acct.name, family, "denied")
        logger.warning(
            "[%s] Access Denied (IP-level) on %s via '%s'; pausing %s on all accounts for %.0fs",
            self.name, family, acct.name, family, self._denied_pause,
        )

    async def execute(
        self,
        op: str,
        fn: Callable[[Any], Any],
        retry_on_rate_limit: bool = True,
        priority: int | None = None,
        deadline: float | None = None,
        dedupe_key: Any = None,
    ) -> Any:
        """Route one call; identical concurrent calls (same `dedupe_key`)
        share a single Angel request and its result."""
        if dedupe_key is None:
            return await self._execute(op, fn, retry_on_rate_limit, priority, deadline)
        key = (endpoint_family(op), dedupe_key)
        task = self._inflight.get(key)
        if task is None:
            task = asyncio.ensure_future(self._execute(op, fn, retry_on_rate_limit, priority, deadline))
            self._inflight[key] = task
            task.add_done_callback(lambda _t, k=key: self._inflight.pop(k, None))
        return await asyncio.shield(task)

    async def _execute(
        self,
        op: str,
        fn: Callable[[Any], Any],
        retry_on_rate_limit: bool = True,
        priority: int | None = None,
        deadline: float | None = None,
    ) -> Any:
        """Run one Angel REST call through the router and return its result.

        `fn` receives a logged-in SmartConnect client and must perform exactly
        ONE request (it may be retried, so it must be side-effect free).
        `op` is a short label used in logs; it also selects the endpoint budget.
        `priority` 0 (page request) .. 4 (backfill); default from the
        `angel_priority` context, else by endpoint. `deadline` is a
        `time.monotonic()` value after which the call is not worth sending.

        Raises the last error when every attempt fails, so the caller logs one
        warning and records the gap.
        """
        self._require_accounts()
        family = endpoint_family(op)
        prio = priority if priority is not None else _PRIORITY.get()
        if prio is None:
            prio = _FAMILY_PRIORITY.get(family, 3)
        last_err: Exception | None = None

        for attempt in range(_MAX_ATTEMPTS):
            acct = await self._acquire(family, deadline)
            await self._wait_gates(acct, family, prio, deadline)

            try:
                client = await acct.client()
            except Exception as e:  # noqa: BLE001 -- login failed: next account
                last_err = e
                self.stats.record(acct.name, family, "auth")
                continue
            t0 = time.monotonic()
            try:
                result = await asyncio.to_thread(fn, client)
            except Exception as e:  # noqa: BLE001 -- classified below
                last_err = e
                if is_access_denied(e):
                    self._on_access_denied(acct, family)
                    raise RuntimeError(f"{op} access denied (IP-level block); paused") from e
                if is_rate_limited(e):
                    self._on_throttle(acct, family)
                    if not retry_on_rate_limit:
                        raise RuntimeError(
                            f"{op} rate-limited (AB1021 or equivalent): retry disabled by caller"
                        ) from e
                    continue
                if is_invalid_token(e):
                    # Expired session surfaced as an exception: re-login once
                    # and let the next attempt use the fresh client.
                    logger.warning(
                        "Angel session invalid on %s (account=%s); re-logging in",
                        op, acct.name,
                    )
                    self.stats.record(acct.name, family, "auth")
                    await acct.client(force=True)
                    continue
                self.stats.record(acct.name, family, "error")
                raise

            # A throttle or dead session can also come back as a well-formed
            # dict, which would otherwise be read downstream as "empty result".
            if is_rate_limited(result):
                last_err = RuntimeError(f"{op} rate-limited: {result}")
                self._on_throttle(acct, family)
                if not retry_on_rate_limit:
                    raise last_err
                continue

            if is_invalid_token(result):
                logger.warning(
                    "Angel session invalid on %s (account=%s); re-logging in",
                    op, acct.name,
                )
                self.stats.record(acct.name, family, "auth")
                await acct.client(force=True)
                last_err = RuntimeError(f"{op} invalid token: {result}")
                continue

            self.stats.record(acct.name, family, "ok", (time.monotonic() - t0) * 1000.0)
            logger.debug("[%s] %s ok via %s (priority %d)", self.name, op, acct.name, prio)
            return result

        # Retries exhausted. Back off a little between rounds so a caller that
        # immediately retries doesn't re-burst.
        await asyncio.sleep(0.5 + random.random())
        raise last_err or RuntimeError(f"{op} failed after {_MAX_ATTEMPTS} attempts")

    async def budget_low(self, threshold: float = 40.0, priority: str = "LOW") -> bool:
        """True when NO account has per-minute headroom left (combined budget).

        Heavy, non-critical sweeps use this to wait for room, leaving headroom
        for critical calls. HIGH-priority callers use a much lower threshold.
        """
        if not self._accounts:
            return False
        effective = 10.0 if priority == "HIGH" else threshold
        now = time.monotonic()
        for acct in self._accounts:
            # Thresholds are expressed against a 180/min bucket; scale them to
            # this account's real per-minute capacity.
            scaled = effective * acct.gate.per_min_capacity / _THRESHOLD_BASE_PER_MIN
            if acct.is_available(now) and await acct.gate.tokens_available() >= scaled:
                return False
        return True

    def snapshot(self) -> dict:
        """Ops view: per account health and per endpoint load. No secrets."""
        now = time.monotonic()
        families = sorted({"other", *(f for a in self._accounts for f in a.gates)})
        out = []
        for a in self._accounts:
            eps = {}
            for fam in families:
                gate = a.gates.get(fam, a.gate)
                eps[fam] = {
                    **self.stats.rates(a.name, fam),
                    **self.stats.totals.get((a.name, fam), {}),
                    "headroom_pct": round(100 * gate.headroom(now), 1),
                    "cooling_s": round(max(0.0, a.cooling_for(fam) - now), 1),
                    "reduced": a.is_reduced(now, fam),
                }
            out.append({
                "account": a.name,
                "client": a.masked_id,
                "logged_in": a._client is not None,
                "auth_status": a.auth_status,
                "combined_headroom_pct": round(100 * a.gate.headroom(now), 1),
                "endpoints": eps,
            })
        return {"pool": self.name, "accounts": out}

    async def aclose(self) -> None:
        """Best-effort logout of every logged-in account."""
        for acct in self._accounts:
            client = acct._client
            if client is None:
                continue
            try:
                await asyncio.to_thread(client.terminateSession, acct.client_id)
            except Exception:  # noqa: BLE001 -- shutdown path, never fatal
                logger.debug("[%s] Angel logout failed (account=%s)", self.name, acct.name, exc_info=True)
            acct._client = None
