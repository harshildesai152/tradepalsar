"""Tests for the centralized Angel call funnel + multi-account failover.

These use a fake SmartConnect-shaped client, so nothing here touches the network
or the real SDK. The pool's login path is monkeypatched per-account.
"""
from __future__ import annotations

import asyncio
import time

import pytest

from app.data.angel_pool import (
    AngelAccountPool,
    is_invalid_token,
    is_rate_limited,
)


# --- throttle / session classification ------------------------------------

@pytest.mark.parametrize("payload", [
    {"status": False, "errorcode": "AB1021", "message": "Too many requests"},
    {"errorCode": "ab1021"},
    "Access denied because of exceeding access rate",
    RuntimeError("Access denied because of exceeding access rate"),
    Exception("rate limit exceeded"),
    {"message": "Too Many Requests"},
])
def test_is_rate_limited_matches_every_shape(payload):
    """Angel signals a throttle as a dict, a plain-text body, or an exception.

    Missing any one shape is what previously let throttles fall through as
    "no data" while the loops kept hammering.
    """
    assert is_rate_limited(payload) is True


@pytest.mark.parametrize("payload", [
    {"status": True, "data": [1, 2, 3]},
    {"errorcode": "AG8001"},          # session, not throttle
    "some other failure",
    {},
])
def test_is_rate_limited_does_not_false_positive(payload):
    assert is_rate_limited(payload) is False


@pytest.mark.parametrize("payload", [
    {"success": False, "errorCode": "AG8001", "message": "Invalid Token"},
    {"errorcode": "ag8001"},
    RuntimeError("Invalid Token"),
])
def test_is_invalid_token(payload):
    assert is_invalid_token(payload) is True


def test_throttle_and_session_are_distinct():
    """A throttle must not be read as a session expiry, or the pool would
    re-login instead of failing over (and vice versa)."""
    throttle = {"status": False, "errorcode": "AB1021"}
    expired = {"success": False, "errorCode": "AG8001"}
    assert is_rate_limited(throttle) and not is_invalid_token(throttle)
    assert is_invalid_token(expired) and not is_rate_limited(expired)


# --- fakes ----------------------------------------------------------------

class FakeClient:
    """Stands in for a logged-in SmartConnect client."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.calls = 0

    def terminateSession(self, _client_id):  # noqa: N802 - SDK casing
        return {"status": True}


def _accounts(*names: str) -> list[dict[str, str]]:
    return [
        {
            "name": n, "api_key": f"key-{n}", "client_id": f"cid-{n}",
            "password": "pw", "totp_secret": "SECRET",
        }
        for n in names
    ]


def _patch_logins(pool: AngelAccountPool) -> dict[str, FakeClient]:
    """Replace each account's blocking login with an instant fake."""
    clients: dict[str, FakeClient] = {}
    for acct in pool._accounts:
        client = FakeClient(acct.name)
        clients[acct.name] = client
        acct._login_sync = lambda c=client: c
    return clients


def _fast_gates(pool: AngelAccountPool) -> None:
    """Remove rate-gate sleeping so tests don't wait on wall-clock spacing."""
    for acct in pool._accounts:
        acct.gate._min_interval = 0.0


# --- failover behaviour ---------------------------------------------------

@pytest.mark.asyncio
async def test_single_account_success_returns_result():
    pool = AngelAccountPool(_accounts("primary"))
    _patch_logins(pool)
    _fast_gates(pool)

    result = await pool.execute("op", lambda c: {"status": True, "who": c.name})

    assert result == {"status": True, "who": "primary"}


@pytest.mark.asyncio
async def test_throttle_fails_over_to_second_account():
    """The core requirement: account A throttled -> the call succeeds on B."""
    pool = AngelAccountPool(_accounts("primary", "secondary"), cooldown_seconds=60)
    _patch_logins(pool)
    _fast_gates(pool)

    seen: list[str] = []

    def fn(client):
        seen.append(client.name)
        if client.name == "primary":
            return {"status": False, "errorcode": "AB1021"}
        return {"status": True, "who": client.name}

    result = await pool.execute("getMarketData", fn)

    assert result["who"] == "secondary"
    assert seen == ["primary", "secondary"]


@pytest.mark.asyncio
async def test_throttled_account_is_parked_and_sticky():
    """After failover, later calls go straight to B without retrying A.

    Sticky (not round-robin) is what keeps a throttled account from being
    re-hit every other call while it is still cooling down.
    """
    pool = AngelAccountPool(_accounts("primary", "secondary"), cooldown_seconds=60)
    _patch_logins(pool)
    _fast_gates(pool)

    def fn(client):
        if client.name == "primary":
            return {"status": False, "errorcode": "AB1021"}
        return {"status": True, "who": client.name}

    await pool.execute("op", fn)   # trips the failover

    seen: list[str] = []

    def fn2(client):
        seen.append(client.name)
        return {"status": True}

    for _ in range(3):
        await pool.execute("op", fn2)

    assert seen == ["secondary"] * 3, "primary should stay parked"
    assert pool._accounts[0].cooling_until > time.monotonic()


@pytest.mark.asyncio
async def test_flips_back_when_second_account_throttles():
    """B throttled while A's cooldown has expired -> back to A."""
    pool = AngelAccountPool(_accounts("primary", "secondary"), cooldown_seconds=60)
    _patch_logins(pool)
    _fast_gates(pool)

    # Start on secondary with primary already cooled down again.
    pool._active = 1
    pool._accounts[0].cooling_until = 0.0

    seen: list[str] = []

    def fn(client):
        seen.append(client.name)
        if client.name == "secondary":
            return {"status": False, "errorcode": "AB1021"}
        return {"status": True, "who": client.name}

    result = await pool.execute("op", fn)

    assert result["who"] == "primary"
    assert seen == ["secondary", "primary"]


@pytest.mark.asyncio
async def test_all_accounts_throttled_raises_after_attempts():
    """Every account throttled: raise so the caller skips its cycle rather
    than reading the throttle reply as an empty result set."""
    pool = AngelAccountPool(_accounts("primary", "secondary"), cooldown_seconds=0)
    _patch_logins(pool)
    _fast_gates(pool)

    with pytest.raises(Exception) as err:
        await pool.execute("op", lambda c: {"status": False, "errorcode": "AB1021"})

    assert is_rate_limited(str(err.value)) or "rate-limited" in str(err.value)


@pytest.mark.asyncio
async def test_expired_session_relogins_and_succeeds():
    """AG8001 must trigger a re-login, not a failover."""
    pool = AngelAccountPool(_accounts("primary"))
    _patch_logins(pool)
    _fast_gates(pool)

    logins = {"n": 0}
    original = pool._accounts[0]._login_sync

    def counting_login():
        logins["n"] += 1
        return original()

    pool._accounts[0]._login_sync = counting_login

    state = {"first": True}

    def fn(client):
        if state["first"]:
            state["first"] = False
            return {"success": False, "errorCode": "AG8001"}
        return {"status": True, "who": client.name}

    result = await pool.execute("op", fn)

    assert result["status"] is True
    assert logins["n"] >= 2, "should have re-logged in after AG8001"
    assert pool._accounts[0].cooling_until == 0.0, "session expiry is not a throttle"


@pytest.mark.asyncio
async def test_non_throttle_exception_propagates_immediately():
    """A genuine bug must not be retried or silently swallowed."""
    pool = AngelAccountPool(_accounts("primary", "secondary"))
    _patch_logins(pool)
    _fast_gates(pool)

    calls = {"n": 0}

    def fn(_client):
        calls["n"] += 1
        raise ValueError("bad params")

    with pytest.raises(ValueError, match="bad params"):
        await pool.execute("op", fn)

    assert calls["n"] == 1, "non-throttle errors must not retry"


@pytest.mark.asyncio
async def test_missing_credentials_raises_actionable_error():
    pool = AngelAccountPool([])
    assert pool.configured is False
    with pytest.raises(RuntimeError, match="REPLAY_MODE"):
        await pool.execute("op", lambda c: {})


@pytest.mark.asyncio
async def test_gate_serialises_concurrent_callers():
    """Concurrent loops must not collectively burst past the per-minute budget.

    This is the guarantee that used to depend on each call site remembering to
    await the gate itself.
    """
    pool = AngelAccountPool(_accounts("primary"))
    _patch_logins(pool)
    for acct in pool._accounts:
        acct.gate._min_interval = 0.0
        acct.gate._minute.capacity = 5.0
        acct.gate._minute.tokens = 5.0
        acct.gate._minute.rate = 1000.0  # refill fast so the test is quick

    async def call(i):
        return await pool.execute("op", lambda c: {"status": True, "i": i})

    results = await asyncio.gather(*(call(i) for i in range(12)))

    assert len(results) == 12
    assert all(r["status"] for r in results)


def _drain(gate) -> None:
    """Empty a gate's per-minute bucket and stop it refilling."""
    gate._minute.tokens = 0.0
    gate._minute.rate = 0.0


@pytest.mark.asyncio
async def test_budget_low_is_false_while_any_account_has_headroom():
    """With two accounts, a drained primary must not make low-priority sweeps
    skip work when the secondary still has budget."""
    pool = AngelAccountPool(_accounts("primary", "secondary"))
    _patch_logins(pool)

    _drain(pool._accounts[0].gate)
    # secondary keeps its full per-minute bucket

    assert await pool.budget_low(threshold=40.0) is False

    _drain(pool._accounts[1].gate)
    assert await pool.budget_low(threshold=40.0) is True


@pytest.mark.asyncio
async def test_budget_low_ignores_parked_accounts():
    pool = AngelAccountPool(_accounts("primary", "secondary"), cooldown_seconds=60)
    _patch_logins(pool)

    _drain(pool._accounts[0].gate)
    # Secondary has budget on paper but is parked, so it cannot serve traffic.
    pool._accounts[1].park(60)

    assert await pool.budget_low(threshold=40.0) is True


@pytest.mark.asyncio
async def test_gate_hourly_bucket_caps_sustained_rate():
    """The hourly bucket is a hard ceiling under Angel's 5,000/hour cap."""
    from app.data.angel_pool import _RateGate

    gate = _RateGate(min_interval=0.0, max_per_min=1000, max_per_hour=3)
    for _ in range(3):
        await gate.wait()
    assert await gate.tokens_available() < 1.0


def test_default_pacing_stays_under_angel_hourly_cap():
    from app.data import angel_pool

    assert 3600 / angel_pool._MIN_REQUEST_INTERVAL <= 5000
    assert angel_pool._MAX_REQUESTS_PER_HOUR < 5000
