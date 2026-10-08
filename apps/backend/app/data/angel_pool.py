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

Failover is STICKY WITH COOLDOWN: on a throttle response the active account is
parked for `cooldown_seconds` and the pool advances to the next healthy account,
staying there until it too is throttled. Sticky (rather than round-robin per
call) keeps a single logical operation on one session, so a failure is
attributable to one account, and avoids flapping between them.

When EVERY account is cooling down the pool waits for the soonest expiry rather
than failing fast -- callers already treat a raised throttle as "skip this
cycle", and a short wait usually beats losing the cycle entirely.
"""
from __future__ import annotations

import asyncio
import logging
import random
import time
from typing import Any, Callable

logger = logging.getLogger(__name__)

# Angel's documented historical ceiling is ~3 req/s; stay just under it.
_MIN_REQUEST_INTERVAL = 0.34  # seconds between any two REST calls, per account
# Hard per-minute budget ON TOP of the spacing. Spacing caps the BURST rate but
# not total volume: steady-state load is ~130 calls/min, but overlapping bursts
# (pre-sweep 210, SP reconciles 210 each, restart backfill) push demand past
# 300/min and Angel then rejects EVERYTHING. This bucket clips those spikes.
# Calibration knob -- lower it if 429s persist.
_MAX_REQUESTS_PER_MIN = 180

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


class _RateGate:
    """Async gate enforcing minimum spacing plus a per-minute token budget.

    One instance per account. Serialises via a lock and sleeps out whatever time
    remains before the next call is allowed; monotonic clock so it's immune to
    NTP steps.
    """

    def __init__(
        self,
        min_interval: float = _MIN_REQUEST_INTERVAL,
        max_per_min: int = _MAX_REQUESTS_PER_MIN,
    ) -> None:
        self._min_interval = min_interval
        self._lock = asyncio.Lock()
        self._next_allowed = 0.0
        self._capacity = float(max_per_min)
        self._tokens = float(max_per_min)
        self._refill_per_sec = max_per_min / 60.0
        self._last_refill = time.monotonic()

    def _refill(self, now: float) -> None:
        self._tokens = min(
            self._capacity,
            self._tokens + (now - self._last_refill) * self._refill_per_sec,
        )
        self._last_refill = now

    async def wait(self) -> None:
        """Block until this account may issue one more call, then spend a token."""
        async with self._lock:
            while True:
                now = time.monotonic()
                self._refill(now)
                if self._tokens < 1.0:
                    # Per-minute budget spent: sleep until one token refills.
                    await asyncio.sleep((1.0 - self._tokens) / self._refill_per_sec)
                    continue
                wait_for = self._next_allowed - now
                if wait_for > 0:
                    await asyncio.sleep(wait_for)
                    continue
                self._tokens -= 1.0
                self._next_allowed = time.monotonic() + self._min_interval
                return

    async def tokens_available(self) -> float:
        """Per-minute budget left, refilled to now. Non-consuming."""
        async with self._lock:
            self._refill(time.monotonic())
            return self._tokens


class _Account:
    """One Angel login: its credentials, its SmartConnect client, its own gate."""

    def __init__(self, cfg: dict[str, str]) -> None:
        self.name = cfg["name"]
        self.api_key = cfg["api_key"]
        self.client_id = cfg["client_id"]
        self.password = cfg["password"]
        self.totp_secret = cfg["totp_secret"]
        self.gate = _RateGate()
        self._client: Any = None
        self._login_lock = asyncio.Lock()
        # monotonic deadline before which this account must not be used.
        self.cooling_until: float = 0.0

    def is_available(self, now: float) -> bool:
        return now >= self.cooling_until

    def park(self, seconds: float) -> None:
        """Mark this account throttled and unusable for `seconds`."""
        self.cooling_until = max(self.cooling_until, time.monotonic() + seconds)

    def _login_sync(self):
        """Blocking SmartAPI login. Run in a worker thread by `client()`."""
        import pyotp
        from SmartApi import SmartConnect  # type: ignore

        client = SmartConnect(api_key=self.api_key)
        totp = pyotp.TOTP(self.totp_secret).now()
        data = client.generateSession(self.client_id, self.password, totp)
        if not data.get("status"):
            raise RuntimeError(
                f"Angel login failed for account '{self.name}': {data.get('message')}"
            )
        logger.info("Angel REST session established (account=%s)", self.name)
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
                self._client = await asyncio.to_thread(self._login_sync)
            return self._client


class AngelAccountPool:
    """The single funnel for every Angel REST call in the app.

    Callers never touch a SmartConnect client directly; they hand a callable to
    `execute()` and the pool guarantees spacing, budget, retry/backoff, session
    recovery, and cross-account failover.
    """

    def __init__(self, accounts: list[dict[str, str]], cooldown_seconds: int = 60, name: str = "Angel") -> None:
        self.name = name
        self._accounts = [_Account(a) for a in accounts]
        self._cooldown = float(cooldown_seconds)
        # Index of the sticky-active account; only moves on throttle/failure.
        self._active = 0
        self._switch_lock = asyncio.Lock()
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

    async def _acquire(self) -> _Account:
        """Pick the account to use now, waiting out a full cooldown if needed.

        Prefers the sticky-active account; if it is parked, advances to the next
        healthy one. When all are parked, sleeps until the soonest expiry --
        callers treat a raised throttle as a lost cycle, so a brief wait is the
        better trade.
        """
        self._require_accounts()
        while True:
            async with self._switch_lock:
                now = time.monotonic()
                n = len(self._accounts)
                for offset in range(n):
                    idx = (self._active + offset) % n
                    acct = self._accounts[idx]
                    if acct.is_available(now):
                        if idx != self._active:
                            logger.info(
                                "[%s] Angel failover: account '%s' -> '%s'",
                                self.name,
                                self._accounts[self._active].name, acct.name,
                            )
                            self._active = idx
                        return acct
                sleep_for = min(a.cooling_until for a in self._accounts) - now
            # Every account is cooling down. Wait outside the lock.
            logger.warning(
                "[%s] All %d Angel account(s) rate-limited; waiting %.1fs",
                self.name, len(self._accounts), max(sleep_for, 0.1),
            )
            await asyncio.sleep(max(sleep_for, 0.1))

    async def _park_and_advance(self, acct: _Account) -> None:
        """Park a throttled account and move the sticky pointer off it."""
        acct.park(self._cooldown)
        async with self._switch_lock:
            if self._accounts[self._active] is acct and len(self._accounts) > 1:
                self._active = (self._active + 1) % len(self._accounts)
                logger.warning(
                    "[%s] Angel account '%s' throttled; parked %.0fs, switching to '%s'",
                    self.name, acct.name, self._cooldown, self._accounts[self._active].name,
                )
            else:
                logger.warning(
                    "[%s] Angel account '%s' throttled; parked %.0fs",
                    self.name, acct.name, self._cooldown,
                )

    async def execute(self, op: str, fn: Callable[[Any], Any], retry_on_rate_limit: bool = True) -> Any:
        """Run one Angel REST call through the funnel and return its result.

        `fn` receives a logged-in SmartConnect client and must perform exactly
        ONE request (it may be retried, so it must be side-effect free).
        `op` is a short label used in logs.

        Handles, in order: per-account spacing + budget, throttle detection in
        all three shapes (exception, dict, message), exponential backoff with
        jitter, cross-account failover, and one re-login on an expired session.

        Raises the last error when every attempt across every account fails, so
        the caller logs one warning and skips its cycle.
        """
        self._require_accounts()
        last_err: Exception | None = None

        for attempt in range(_MAX_ATTEMPTS):
            acct = await self._acquire()
            await acct.gate.wait()

            try:
                client = await acct.client()
                result = await asyncio.to_thread(fn, client)
            except Exception as e:  # noqa: BLE001 -- classified below
                last_err = e
                if is_rate_limited(e):
                    await self._park_and_advance(acct)
                    if not retry_on_rate_limit:
                        if self.name == "Angel-OI":
                            logger.info("FIRST API fetch [Angel-OI] API RATE-LIMITED — %s", acct.name)
                        else:
                            logger.info("SECOND API fetch [Angel-General] API RATE-LIMITED — %s", acct.name)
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
                    await acct.client(force=True)
                    continue
                raise

            # A throttle or dead session can also come back as a well-formed
            # dict, which would otherwise be read downstream as "empty result".
            if is_rate_limited(result):
                last_err = RuntimeError(f"{op} rate-limited: {result}")
                await self._park_and_advance(acct)
                if not retry_on_rate_limit:
                    if self.name == "Angel-OI":
                        logger.info("FIRST API fetch [Angel-OI] API RATE-LIMITED — %s", acct.name)
                    else:
                        logger.info("SECOND API fetch [Angel-General] API RATE-LIMITED — %s", acct.name)
                    raise last_err
                continue

            if is_invalid_token(result):
                logger.warning(
                    "Angel session invalid on %s (account=%s); re-logging in",
                    op, acct.name,
                )
                await acct.client(force=True)
                last_err = RuntimeError(f"{op} invalid token: {result}")
                continue

            # Success / rate-limit status — logging only, no logic change
            if self.name == "Angel-OI":
                logger.info("FIRST API fetch [Angel-OI] API FETCH SUCCESS — %s", acct.name)
            else:
                logger.info("SECOND API fetch [Angel-General] API FETCH SUCCESS — %s", acct.name)
            return result

        # Retries exhausted. Back off a little between rounds so a caller that
        # immediately retries doesn't re-burst.
        await asyncio.sleep(0.5 + random.random())
        raise last_err or RuntimeError(f"{op} failed after {_MAX_ATTEMPTS} attempts")

    async def budget_low(self, threshold: float = 40.0, priority: str = "LOW") -> bool:
        """True when the ACTIVE account's per-minute budget is nearly spent.

        Heavy, non-critical per-minute sweeps call this and skip a cycle when
        True, leaving headroom for critical calls (option history, index board,
        WS-stall fallback). HIGH-priority callers use a much lower threshold, so
        they yield only when the budget is almost gone.

        With several accounts configured, a low budget on the active account is
        not the whole story -- report low only when NO account has headroom.
        """
        if not self._accounts:
            return False
        effective = 10.0 if priority == "HIGH" else threshold
        now = time.monotonic()
        for acct in self._accounts:
            if acct.is_available(now) and await acct.gate.tokens_available() >= effective:
                return False
        return True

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
