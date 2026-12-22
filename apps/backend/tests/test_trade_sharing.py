"""Trade Sharing: access control, roles, invitations, shares and live prices."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select, update

from app.api.routes import trade_sharing as ts
from app.core.security import create_access_token
from app.db import models
from app.db.session import dispose_engine, get_sessionmaker, init_models
from app.main import app

API = "/api/trade-sharing"
PEOPLE = {801: "owner", 802: "asha", 803: "bala", 804: "outsider"}


def _email(uid):
    return f"ts-{PEOPLE[uid]}@example.com"


@pytest.fixture
async def api(monkeypatch):
    """Client factory: api(uid) -> request function acting as that user."""
    from app.api.routes.auth import get_current_user
    saved = app.dependency_overrides.pop(get_current_user, None)
    saved_orch = getattr(app.state, "orchestrator", None)
    app.state.orchestrator = SimpleNamespace(
        instruments=[SimpleNamespace(symbol="RELIANCE", name="Reliance Industries"),
                     SimpleNamespace(symbol="TCS", name="Tata Consultancy")],
        last_prices={"RELIANCE": 1530.0},          # TCS has no price yet
        pct_changes={"RELIANCE": 1.234},
        indices={"NIFTY 50": {"ltp": 26000.0, "pct_change": -0.4}},
    )
    for lim in (ts._post_limiter, ts._invite_limiter, ts._join_limiter):
        lim._hits.clear()
    sent = []

    async def fake_email(to, inviter, group, link, code, days):
        sent.append({"to": to, "link": link, "code": code})
        return True
    monkeypatch.setattr(ts, "send_group_invite_email", fake_email)

    await init_models()
    old = datetime.now(timezone.utc) - timedelta(days=30)
    async with get_sessionmaker()() as s:
        for t in (models.ChatRoomInvite, models.ChatRoomMember, models.ChatMessage, models.ChatRoom,
                  models.JournalLeg, models.JournalTrade):
            await s.execute(delete(t))
        await s.execute(delete(models.User).where(models.User.id.in_([*PEOPLE, 850])))
        s.add_all([models.User(id=uid, email=_email(uid), name=n.title(), password_hash="x",
                               is_active=True, created_at=old) for uid, n in PEOPLE.items()])
        await s.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        def as_user(uid, email=None):
            hdr = {"Authorization": f"Bearer {create_access_token(uid, email or _email(uid))}"}

            async def call(method, path, status=None, **kw):
                url = path if path.startswith("/api/") else API + path
                r = await c.request(method, url, headers=hdr, **kw)
                if status is not None:
                    assert r.status_code == status, r.text
                return r.json()
            return call
        as_user.sent = sent
        as_user.anon = c
        yield as_user
    app.state.orchestrator = saved_orch
    if saved is not None:
        app.dependency_overrides[get_current_user] = saved
    await dispose_engine()


async def _group(api, *members):
    return (await api(801)("POST", "/groups", 201, json={"name": "Alpha", "member_ids": list(members)}))["id"]


EQUITY = {"symbol": "reliance", "side": "BUY", "entry": 1500, "stop_loss": 1470, "target": 1560}


async def test_every_route_needs_login(api):
    for route in ts.router.routes:
        method = next(iter(route.methods))
        path = route.path.replace("{user_id}", "1").replace("{message_id}", "1") \
            .replace("{invite_id}", "1").replace("{room_id}", "ts_x")
        r = await api.anon.request(method, path, json={})
        assert r.status_code == 401, (method, path, r.status_code)


async def test_outsider_cannot_see_or_touch_a_group(api):
    rid = await _group(api, 802)
    mid = (await api(801)("POST", f"/rooms/{rid}/trades", 201, json=EQUITY))["id"]
    out = api(804)
    for method, path, body in [
        ("GET", f"/rooms/{rid}/messages", None), ("GET", f"/rooms/{rid}/live", None),
        ("GET", f"/rooms/{rid}/members", None), ("POST", f"/rooms/{rid}/messages", {"text": "hi"}),
        ("POST", f"/rooms/{rid}/trades", EQUITY), ("POST", f"/rooms/{rid}/read", {"last_id": 1}),
        ("POST", f"/rooms/{rid}/members", {"user_id": 804}),
        ("POST", f"/rooms/{rid}/invites", {"email": "x@example.com"}),
        ("PATCH", f"/rooms/{rid}", {"name": "Mine"}), ("DELETE", f"/rooms/{rid}", None),
        ("PATCH", f"/rooms/{rid}/members/804", {"role": "admin"}),
        ("DELETE", f"/rooms/{rid}/members/802", None), ("DELETE", f"/rooms/{rid}/messages/{mid}", None),
    ]:
        await out(method, path, 404, json=body)
    assert (await out("GET", "/overview", 200))["rooms"] == []


async def test_old_chat_api_cannot_read_or_write_private_rooms(api):
    rid = await _group(api, 802)
    await api(804)("GET", f"/api/chat/messages?room_id={rid}", 403)
    await api(801)("POST", "/api/chat/messages", 403, json={"room_id": rid, "content": "x", "type": "text"})
    # ordinary rooms keep working exactly as before
    await api(804)("POST", "/api/chat/messages", 201, json={"room_id": "general", "content": "x", "type": "text"})
    assert len(await api(804)("GET", "/api/chat/messages?room_id=general", 200)) == 1


async def test_polling_unread_and_removal(api):
    rid = await _group(api, 802)
    owner, asha = api(801), api(802)
    first = await owner("POST", f"/rooms/{rid}/messages", 201, json={"text": " hello "})
    assert first["text"] == "hello" and first["mine"]
    trade = await owner("POST", f"/rooms/{rid}/trades", 201, json=EQUITY)
    ov = await asha("GET", "/overview", 200)
    assert ov["unread_total"] == 2 and ov["rooms"][0]["last_preview"] == "BUY RELIANCE"
    assert (await owner("GET", "/overview", 200))["unread_total"] == 0   # own posts never unread

    new = await asha("GET", f"/rooms/{rid}/messages?after_id={first['id']}", 200)
    assert trade["id"] in [m["id"] for m in new["messages"]]
    assert not new["messages"][-1]["mine"] and not new["messages"][-1]["can_remove"]
    await asha("POST", f"/rooms/{rid}/read", 200, json={"last_id": 10**6})
    assert (await asha("GET", "/overview", 200))["unread_total"] == 0

    await asha("DELETE", f"/rooms/{rid}/messages/{trade['id']}", 403)
    await owner("DELETE", f"/rooms/{rid}/messages/{trade['id']}", 200)
    poll = await asha("GET", f"/rooms/{rid}/messages?after_id={trade['id']}", 200)
    assert trade["id"] in poll["removed_ids"]
    async with get_sessionmaker()() as s:
        row = (await s.execute(select(models.ChatMessage).where(models.ChatMessage.id == trade["id"]))).scalar_one()
        assert row.signal_data is None and row.content == ""


async def test_older_pages(api):
    rid = await _group(api)
    owner = api(801)
    ids = [(await owner("POST", f"/rooms/{rid}/messages", 201, json={"text": str(i)}))["id"] for i in range(5)]
    page = await owner("GET", f"/rooms/{rid}/messages?limit=2", 200)
    assert [m["id"] for m in page["messages"]] == ids[3:] and page["has_more"]
    page = await owner("GET", f"/rooms/{rid}/messages?limit=3&before_id={ids[3]}", 200)
    assert [m["id"] for m in page["messages"]] == ids[:3] and not page["has_more"]


async def test_roles(api):
    rid = await _group(api, 802, 803)
    owner, asha, bala = api(801), api(802), api(803)
    await asha("PATCH", f"/rooms/{rid}/members/803", 403, json={"role": "viewer"})
    await owner("PATCH", f"/rooms/{rid}/members/803", 200, json={"role": "viewer"})
    await bala("GET", f"/rooms/{rid}/messages", 200)
    await bala("POST", f"/rooms/{rid}/messages", 403, json={"text": "no"})
    await bala("POST", f"/rooms/{rid}/trades", 403, json=EQUITY)

    await owner("PATCH", f"/rooms/{rid}/members/802", 200, json={"role": "admin"})
    await asha("POST", f"/rooms/{rid}/members", 403, json={"user_id": 804, "role": "admin"})
    await asha("POST", f"/rooms/{rid}/members", 201, json={"user_id": 804})
    await asha("POST", f"/rooms/{rid}/members", 409, json={"user_id": 804})
    await asha("DELETE", f"/rooms/{rid}/members/801", 403)      # nobody removes the owner
    await asha("PATCH", f"/rooms/{rid}/members/802", 403, json={"role": "member"})
    await asha("DELETE", f"/rooms/{rid}", 403)
    await asha("DELETE", f"/rooms/{rid}/members/804", 200)
    await api(804)("GET", f"/rooms/{rid}/messages", 404)        # access ends at once

    await owner("DELETE", f"/rooms/{rid}/members/801", 400)     # owner closes instead
    await bala("DELETE", f"/rooms/{rid}/members/803", 200)      # leave
    await owner("DELETE", f"/rooms/{rid}", 200)
    await owner("GET", f"/rooms/{rid}/messages", 404)


async def test_member_emails_only_shown_to_managers(api):
    rid = await _group(api, 802)
    assert all(m["email"] for m in (await api(801)("GET", f"/rooms/{rid}/members", 200))["members"])
    seen = (await api(802)("GET", f"/rooms/{rid}/members", 200))["members"]
    assert [m["email"] for m in seen if not m["is_me"]] == [None]


async def test_direct_chat_is_single_and_private(api):
    a = (await api(801)("POST", "/direct", 200, json={"user_id": 802}))["id"]
    assert (await api(802)("POST", "/direct", 200, json={"user_id": 801}))["id"] == a
    await api(801)("POST", f"/rooms/{a}/trades", 201, json=EQUITY)
    ov = await api(802)("GET", "/overview", 200)
    assert ov["rooms"][0]["name"] == "Owner" and ov["unread_total"] == 1
    await api(803)("GET", f"/rooms/{a}/messages", 404)
    await api(801)("POST", f"/rooms/{a}/members", 403, json={"user_id": 803})
    await api(801)("DELETE", f"/rooms/{a}/members/801", 400)
    await api(801)("POST", "/direct", 400, json={"user_id": 801})
    await api(801)("POST", "/direct", 404, json={"user_id": 999999})


async def test_invite_existing_user_accept_and_decline(api):
    rid = await _group(api)
    owner = api(801)
    res = await owner("POST", f"/rooms/{rid}/invites", 201, json={"email": _email(802).upper(), "role": "viewer"})
    assert res["email_sent"] and api.sent[0]["to"] == _email(802) and "#invite=" in res["link"]
    assert (await api(803)("GET", "/overview", 200))["invites"] == []
    await api(803)("POST", f"/invites/{res['id']}/accept", 404)
    await api(803)("POST", "/join", 404, json={"code": res["code"]})     # code is tied to the email
    inv = (await api(802)("GET", "/overview", 200))["invites"][0]
    assert inv["group"] == "Alpha" and inv["invited_by"] == "Owner"
    await api(802)("POST", f"/invites/{inv['id']}/accept", 200)
    assert (await api(802)("GET", f"/rooms/{rid}/messages", 200))["role"] == "viewer"
    await owner("POST", f"/rooms/{rid}/invites", 409, json={"email": _email(802)})

    two = await owner("POST", f"/rooms/{rid}/invites", 201, json={"email": _email(803)})
    await api(803)("POST", f"/invites/{two['id']}/decline", 200)
    await api(803)("POST", f"/invites/{two['id']}/accept", 404)


async def test_invite_expiry_cancel_and_sender_losing_rights(api):
    rid = await _group(api, 802)
    owner = api(801)
    a = await owner("POST", f"/rooms/{rid}/invites", 201, json={"email": _email(803)})
    async with get_sessionmaker()() as s:
        await s.execute(update(models.ChatRoomInvite).values(
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=1)))
        await s.commit()
    await api(803)("POST", f"/invites/{a['id']}/accept", 404)
    b = await owner("POST", f"/rooms/{rid}/invites", 201, json={"email": _email(803)})
    await api(803)("POST", "/join", 404, json={"code": a["code"]})       # re-invite kills the old code
    await owner("DELETE", f"/rooms/{rid}/invites/{b['id']}", 200)
    await api(803)("POST", "/join", 404, json={"code": b["code"]})

    await owner("PATCH", f"/rooms/{rid}/members/802", 200, json={"role": "admin"})
    c = await api(802)("POST", f"/rooms/{rid}/invites", 201, json={"email": _email(803)})
    await api(802)("POST", f"/rooms/{rid}/invites", 403, json={"email": "z@example.com", "role": "admin"})
    await owner("DELETE", f"/rooms/{rid}/members/802", 200)
    await api(803)("POST", "/join", 404, json={"code": c["code"]})


async def test_account_registered_after_the_invite_needs_the_code(api):
    rid = await _group(api)
    res = await api(801)("POST", f"/rooms/{rid}/invites", 201, json={"email": "ts-new@example.com"})
    async with get_sessionmaker()() as s:
        s.add(models.User(id=850, email="ts-new@example.com", name="New", password_hash="x", is_active=True,
                          created_at=datetime.now(timezone.utc) + timedelta(seconds=5)))
        await s.commit()
    new = api(850, "ts-new@example.com")
    assert (await new("GET", "/overview", 200))["invites"] == []
    await new("POST", f"/invites/{res['id']}/accept", 404)
    await new("POST", "/join", 200, json={"code": res["code"]})
    await new("GET", f"/rooms/{rid}/messages", 200)


async def test_manual_trade_validation_and_live_price(api):
    rid = await _group(api)
    owner = api(801)

    async def share(status, **kw):
        return await owner("POST", f"/rooms/{rid}/trades", status, json={**EQUITY, **kw})
    ok = await share(201)
    assert ok["trade"]["symbol"] == "RELIANCE" and ok["trade"]["risk_reward"] == 2.0
    sell = await share(201, side="SELL", stop_loss=1520, target=1450)
    await share(400, symbol="FAKE")
    await share(400, stop_loss=1510)
    await share(400, target=1490)
    await share(400, side="SELL")
    await share(422, entry=-1)
    await share(400, instrument="OPTION")
    await share(400, symbol="NIFTY 50")
    opt = await share(201, symbol="NIFTY 50", instrument="OPTION", contract="26000 CE", entry=120,
                      stop_loss=90, target=180)
    nop = await share(201, symbol="TCS")

    live = (await owner("GET", f"/rooms/{rid}/live", 200))["trades"]
    assert live[str(ok["id"])] == {"cmp": 1530.0, "change_pct": 1.23, "underlying": False,
                                   "move_pct": 2.0, "progress_pct": 66.7}
    assert live[str(sell["id"])]["move_pct"] == -2.0
    assert live[str(sell["id"])]["zone"] == "At or beyond stop loss"
    assert live[str(opt["id"])] == {"cmp": 26000.0, "change_pct": -0.4, "underlying": True}
    assert str(nop["id"]) not in live      # no price known -> nothing shown, never invented
    found = (await owner("GET", "/symbols?q=rel", 200))["symbols"]
    assert found == [{"symbol": "RELIANCE", "name": "Reliance Industries", "is_index": False,
                      "cmp": 1530.0, "change_pct": 1.23}]


async def test_journal_trade_is_own_only_and_hides_position(api):
    rid = await _group(api, 802)
    leg = {"datetime": "2026-12-21T10:00:00+05:30"}
    created = await api(801)("POST", "/api/journal/trades", 201, json={
        "market": "STOCK", "symbol": "TCS", "direction": "LONG", "target": 4300, "stopLoss": 3900,
        "legs": [{**leg, "action": "BUY", "qty": 10, "price": 4000},
                 {**leg, "action": "BUY", "qty": 30, "price": 4040}]})
    tid = str(created["data"]["trade"]["id"])
    body = {"source": "journal", "source_id": tid}
    await api(802)("POST", f"/rooms/{rid}/trades", 404, json=body)       # someone else's journal
    t = (await api(801)("POST", f"/rooms/{rid}/trades", 201, json=body))["trade"]
    assert t["entry"] == 4030.0 and t["status"] == "OPEN" and t["side"] == "BUY"
    assert "quantity" not in t and "pnl" not in t
    t = (await api(801)("POST", f"/rooms/{rid}/trades", 201, json={**body, "include_position": True}))["trade"]
    assert t["quantity"] == 40


async def test_send_rate_limit(api):
    rid = await _group(api)
    for _ in range(30):
        await api(801)("POST", f"/rooms/{rid}/messages", 201, json={"text": "x"})
    await api(801)("POST", f"/rooms/{rid}/messages", 429, json={"text": "x"})
