import asyncio
import json

import pytest
from aiohttp import WSMsgType, WSServerHandshakeError, web

from tests.helpers import create_account, login
from vaelor_server.database.uow import UnitOfWork
from vaelor_server.net import ws as ws_module
from vaelor_server.net.validation import loads_strict_json


async def _player_session(client, username: str):
    account, character = await create_account(
        username, character_name=f"{username}_char"
    )
    token = (await login(client, username))["token"]
    headers = {
        "Authorization": f"Bearer {token}",
        "X-Character-Id": str(character.id),
    }
    return account, character, token, headers


async def _wait_until(predicate, timeout: float = 2.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() >= deadline:
            raise AssertionError("Условие не выполнилось вовремя")
        await asyncio.sleep(0.01)


async def _wait_for_chat(ws, text: str, timeout: float = 2.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        remaining = deadline - loop.time()
        assert remaining > 0, f"Не дождались chat_message {text!r}"
        msg = await ws.receive(timeout=remaining)
        assert msg.type == WSMsgType.TEXT, msg
        packet = loads_strict_json(msg.data)
        for event in packet.get("events") or []:
            if event.get("type") == "chat_message" and event.get("text") == text:
                return


async def test_failed_welcome_rolls_back_player_and_allows_reconnect(
    client, monkeypatch
):
    _, character, _, headers = await _player_session(client, "ghost8")
    app = client.server.app
    world = app["world"]
    sessions = app["sessions"]
    registry = app["player_registry"]
    player_id = str(character.id)

    saved: list[str] = []
    real_save = ws_module._save_character_position

    async def recording_save(pid: str, player) -> None:
        saved.append(pid)
        await real_save(pid, player)

    monkeypatch.setattr(ws_module, "_save_character_position", recording_save)

    original_send_str = web.WebSocketResponse.send_str
    failed = False

    async def fail_first_send(self, data, compress=None):
        nonlocal failed
        if not failed:
            failed = True
            raise ConnectionResetError("welcome failed")
        return await original_send_str(self, data, compress=compress)

    monkeypatch.setattr(web.WebSocketResponse, "send_str", fail_first_send)

    try:
        first = await client.ws_connect("/ws", headers=headers)
    except WSServerHandshakeError:
        first = None
    if first is not None:
        message = await first.receive(timeout=2.0)
        assert message.type != WSMsgType.TEXT
        await first.close()

    await _wait_until(
        lambda: (
            player_id not in world.players
            and not registry.is_reserved(player_id)
            and not sessions
        )
    )
    assert saved == [player_id]

    second = await client.ws_connect("/ws", headers=headers)
    welcome = await second.receive_json()
    assert welcome["type"] == "welcome"
    assert welcome["player_id"] == player_id
    assert list(world.players) == [player_id]
    assert len(sessions) == 1

    await second.close()
    await _wait_until(
        lambda: (
            player_id not in world.players
            and not registry.is_reserved(player_id)
            and not sessions
        )
    )


async def test_concurrent_connect_creates_only_one_session(client, monkeypatch):
    _, character, _, headers = await _player_session(client, "race8")
    app = client.server.app
    world = app["world"]
    sessions = app["sessions"]
    registry = app["player_registry"]
    player_id = str(character.id)

    first_in_prepare = asyncio.Event()
    release_first = asyncio.Event()
    original_prepare = web.WebSocketResponse.prepare
    calls = 0

    async def delayed_prepare(self, request):
        nonlocal calls
        calls += 1
        if calls == 1:
            first_in_prepare.set()
            await release_first.wait()
        return await original_prepare(self, request)

    monkeypatch.setattr(web.WebSocketResponse, "prepare", delayed_prepare)

    first_task = asyncio.create_task(client.ws_connect("/ws", headers=headers))
    await asyncio.wait_for(first_in_prepare.wait(), timeout=2.0)
    assert registry.is_reserved(player_id)
    assert player_id not in world.players

    with pytest.raises(WSServerHandshakeError) as exc:
        await client.ws_connect("/ws", headers=headers)
    assert exc.value.status == 409

    release_first.set()
    first = await asyncio.wait_for(first_task, timeout=2.0)
    welcome = await first.receive_json()
    assert welcome["type"] == "welcome"
    assert list(world.players) == [player_id]
    assert len(sessions) == 1

    await first.close()
    await _wait_until(
        lambda: (
            player_id not in world.players
            and not registry.is_reserved(player_id)
            and not sessions
        )
    )

    again = await client.ws_connect("/ws", headers=headers)
    welcome_again = await again.receive_json()
    assert welcome_again["type"] == "welcome"
    assert list(world.players) == [player_id]
    await again.close()
    await _wait_until(
        lambda: (
            player_id not in world.players
            and not registry.is_reserved(player_id)
            and not sessions
        )
    )


async def test_delete_online_character_returns_conflict_without_ghost(client):
    _, character, token, headers = await _player_session(client, "online8")
    app = client.server.app
    world = app["world"]
    sessions = app["sessions"]
    player_id = str(character.id)

    ws = await client.ws_connect("/ws", headers=headers)
    welcome = await ws.receive_json()
    assert welcome["type"] == "welcome"

    response = await client.delete(
        f"/api/characters/{character.id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status == 409
    body = await response.json()
    assert "в игре" in body["error"]

    async with UnitOfWork() as uow:
        assert await uow.characters.get_by_id(character.id) is not None
    assert player_id in world.players
    assert len(sessions) == 1
    assert not ws.closed

    await ws.send_str(
        json.dumps({"type": "chat_message", "text": "alive-after-delete"})
    )
    await _wait_for_chat(ws, "alive-after-delete")

    await ws.close()
    await _wait_until(
        lambda: (
            player_id not in world.players
            and not app["player_registry"].is_reserved(player_id)
            and not sessions
        )
    )


async def test_delete_conflicts_with_connection_in_progress(client, monkeypatch):
    _, character, token, headers = await _player_session(client, "pending8")
    app = client.server.app
    world = app["world"]
    player_id = str(character.id)

    in_prepare = asyncio.Event()
    release = asyncio.Event()
    original_prepare = web.WebSocketResponse.prepare

    async def delayed_prepare(self, request):
        if not in_prepare.is_set():
            in_prepare.set()
            await release.wait()
        return await original_prepare(self, request)

    monkeypatch.setattr(web.WebSocketResponse, "prepare", delayed_prepare)

    connect_task = asyncio.create_task(client.ws_connect("/ws", headers=headers))
    await asyncio.wait_for(in_prepare.wait(), timeout=2.0)

    response = await client.delete(
        f"/api/characters/{character.id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status == 409
    async with UnitOfWork() as uow:
        assert await uow.characters.get_by_id(character.id) is not None
    assert player_id not in world.players

    release.set()
    ws = await asyncio.wait_for(connect_task, timeout=2.0)
    welcome = await ws.receive_json()
    assert welcome["type"] == "welcome"
    assert player_id in world.players
    await ws.close()
    await _wait_until(
        lambda: (
            player_id not in world.players
            and not app["player_registry"].is_reserved(player_id)
        )
    )


async def test_delete_offline_character_after_disconnect(client):
    _, character, token, headers = await _player_session(client, "offline8")
    app = client.server.app
    world = app["world"]
    player_id = str(character.id)

    ws = await client.ws_connect("/ws", headers=headers)
    welcome = await ws.receive_json()
    assert welcome["type"] == "welcome"
    await ws.close()
    await _wait_until(
        lambda: (
            player_id not in world.players
            and not app["player_registry"].is_reserved(player_id)
            and not app["sessions"]
        )
    )

    response = await client.delete(
        f"/api/characters/{character.id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status == 200
    async with UnitOfWork() as uow:
        assert await uow.characters.get_by_id(character.id) is None


async def test_new_session_waits_for_old_save_and_saves_own_position(
    client, monkeypatch
):
    _, character, _, headers = await _player_session(client, "owner8")
    app = client.server.app
    world = app["world"]
    sessions = app["sessions"]
    registry = app["player_registry"]
    player_id = str(character.id)

    first = await client.ws_connect("/ws", headers=headers)
    welcome = await first.receive_json()
    assert welcome["type"] == "welcome"
    player = world.players[player_id]
    player.x, player.y, player.z = 12.5, 2.0, -7.25

    save_started = asyncio.Event()
    release_save = asyncio.Event()
    second_save_done = asyncio.Event()
    real_save = ws_module._save_character_position
    first_save = False

    async def blocked_save(pid: str, old_player) -> None:
        nonlocal first_save
        if pid == player_id and not first_save:
            first_save = True
            save_started.set()
            await release_save.wait()
            await real_save(pid, old_player)
            return
        await real_save(pid, old_player)
        if pid == player_id:
            second_save_done.set()

    monkeypatch.setattr(ws_module, "_save_character_position", blocked_save)

    close_task = asyncio.create_task(first.close())
    await asyncio.wait_for(save_started.wait(), timeout=2.0)
    assert player_id not in world.players

    async def connect_and_receive_welcome():
        ws = await client.ws_connect("/ws", headers=headers)
        welcome_packet = await ws.receive_json()
        return ws, welcome_packet

    second_task = asyncio.create_task(connect_and_receive_welcome())
    await asyncio.sleep(0.05)
    assert not second_task.done()
    assert player_id not in world.players

    release_save.set()
    second, second_welcome = await asyncio.wait_for(second_task, timeout=2.0)
    assert second_welcome["type"] == "welcome"
    await asyncio.wait_for(close_task, timeout=2.0)

    new_player = world.players[player_id]
    assert (new_player.x, new_player.y, new_player.z) == (12.5, 2.0, -7.25)
    new_player.x, new_player.y, new_player.z = -4.5, 3.0, 9.75

    await second.close()
    await _wait_until(
        lambda: (
            player_id not in world.players
            and not registry.is_reserved(player_id)
            and not sessions
        )
    )

    async with UnitOfWork() as uow:
        stored = await uow.characters.get_by_id(character.id)
        assert stored is not None
        assert (stored.position_x, stored.position_y, stored.position_z) == (
            -4.5,
            3.0,
            9.75,
        )
