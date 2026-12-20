"""Tests for the Account page: profile, plan resolution, password, admin gate."""

from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import update as sa_update

from app.core.plans import (
    PLAN_FREE,
    PLAN_PREMIUM,
    normalize_plan,
    plan_catalogue,
    resolve_plan_state,
)
from app.core.security import create_access_token, hash_password
from app.db import repository
from app.db.models import User
from app.db.session import dispose_engine
from app.main import app


@pytest.fixture(autouse=True)
def _clear_auth_override():
    """tests/test_sectorial_oi_api.py installs a module-level get_current_user
    override that never gets torn down. Account routes need the real User
    object, so drop any leaked override for these tests."""
    from app.api.routes.auth import get_current_user
    saved = app.dependency_overrides.pop(get_current_user, None)
    yield
    if saved is not None:
        app.dependency_overrides[get_current_user] = saved


@pytest.fixture(autouse=True)
async def cleanup_db_engine():
    yield
    await dispose_engine()


NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


# --- pure plan resolution (no DB) --------------------------------------------

def test_normalize_plan_defaults_to_free():
    assert normalize_plan(None) == PLAN_FREE
    assert normalize_plan("") == PLAN_FREE
    assert normalize_plan("nonsense") == PLAN_FREE
    assert normalize_plan("PREMIUM") == PLAN_PREMIUM


def test_free_plan_state_has_no_expiry_fields():
    st = resolve_plan_state(PLAN_FREE, None, None, now=NOW)
    assert st["plan"] == PLAN_FREE
    assert st["plan_label"] == "Free"
    assert st["is_paid"] is False
    assert st["status"] == "active"
    assert st["days_remaining"] is None
    assert st["can_upgrade"] is True
    # Free must NOT advertise the premium-only areas.
    locked = [f for f in st["features"] if not f["included"]]
    assert locked, "free plan should have at least one excluded feature"


def test_active_premium_reports_days_remaining_and_progress():
    started = NOW - timedelta(days=10)
    expires = NOW + timedelta(days=20)
    st = resolve_plan_state(PLAN_PREMIUM, started, expires, now=NOW)
    assert st["plan"] == PLAN_PREMIUM
    assert st["status"] == "active"
    assert st["is_paid"] is True
    assert st["days_remaining"] == 20
    assert st["total_days"] == 30
    assert st["elapsed_days"] == 10
    assert st["can_upgrade"] is False
    assert all(f["included"] for f in st["features"])


def test_expired_premium_falls_back_to_free():
    started = NOW - timedelta(days=40)
    expires = NOW - timedelta(days=1)
    st = resolve_plan_state(PLAN_PREMIUM, started, expires, now=NOW)
    assert st["status"] == "expired"
    assert st["plan"] == PLAN_FREE          # effective access drops back
    assert st["stored_plan"] == PLAN_PREMIUM
    assert st["days_remaining"] == 0
    assert st["can_upgrade"] is True


def test_premium_without_expiry_is_lifetime():
    st = resolve_plan_state(PLAN_PREMIUM, NOW - timedelta(days=5), None, now=NOW)
    assert st["status"] == "active"
    assert st["is_lifetime"] is True
    assert st["days_remaining"] is None


def test_naive_timestamps_are_treated_as_utc():
    """SQLite drops tzinfo on round-trip; resolution must not blow up."""
    st = resolve_plan_state(
        PLAN_PREMIUM,
        (NOW - timedelta(days=5)).replace(tzinfo=None),
        (NOW + timedelta(days=5)).replace(tzinfo=None),
        now=NOW,
    )
    assert st["status"] == "active"
    assert st["days_remaining"] == 5


def test_catalogue_rows_align_across_plans():
    cat = plan_catalogue()
    assert len(cat) >= 2
    keys = [[f["key"] for f in p["features"]] for p in cat]
    assert all(k == keys[0] for k in keys), "compare table needs aligned rows"


# --- API ----------------------------------------------------------------------

async def _ensure_user(uid: int, email: str, **kw) -> None:
    from app.db.session import init_models
    await init_models()
    sm = repository.get_sessionmaker()
    async with sm() as s:
        from sqlalchemy import select
        row = (await s.execute(select(User).where(User.id == uid))).scalar_one_or_none()
        if row is None:
            s.add(User(
                id=uid, email=email, name=kw.pop("name", "Test"),
                password_hash=kw.pop("password_hash", hash_password("oldpassword1")),
                is_active=True, created_at=datetime.now(timezone.utc), **kw,
            ))
        else:
            if kw:
                await s.execute(sa_update(User).where(User.id == uid).values(**kw))
        await s.commit()


def _hdr(uid: int, email: str) -> dict:
    return {"Authorization": f"Bearer {create_access_token(uid, email)}"}


@pytest.mark.asyncio
async def test_profile_returns_real_user_and_plan():
    await _ensure_user(501, "plan-free@example.com", plan="free", is_admin=False)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/account/profile", headers=_hdr(501, "plan-free@example.com"))
        assert r.status_code == 200
        body = r.json()
        assert body["user"]["id"] == 501
        assert body["user"]["email"] == "plan-free@example.com"
        # The old page showed "—" here because /auth/me never sent created_at.
        assert body["user"]["created_at"], "created_at must reach the Account page"
        assert body["plan"]["plan"] == "free"
        assert body["plan"]["is_paid"] is False


@pytest.mark.asyncio
async def test_profile_reflects_a_premium_row_from_the_db():
    await _ensure_user(
        502, "plan-premium@example.com",
        plan="premium",
        plan_started_at=datetime.now(timezone.utc) - timedelta(days=3),
        plan_expires_at=datetime.now(timezone.utc) + timedelta(days=27),
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/account/profile", headers=_hdr(502, "plan-premium@example.com"))
        assert r.status_code == 200
        plan = r.json()["plan"]
        assert plan["plan"] == "premium"
        assert plan["status"] == "active"
        assert plan["days_remaining"] is not None
        assert plan["can_upgrade"] is False


@pytest.mark.asyncio
async def test_profile_requires_auth():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        assert (await c.get("/api/account/profile")).status_code in (401, 403)


@pytest.mark.asyncio
async def test_plans_endpoint_returns_catalogue():
    await _ensure_user(503, "plans@example.com")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/account/plans", headers=_hdr(503, "plans@example.com"))
        assert r.status_code == 200
        plans = r.json()["plans"]
        assert {p["id"] for p in plans} == {"free", "premium"}


@pytest.mark.asyncio
async def test_change_password_rejects_a_wrong_current_password():
    await _ensure_user(504, "pw@example.com", password_hash=hash_password("oldpassword1"))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post(
            "/api/account/change-password",
            json={"current_password": "wrongpassword", "new_password": "brandnewpass9"},
            headers=_hdr(504, "pw@example.com"),
        )
        assert r.status_code == 400


@pytest.mark.asyncio
async def test_change_password_succeeds_and_persists():
    await _ensure_user(505, "pw2@example.com", password_hash=hash_password("oldpassword1"))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post(
            "/api/account/change-password",
            json={"current_password": "oldpassword1", "new_password": "brandnewpass9"},
            headers=_hdr(505, "pw2@example.com"),
        )
        assert r.status_code == 200

    from sqlalchemy import select
    from app.core.security import verify_password
    sm = repository.get_sessionmaker()
    async with sm() as s:
        row = (await s.execute(select(User).where(User.id == 505))).scalar_one()
        assert verify_password("brandnewpass9", row.password_hash)


@pytest.mark.asyncio
async def test_non_admin_cannot_change_the_system_ingestion_switch():
    """The switch is deployment-wide; a normal account must not flip it."""
    await _ensure_user(506, "normal@example.com", is_admin=False)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        h = _hdr(506, "normal@example.com")
        read = await c.get("/api/account/settings", headers=h)
        assert read.status_code == 200
        assert read.json()["can_edit"] is False

        write = await c.post(
            "/api/account/settings", json={"update_all_expiries": True}, headers=h
        )
        assert write.status_code == 403


@pytest.mark.asyncio
async def test_admin_can_change_the_system_ingestion_switch():
    await _ensure_user(507, "admin@example.com", is_admin=True)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        h = _hdr(507, "admin@example.com")
        assert (await c.get("/api/account/settings", headers=h)).json()["can_edit"] is True
        on = await c.post("/api/account/settings", json={"update_all_expiries": True}, headers=h)
        assert on.status_code == 200 and on.json()["update_all_expiries"] is True
        off = await c.post("/api/account/settings", json={"update_all_expiries": False}, headers=h)
        assert off.status_code == 200 and off.json()["update_all_expiries"] is False
