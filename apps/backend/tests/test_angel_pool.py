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
        for g in acct.gates.values():
            g._min_interval = 0.0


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
    """After failover, later calls go straight to B without retrying A:
    a throttled account is not re-hit while it is still cooling down."""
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



# --- router: before-the-limit rotation (Dec 2026) -------------------------

@pytest.mark.asyncio
async def test_calls_rotate_across_all_accounts():
    """With every account healthy, consecutive calls spread over all of them
    instead of sticking to the first one until it is throttled."""
    pool = AngelAccountPool(_accounts("a1", "a2", "a3", "a4"))
    _patch_logins(pool)
    seen: list[str] = []

    def fn(client):
        seen.append(client.name)
        return {"status": True}

    for _ in range(8):
        await pool.execute("getMarketData", fn)

    assert set(seen) == {"a1", "a2", "a3", "a4"}
    assert max(seen.count(n) for n in set(seen)) <= 3


@pytest.mark.asyncio
async def test_account_near_its_budget_is_skipped_before_the_limit():
    """An account with >80% of the endpoint budget used gets no new work
    while another account has room -- the switch happens BEFORE the limit."""
    pool = AngelAccountPool(_accounts("a1", "a2"))
    _patch_logins(pool)
    _fast_gates(pool)
    hot = pool._accounts[0].gates["quote"]
    hot._minute.tokens = hot._minute.capacity * 0.1  # 90% used
    hot._minute.rate = 0.0
    seen: list[str] = []

    def fn(client):
        seen.append(client.name)
        return {"status": True}

    for _ in range(4):
        await pool.execute("getMarketData", fn)

    assert seen == ["a2"] * 4


@pytest.mark.asyncio
async def test_throttle_cools_only_that_endpoint():
    """A quote throttle on one account must not block its candle budget."""
    pool = AngelAccountPool(_accounts("a1"), cooldown_seconds=60)
    _patch_logins(pool)
    _fast_gates(pool)

    with pytest.raises(RuntimeError):
        await pool.execute("getMarketData", lambda c: {"status": False, "errorcode": "AB1021"},
                           retry_on_rate_limit=False)

    acct = pool._accounts[0]
    now = time.monotonic()
    assert not acct.is_available(now, "quote")
    assert acct.is_available(now, "candle")
    assert acct.is_reduced(now + 61, "quote")
    assert await pool.execute("getCandleData", lambda c: {"status": True}) == {"status": True}


@pytest.mark.asyncio
async def test_access_denied_pauses_endpoint_on_every_account_without_hopping():
    pool = AngelAccountPool(_accounts("a1", "a2"), access_denied_pause=120)
    _patch_logins(pool)
    _fast_gates(pool)
    calls = {"n": 0}

    def fn(_client):
        calls["n"] += 1
        raise RuntimeError("Couldn't parse: b'<HTML><HEAD><TITLE>Access Denied</TITLE></HEAD>'")

    with pytest.raises(RuntimeError, match="access denied"):
        await pool.execute("getMarketData", fn)

    assert calls["n"] == 1, "an IP-level block must not be retried on other accounts"
    now = time.monotonic()
    assert all(not a.is_available(now, "quote") for a in pool._accounts)
    assert all(a.is_available(now, "candle") for a in pool._accounts)


@pytest.mark.asyncio
async def test_deadline_raises_instead_of_waiting_past_it():
    from app.data.angel_pool import DeadlineExceeded

    pool = AngelAccountPool(_accounts("a1"), cooldown_seconds=60)
    _patch_logins(pool)
    pool._accounts[0].park(60, "quote")

    with pytest.raises(DeadlineExceeded):
        await pool.execute("getMarketData", lambda c: {"status": True},
                           deadline=time.monotonic() + 1.0)


@pytest.mark.asyncio
async def test_priority_lock_serves_urgent_waiters_first():
    from app.data.angel_pool import _PriorityLock

    lock = _PriorityLock()
    await lock.acquire(3)
    order: list[int] = []

    async def waiter(p):
        await lock.acquire(p)
        order.append(p)
        lock.release()

    tasks = [asyncio.create_task(waiter(p)) for p in (4, 3, 1, 0)]
    await asyncio.sleep(0)
    lock.release()
    await asyncio.gather(*tasks)
    assert order == [0, 1, 3, 4]


@pytest.mark.asyncio
async def test_snapshot_masks_client_ids_and_counts_calls():
    pool = AngelAccountPool(_accounts("a1"))
    _patch_logins(pool)
    await pool.execute("getMarketData", lambda c: {"status": True})
    snap = pool.snapshot()
    acct = snap["accounts"][0]
    assert acct["endpoints"]["quote"]["ok"] == 1
    assert acct["endpoints"]["quote"]["last_minute"] == 1
    assert "password" not in str(snap) and "totp" not in str(snap)


def test_request_log_drains_completed_minutes_only():
    from app.data.angel_pool import _Stats

    stats = _Stats()
    past = int(time.time() // 60) - 1
    stats._minutes[(past, "a1", "quote", "ok")] = [10.0, 20.0, 30.0]
    stats.record("a1", "quote", "ok", 5.0)  # current minute: stays
    rows = stats.drain_minutes()
    assert len(rows) == 1
    assert rows[0]["count"] == 3 and rows[0]["account"] == "a1" and rows[0]["p95_ms"] == 30.0
    assert stats.drain_minutes() == []


@pytest.mark.asyncio
async def test_identical_concurrent_calls_share_one_request():
    pool = AngelAccountPool(_accounts("a1"))
    _patch_logins(pool)
    calls = {"n": 0}

    def fn(_client):
        calls["n"] += 1
        time.sleep(0.05)
        return {"status": True}

    results = await asyncio.gather(*(
        pool.execute("getMarketData", fn, dedupe_key=("FULL", "NSE", "1")) for _ in range(5)
    ))
    assert calls["n"] == 1 and all(r == {"status": True} for r in results)


@pytest.mark.asyncio
async def test_failed_login_takes_account_out_of_rotation_only():
    pool = AngelAccountPool(_accounts("a1", "a2"))
    _patch_logins(pool)
    _fast_gates(pool)

    def bad_login():
        raise RuntimeError("Angel login failed: invalid totp")

    pool._accounts[0]._login_sync = bad_login
    seen: list[str] = []

    def fn(client):
        seen.append(client.name)
        return {"status": True}

    for _ in range(3):
        await pool.execute("getMarketData", fn)
    assert seen == ["a2"] * 3
    assert pool._accounts[0].auth_status == "auth_failed"
    assert not pool._accounts[0].is_available(time.monotonic(), "quote")


@pytest.mark.asyncio
async def test_long_waiting_low_priority_is_not_starved():
    from app.data.angel_pool import _PriorityLock

    lock = _PriorityLock()
    await lock.acquire(0)
    order: list[str] = []

    async def waiter(name, p):
        await lock.acquire(p)
        order.append(name)
        lock.release()

    old = asyncio.create_task(waiter("backfill", 4))
    await asyncio.sleep(0)
    # Pretend the backfill has waited 3 minutes.
    for seq in list(lock._enqueued):
        lock._enqueued[seq] -= 180
    fresh = asyncio.create_task(waiter("index-oi", 1))
    await asyncio.sleep(0)
    lock.release()
    await asyncio.gather(old, fresh)
    assert order == ["backfill", "index-oi"]


# --- budget share: a heavy workload can never starve the other pages -------

@pytest.mark.asyncio
async def test_budget_share_caps_a_workload_and_leaves_the_rest_free():
    from app.data.angel_pool import angel_budget_share

    pool = AngelAccountPool(_accounts("a1", "a2"), endpoint_limits={"quote": (0.0, 4, 100)},
                            min_interval=0.0, max_per_min=100, max_per_hour=1000)
    _patch_logins(pool)
    seen: list[str] = []

    def fn(client):
        seen.append(client.name)
        return {"status": True}

    async def capped():
        with angel_budget_share("stock_oi", 0.5):
            await pool.execute("getMarketData", fn)

    # share 0.5 of 4/min = 2 per account -> 4 calls go at once, spread over both accounts
    for _ in range(4):
        await asyncio.wait_for(capped(), 1.0)
    assert sorted(seen) == ["a1", "a1", "a2", "a2"]
    # the 5th capped call must wait for its share to refill ...
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(capped(), 0.5)
    # ... while the other half of every account is still free for other pages
    for _ in range(4):
        await asyncio.wait_for(pool.execute("getMarketData", fn), 1.0)


@pytest.mark.asyncio
async def test_budget_share_is_shared_by_every_caller_of_the_same_workload():
    from app.data.angel_pool import angel_budget_share

    pool = AngelAccountPool(_accounts("a1"), endpoint_limits={"quote": (0.0, 10, 100)},
                            min_interval=0.0, max_per_min=100, max_per_hour=1000)
    _patch_logins(pool)
    ok = lambda c: {"status": True}  # noqa: E731
    with angel_budget_share("stock_oi", 0.3):          # 3/min for the whole workload
        for _ in range(3):
            await asyncio.wait_for(pool.execute("getMarketData", ok), 1.0)
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(pool.execute("getMarketData", ok), 0.5)
    with angel_budget_share("other_job", 0.3):         # a different workload has its own share
        await asyncio.wait_for(pool.execute("getMarketData", ok), 1.0)
