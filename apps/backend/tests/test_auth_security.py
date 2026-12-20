"""Security regression tests for login, sign-up, password reset and the
WebSocket feeds. Runs against a throwaway SQLite file with emails captured
in-process (nothing is sent)."""
from __future__ import annotations

import os
import tempfile

import pytest
from fastapi import Depends, FastAPI, WebSocket
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect


@pytest.fixture()
def client(monkeypatch):
    tmp = tempfile.mkdtemp()
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp}/auth.db")
    monkeypatch.setenv("DEV_BYPASS_OTP", "false")
    monkeypatch.setenv("OTP_RESEND_COOLDOWN_SECONDS", "0")
    monkeypatch.delenv("RENDER", raising=False)

    from app.core import config
    config.get_settings.cache_clear()

    from app.db import session as db_session
    db_session._engine = None
    db_session._sessionmaker = None

    from app.api.routes import auth
    for lim in (auth._login_limiter, auth._otp_limiter, auth._ip_auth_limiter, auth._ip_otp_limiter):
        lim._hits.clear()
    auth._unknown_fails.clear()

    sent: dict[str, list] = {"codes": [], "exists": []}

    async def fake_send(email, name, code, purpose="register"):
        sent["codes"].append((email, purpose, code))
        return True

    async def fake_exists(email):
        sent["exists"].append(email)
        return True

    monkeypatch.setattr(auth, "send_otp_email", fake_send)
    monkeypatch.setattr(auth, "send_account_exists_email", fake_exists)

    from app.main import _ws_authenticate

    from app.api.routes import account
    account._change_pw_limiter._hits.clear()

    app = FastAPI()
    app.include_router(auth.router, prefix="/api")
    app.include_router(account.router, prefix="/api")

    @app.on_event("startup")
    async def _startup():
        await db_session.init_models()

    @app.get("/api/protected")
    async def protected(user=Depends(auth.get_current_user)):
        return {"id": user.id}

    @app.get("/api/admin-only")
    async def admin_only(user=Depends(auth.require_admin)):
        return {"ok": True}

    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        if not await _ws_authenticate(sock):
            return
        await sock.send_text("hello")
        await sock.close()

    with TestClient(app, base_url="https://testserver") as c:
        c.sent = sent
        yield c

    config.get_settings.cache_clear()
    db_session._engine = None
    db_session._sessionmaker = None


EMAIL = "alice@example.com"
PASSWORD = "correct-horse-battery"


def _last_code(c, email, purpose):
    codes = [code for e, p, code in c.sent["codes"] if e == email and p == purpose]
    assert codes, f"no {purpose} code sent to {email}"
    return codes[-1]


def _register(c, email=EMAIL, password=PASSWORD):
    r = c.post("/api/auth/send-otp", json={"email": email, "purpose": "register"})
    assert r.status_code == 200, r.text
    code = _last_code(c, email, "register")
    r = c.post("/api/auth/register", json={"email": email, "password": password, "otp": code})
    assert r.status_code == 201, r.text
    return r.json()


def test_normal_signup_login_refresh_logout(client):
    data = _register(client)
    assert client.get("/api/protected", headers={"Authorization": f"Bearer {data['access_token']}"}).status_code == 200

    r = client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert r.status_code == 200
    assert client.post("/api/auth/refresh").status_code == 200


def test_protected_route_needs_token(client):
    assert client.get("/api/protected").status_code == 401
    assert client.get("/api/protected", headers={"Authorization": "Bearer junk"}).status_code == 401


def test_master_code_000000_is_rejected(client):
    client.post("/api/auth/send-otp", json={"email": EMAIL, "purpose": "register"})
    r = client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD, "otp": "000000"})
    assert r.status_code == 400


def test_code_is_single_use_and_purpose_scoped(client):
    client.post("/api/auth/send-otp", json={"email": EMAIL, "purpose": "register"})
    code = _last_code(client, EMAIL, "register")
    # A sign-up code can't reset a password.
    r = client.post("/api/auth/forget", json={"email": EMAIL, "otp": code, "new_password": "another-pass-1"})
    assert r.status_code == 400
    assert client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD, "otp": code}).status_code == 201
    # Reusing it fails.
    r = client.post("/api/auth/register", json={"email": "bob@example.com", "password": PASSWORD, "otp": code})
    assert r.status_code == 400


def test_send_otp_does_not_reveal_accounts(client):
    _register(client)
    a = client.post("/api/auth/send-otp", json={"email": EMAIL, "purpose": "register"})
    b = client.post("/api/auth/send-otp", json={"email": "nobody@example.com", "purpose": "register"})
    c = client.post("/api/auth/send-otp", json={"email": "nobody@example.com", "purpose": "forget"})
    assert a.status_code == b.status_code == c.status_code == 200
    assert a.json() == b.json() == c.json()
    # Existing account gets a notice, not a sign-up code; unknown email gets no reset code.
    assert client.sent["exists"] == [EMAIL]
    assert not [x for x in client.sent["codes"] if x[0] == "nobody@example.com" and x[1] == "forget"]


def test_register_existing_email_looks_like_bad_code(client):
    _register(client)
    r = client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD, "otp": "123456"})
    assert r.status_code == 400
    assert r.json()["detail"] == "Invalid or expired code."


def test_login_errors_are_identical(client):
    _register(client)
    wrong = client.post("/api/auth/login", json={"email": EMAIL, "password": "nope-nope"})
    unknown = client.post("/api/auth/login", json={"email": "ghost@example.com", "password": "nope-nope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_lockout_after_repeated_failures(client):
    _register(client)
    for _ in range(5):
        assert client.post("/api/auth/login", json={"email": EMAIL, "password": "wrong-pass"}).status_code == 401
    # Locked: even the right password is refused for now.
    r = client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert r.status_code == 429
    # Unknown emails lock the same way.
    for _ in range(5):
        client.post("/api/auth/login", json={"email": "ghost@example.com", "password": "wrong-pass"})
    assert client.post("/api/auth/login", json={"email": "ghost@example.com", "password": "x"}).status_code == 429


def test_password_equal_to_email_is_refused(client):
    client.post("/api/auth/send-otp", json={"email": EMAIL, "purpose": "register"})
    code = _last_code(client, EMAIL, "register")
    r = client.post("/api/auth/register", json={"email": EMAIL, "password": EMAIL, "otp": code})
    assert r.status_code == 400


def test_weak_or_bad_input_rejected(client):
    assert client.post("/api/auth/send-otp", json={"email": "not-an-email", "purpose": "register"}).status_code == 422
    assert client.post("/api/auth/send-otp", json={"email": EMAIL, "purpose": "admin"}).status_code == 422
    r = client.post("/api/auth/login", json={"email": {"$ne": None}, "password": {"$ne": None}})
    assert r.status_code == 422
    r = client.post("/api/auth/register", json={"email": EMAIL, "password": "short", "otp": "12a456"})
    assert r.status_code == 422


def test_logout_revokes_refresh_token(client):
    _register(client)
    token = client.cookies.get("refresh_token")
    assert token
    assert client.post("/api/auth/logout").status_code == 200
    client.cookies.set("refresh_token", token, path="/api/auth")
    assert client.post("/api/auth/refresh").status_code == 401


def test_password_reset_ends_old_sessions(client):
    data = _register(client)
    old_access = data["access_token"]
    old_refresh = client.cookies.get("refresh_token")

    client.post("/api/auth/send-otp", json={"email": EMAIL, "purpose": "forget"})
    code = _last_code(client, EMAIL, "forget")
    r = client.post("/api/auth/forget", json={"email": EMAIL, "otp": code, "new_password": "a-brand-new-pass"})
    assert r.status_code == 200

    assert client.get("/api/protected", headers={"Authorization": f"Bearer {old_access}"}).status_code == 401
    client.cookies.set("refresh_token", old_refresh, path="/api/auth")
    assert client.post("/api/auth/refresh").status_code == 401
    assert client.post("/api/auth/login", json={"email": EMAIL, "password": "a-brand-new-pass"}).status_code == 200


def test_admin_route_needs_admin(client):
    data = _register(client)
    r = client.get("/api/admin-only", headers={"Authorization": f"Bearer {data['access_token']}"})
    assert r.status_code == 403


def test_websocket_requires_token(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_text('{"action":"auth","token":"junk"}')
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_text()
        assert exc.value.code == 4401

    data = _register(client)
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"action": "auth", "token": data["access_token"]})
        assert ws.receive_text() == "hello"


def test_refresh_token_cannot_be_used_as_access_token(client):
    _register(client)
    refresh = client.cookies.get("refresh_token")
    assert client.get("/api/protected", headers={"Authorization": f"Bearer {refresh}"}).status_code == 401


def test_change_password_ends_other_sessions_but_keeps_this_one(client):
    data = _register(client)
    old_access = data["access_token"]
    hdr = {"Authorization": f"Bearer {old_access}"}
    r = client.post("/api/account/change-password", headers=hdr,
                    json={"current_password": PASSWORD, "new_password": EMAIL})
    assert r.status_code == 400   # password == email refused
    r = client.post("/api/account/change-password", headers=hdr,
                    json={"current_password": PASSWORD, "new_password": "fresh-new-pass-9"})
    assert r.status_code == 200, r.text
    assert client.get("/api/protected", headers=hdr).status_code == 401
    new_hdr = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.get("/api/protected", headers=new_hdr).status_code == 200
    assert client.post("/api/auth/refresh").status_code == 200


def test_change_password_guessing_is_limited(client):
    data = _register(client)
    hdr = {"Authorization": f"Bearer {data['access_token']}"}
    codes = [client.post("/api/account/change-password", headers=hdr,
                         json={"current_password": "guess-wrong", "new_password": "whatever-123"}).status_code
             for _ in range(6)]
    assert codes[:5] == [400] * 5 and codes[5] == 429
