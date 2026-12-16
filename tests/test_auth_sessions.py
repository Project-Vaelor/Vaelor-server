from datetime import timedelta

import pytest
from aiohttp import WSServerHandshakeError

from tests.helpers import create_account, login
from vaelor_server.config import SESSION_TTL
from vaelor_server.database.models import SessionsModel
from vaelor_server.database.security import hash_session_token
from vaelor_server.database.uow import UnitOfWork
from vaelor_server.timeutils import ensure_utc, utcnow


async def test_login_returns_random_token_and_stores_only_hash(client):
    account, _ = await create_account("alice")
    data = await login(client, "alice")
    token = data["token"]

    assert isinstance(token, str)
    assert token != str(account.id)
    assert not token.isdigit()
    assert len(token) >= 32

    async with UnitOfWork() as uow:
        session = await uow.sessions.get_by_token_hash(hash_session_token(token))
        assert session is not None
        assert session.account_id == account.id
        assert session.token_hash != token
        assert session.token_hash == hash_session_token(token)
        assert session.revoked_at is None
        ttl = ensure_utc(session.expires_at) - ensure_utc(session.created_at)
        assert abs(ttl - SESSION_TTL) < timedelta(seconds=5)

    response = await client.get(
        "/api/characters", headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status == 200


async def test_numeric_and_unknown_tokens_are_rejected(client):
    account, _ = await create_account("bob")

    for header in (
        str(account.id),
        f"Bearer {account.id}",
        "Bearer ",
        "Bearer unknown-token",
        "Basic dXNlcjpwYXNz",
    ):
        response = await client.get(
            "/api/characters", headers={"Authorization": header}
        )
        assert response.status == 401, header

    response = await client.get("/api/characters")
    assert response.status == 401


async def test_expired_session_is_rejected(client):
    await create_account("carol")
    token = (await login(client, "carol"))["token"]

    async with UnitOfWork() as uow:
        session = await uow.sessions.get_by_token_hash(hash_session_token(token))
        await uow.sessions.update(session, expires_at=utcnow() - timedelta(seconds=1))

    response = await client.get(
        "/api/characters", headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status == 401


async def test_logout_revokes_current_session(client):
    await create_account("dave")
    token = (await login(client, "dave"))["token"]
    headers = {"Authorization": f"Bearer {token}"}

    response = await client.post("/api/logout", headers=headers)
    assert response.status == 200
    assert (await response.json())["ok"] is True

    response = await client.get("/api/characters", headers=headers)
    assert response.status == 401

    response = await client.post("/api/logout", headers=headers)
    assert response.status == 401


async def test_logout_all_revokes_every_session(client):
    await create_account("erin")
    first = (await login(client, "erin"))["token"]
    second = (await login(client, "erin"))["token"]

    response = await client.post(
        "/api/logout",
        headers={"Authorization": f"Bearer {first}"},
        json={"all": True},
    )
    assert response.status == 200

    for token in (first, second):
        response = await client.get(
            "/api/characters", headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status == 401


async def test_revoked_session_is_rejected_in_db(client):
    await create_account("frank")
    token = (await login(client, "frank"))["token"]

    async with UnitOfWork() as uow:
        session = await uow.sessions.get_by_token_hash(hash_session_token(token))
        await uow.sessions.update(session, revoked_at=utcnow())

    response = await client.get(
        "/api/characters", headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status == 401


async def test_cannot_access_or_delete_other_account_character(client):
    _, alice_char = await create_account("alice2", character_name="alice2_char")
    bob_account, bob_char = await create_account("bob2", character_name="bob_char")
    alice_token = (await login(client, "alice2"))["token"]
    alice_headers = {"Authorization": f"Bearer {alice_token}"}

    response = await client.delete(
        f"/api/characters/{bob_char.id}", headers=alice_headers
    )
    assert response.status == 404

    async with UnitOfWork() as uow:
        assert await uow.characters.get_by_id(bob_char.id) is not None
        assert bob_account.id == bob_char.account_id

    with pytest.raises(WSServerHandshakeError) as exc:
        await client.ws_connect(
            "/ws",
            headers={
                "Authorization": f"Bearer {alice_token}",
                "X-Character-Id": str(bob_char.id),
            },
        )
    assert exc.value.status == 400

    assert alice_char.account_id != bob_account.id


async def test_websocket_requires_valid_bearer_session(client):
    await create_account("grace", character_name="grace_char")
    data = await login(client, "grace")
    token = data["token"]

    async with UnitOfWork() as uow:
        characters = await uow.characters.list_by_account(1)
        character_id = characters[0].id

    for header in (None, "1", f"Bearer {1}"):
        headers = {"X-Character-Id": str(character_id)}
        if header is not None:
            headers["Authorization"] = header
        with pytest.raises(WSServerHandshakeError) as exc:
            await client.ws_connect("/ws", headers=headers)
        assert exc.value.status == 401

    ws = await client.ws_connect(
        "/ws",
        headers={
            "Authorization": f"Bearer {token}",
            "X-Character-Id": str(character_id),
        },
    )
    welcome = await ws.receive_json()
    assert welcome["type"] == "welcome"
    await ws.close()

    await client.post("/api/logout", headers={"Authorization": f"Bearer {token}"})
    with pytest.raises(WSServerHandshakeError) as exc:
        await client.ws_connect(
            "/ws",
            headers={
                "Authorization": f"Bearer {token}",
                "X-Character-Id": str(character_id),
            },
        )
    assert exc.value.status == 401


async def test_sessions_table_has_no_plaintext_tokens(client):
    await create_account("heidi")
    tokens = [(await login(client, "heidi"))["token"] for _ in range(2)]

    async with UnitOfWork() as uow:
        sessions = await uow.sessions.get_all(limit=100)
        assert len(sessions) == 2
        for session in sessions:
            assert isinstance(session, SessionsModel)
            assert session.token_hash not in tokens
            assert session.token_hash in {hash_session_token(t) for t in tokens}
