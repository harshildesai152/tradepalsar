"""Tests for 'Update All Expiries (Last 2 Months)' switch and nearest-expiry resolution."""

from datetime import date, datetime, timedelta
import pytest
from httpx import AsyncClient, ASGITransport

from app.core.app_settings import (
    is_update_all_expiries_enabled,
    set_update_all_expiries_enabled,
    load_settings_from_db,
)
from app.services.oi_expiries import resolve_target_expiries, _expiry_sort_key
from app.db import repository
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


class DummySource:
    """Mock Angel One data source returning mock available expiries."""

    def __init__(self, expiries_by_index=None):
        self.expiries_by_index = expiries_by_index or {
            "NIFTY 50": ["24SEP2026", "29SEP2026", "06OCT2026", "13OCT2026", "29OCT2026", "26NOV2026"],
            "BANK NIFTY": ["25SEP2026", "30SEP2026", "07OCT2026", "28OCT2026"],
            "SENSEX": ["25SEP2026", "02OCT2026", "09OCT2026", "30OCT2026"],
            "FIN NIFTY": ["29SEP2026", "06OCT2026", "13OCT2026"],
            "MIDCPNIFTY": ["28SEP2026", "05OCT2026", "12OCT2026"],
        }

    async def get_available_expiries(self, index: str) -> list[str]:
        return self.expiries_by_index.get(index, [])


@pytest.mark.asyncio
async def test_switch_off_returns_only_nearest_expiry():
    """Switch OFF: resolve_target_expiries must return ONLY nearest upcoming expiry."""
    await set_update_all_expiries_enabled(False)
    assert not is_update_all_expiries_enabled()

    source = DummySource()
    target_nifty = await resolve_target_expiries(source, "NIFTY 50")
    assert len(target_nifty) == 1
    # Today is 2026-09-24, so 24SEP2026 is nearest valid expiry
    assert target_nifty[0] == "24SEP2026"

    target_bank = await resolve_target_expiries(source, "BANK NIFTY")
    assert len(target_bank) == 1
    assert target_bank[0] == "25SEP2026"


@pytest.mark.asyncio
async def test_switch_on_returns_configured_2_month_expiries():
    """Switch ON: resolve_target_expiries must return all expiries in the 2-month range."""
    await set_update_all_expiries_enabled(True)
    assert is_update_all_expiries_enabled()

    source = DummySource()
    target_nifty = await resolve_target_expiries(source, "NIFTY 50")
    assert len(target_nifty) > 1
    assert "24SEP2026" in target_nifty
    assert "29SEP2026" in target_nifty
    assert "06OCT2026" in target_nifty
    assert "29OCT2026" in target_nifty

    # Cleanup
    await set_update_all_expiries_enabled(False)


@pytest.mark.asyncio
async def test_expiry_auto_advances_when_current_expiry_passes(monkeypatch):
    """When current expiry passes (today > current_expiry), nearest selection auto-advances."""
    await set_update_all_expiries_enabled(False)

    source = DummySource({
        "NIFTY 50": ["24SEP2026", "29SEP2026", "06OCT2026", "13OCT2026"]
    })

    import app.services.oi_expiries as oi_exp_mod

    # Patch _expiry_sort_key or datetime in oi_expiries
    class FakeDateTime:
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 9, 25, 10, 0, 0)

        @classmethod
        def strptime(cls, date_string, format_spec):
            return datetime.strptime(date_string, format_spec)

    monkeypatch.setattr(oi_exp_mod, "datetime", FakeDateTime)

    target = await resolve_target_expiries(source, "NIFTY 50")
    assert len(target) == 1
    # Should automatically skip expired 24SEP2026 and pick 29SEP2026
    assert target[0] == "29SEP2026"


@pytest.mark.asyncio
async def test_setting_persists_in_db():
    """Verify that toggle value persists in system_settings DB table."""
    await set_update_all_expiries_enabled(True)
    val_in_db = await repository.get_system_setting("update_all_expiries_last_2_months")
    assert val_in_db == "true"

    # Reset cache and reload from DB to simulate server restart
    from app.core.app_settings import _settings_cache, SETTING_UPDATE_ALL_EXPIRIES
    _settings_cache[SETTING_UPDATE_ALL_EXPIRIES] = "false"
    await load_settings_from_db()
    assert is_update_all_expiries_enabled() is True

    # Revert to False and test
    await set_update_all_expiries_enabled(False)
    val_in_db_off = await repository.get_system_setting("update_all_expiries_last_2_months")
    assert val_in_db_off == "false"


@pytest.mark.asyncio
async def test_supported_indexes_nearest_expiry():
    """Verify all supported indexes (NIFTY 50, BANK NIFTY, SENSEX, FIN NIFTY, MIDCPNIFTY) resolve properly."""
    await set_update_all_expiries_enabled(False)
    source = DummySource()
    supported = ["NIFTY 50", "BANK NIFTY", "SENSEX", "FIN NIFTY", "MIDCPNIFTY"]

    for idx in supported:
        target = await resolve_target_expiries(source, idx)
        assert len(target) == 1, f"Failed for {idx}"
        assert isinstance(target[0], str)


@pytest.mark.asyncio
async def test_account_settings_api_endpoints():
    """Verify GET and POST /api/account/settings endpoints."""
    from app.core.security import create_access_token
    from app.db.models import User

    # Mock user token for auth dependency
    token = create_access_token(1, "testuser@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # GET initial settings
        resp = await client.get("/api/account/settings", headers=headers)
        if resp.status_code == 401:
            # Create test user in DB if user does not exist
            sm = repository.get_sessionmaker()
            async with sm() as s:
                u = User(id=1, email="testuser@example.com", name="Test", password_hash="hash", is_active=True, is_admin=True, created_at=datetime.now())
                s.add(u)
                await s.commit()
            resp = await client.get("/api/account/settings", headers=headers)

        assert resp.status_code == 200
        data = resp.json()
        assert "update_all_expiries" in data

        # Writing the system switch is admin-only -> make sure the row is admin.
        sm = repository.get_sessionmaker()
        async with sm() as s:
            from sqlalchemy import update as sa_update
            await s.execute(sa_update(User).where(User.id == 1).values(is_admin=True))
            await s.commit()

        # POST update setting to ON
        post_resp = await client.post(
            "/api/account/settings",
            json={"update_all_expiries": True},
            headers=headers,
        )
        assert post_resp.status_code == 200
        assert post_resp.json()["update_all_expiries"] is True
        assert is_update_all_expiries_enabled() is True

        # POST update setting back to OFF
        post_resp_off = await client.post(
            "/api/account/settings",
            json={"update_all_expiries": False},
            headers=headers,
        )
        assert post_resp_off.status_code == 200
        assert post_resp_off.json()["update_all_expiries"] is False
        assert is_update_all_expiries_enabled() is False


@pytest.mark.asyncio
async def test_angel_one_api_request_reduction():
    """Verify that when switch is OFF, target expiries fetched per index is 1 vs multiple when ON."""
    source = DummySource()
    supported_indices = ["NIFTY 50", "BANK NIFTY", "SENSEX", "FIN NIFTY", "MIDCPNIFTY"]

    # Switch OFF
    await set_update_all_expiries_enabled(False)
    total_off_expiries = 0
    for index in supported_indices:
        t = await resolve_target_expiries(source, index)
        total_off_expiries += len(t)

    assert total_off_expiries == len(supported_indices)  # Exactly 1 per index = 5 total expiries

    # Switch ON
    await set_update_all_expiries_enabled(True)
    total_on_expiries = 0
    for index in supported_indices:
        t = await resolve_target_expiries(source, index)
        total_on_expiries += len(t)

    assert total_on_expiries > total_off_expiries  # e.g., 20+ expiries when ON
    # Reset switch to OFF
    await set_update_all_expiries_enabled(False)


@pytest.mark.asyncio
async def test_list_tradable_expiries_api_respects_switch():
    """Verify that GET /api/oi/index/expiries respects the ON/OFF setting."""
    from app.services.oi_expiries import list_tradable_expiries
    source = DummySource()

    # When OFF -> list_tradable_expiries returns 1 expiry per index
    await set_update_all_expiries_enabled(False)
    expiries_off = await list_tradable_expiries(source)
    assert len(expiries_off["NIFTY 50"]) == 1

    # When ON -> list_tradable_expiries returns all 2-month expiries per index
    await set_update_all_expiries_enabled(True)
    expiries_on = await list_tradable_expiries(source)
    assert len(expiries_on["NIFTY 50"]) > 1

    # Reset setting to OFF
    await set_update_all_expiries_enabled(False)


