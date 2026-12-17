import asyncio
import json
import logging

from aiohttp import WSMsgType, web

from tests.helpers import create_account, login
from vaelor_server import config
from vaelor_server.net.broadcast import Session
from vaelor_server.net.validation import loads_strict_json
from vaelor_server.state import WorldState
from vaelor_server.world.grid import WorldGrid


async def _connect(client, username: str):
    account, character = await create_account(
        username, character_name=f"{username}_char"
    )
    token = (await login(client, username))["token"]
    ws = await client.ws_connect(
        "/ws",
        headers={
            "Authorization": f"Bearer {token}",
            "X-Character-Id": str(character.id),
        },
    )
    welcome = await ws.receive_json()
    assert welcome["type"] == "welcome"
    return ws, account, character, token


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


def test_session_outbox_coalesces_state_messages_and_events():
    session = Session(ws=object(), player_id="1")
    assert session.enqueue({"type": "delta", "tick": 1, "events": [{"n": 1}]})
    assert session.enqueue({"type": "delta", "tick": 2, "events": [{"n": 2}]})
    assert len(session.outbox) == 1
    queued = session.outbox[-1]
    assert queued["type"] == "delta"
    assert queued["tick"] == 2
    assert [event["n"] for event in queued["events"]] == [1, 2]
    assert session.has_queued_state()


def test_session_outbox_is_bounded():
    session = Session(ws=object(), player_id="1")
    for index in range(config.WS_MAX_OUTBOX_MESSAGES + 1):
        message = {"type": "chat_message", "text": str(index)}
        if index < config.WS_MAX_OUTBOX_MESSAGES:
            assert session.enqueue(message)
        else:
            assert not session.enqueue(message)
    assert session.closed


def test_world_events_list_is_bounded(monkeypatch):
    monkeypatch.setattr(config, "MAX_WORLD_EVENTS", 5)
    world = WorldState(WorldGrid())
    for index in range(20):
        world.emit({"type": "test", "n": index})
    assert len(world.events) == 5
    assert [event["n"] for event in world.events] == [15, 16, 17, 18, 19]


async def test_slow_client_does_not_block_broadcast_and_is_disconnected(
    client, monkeypatch
):
    monkeypatch.setattr(config, "WS_SEND_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(config, "WS_CLOSE_TIMEOUT_SECONDS", 0.1)

    fast_ws, _, fast_character, _ = await _connect(client, "fast9")
    slow_ws, _, slow_character, _ = await _connect(client, "slow9")
    app = client.server.app
    world = app["world"]
    sessions = app["sessions"]
    fast_id = str(fast_character.id)
    slow_id = str(slow_character.id)

    await _wait_until(
        lambda: (
            sum(
                1
                for session in sessions.values()
                if session.player_id in {fast_id, slow_id}
            )
            == 2
        )
    )
    slow_server_ws = next(
        ws for ws, session in sessions.items() if session.player_id == slow_id
    )

    real_send_str = web.WebSocketResponse.send_str
    slow_send_started = asyncio.Event()
    release_slow = asyncio.Event()

    async def patched_send_str(self, data, compress=None):
        if self is slow_server_ws:
            slow_send_started.set()
            await release_slow.wait()
        return await real_send_str(self, data, compress=compress)

    monkeypatch.setattr(web.WebSocketResponse, "send_str", patched_send_str)

    start_tick = world.tick
    await slow_ws.send_str(
        json.dumps({"type": "chat_message", "text": "trigger-slow-send"})
    )
    await fast_ws.send_str(
        json.dumps({"type": "chat_message", "text": "fast-while-slow-blocked"})
    )

    await asyncio.wait_for(slow_send_started.wait(), timeout=2.0)
    await _wait_for_chat(fast_ws, "fast-while-slow-blocked")
    # Тик-луп должен успеть уйти вперёд, пока медленная отправка заблокирована.
    await _wait_until(lambda: world.tick > start_tick + 2)
    assert not slow_ws.closed

    # Медленный клиент отключается по таймауту отправки.
    await _wait_until(
        lambda: (
            slow_id not in world.players
            and slow_server_ws not in sessions
            and not app["player_registry"].is_reserved(slow_id)
        ),
        timeout=3.0,
    )
    release_slow.set()

    # Быстрый клиент продолжает получать сообщения и тикать.
    await fast_ws.send_str(
        json.dumps({"type": "chat_message", "text": "fast-after-slow-gone"})
    )
    await _wait_for_chat(fast_ws, "fast-after-slow-gone")
    assert fast_id in world.players
    assert [session.player_id for session in sessions.values()] == [fast_id]
    assert not fast_ws.closed

    await fast_ws.close()
    await _wait_until(
        lambda: (
            fast_id not in world.players
            and not sessions
            and not app["player_registry"].is_reserved(fast_id)
        )
    )


async def test_idle_connection_is_dropped_by_receive_timeout(client, monkeypatch):
    monkeypatch.setattr(config, "WS_RECEIVE_TIMEOUT_SECONDS", 0.1)
    monkeypatch.setattr(config, "WS_CLOSE_TIMEOUT_SECONDS", 0.1)

    ws, _, character, _ = await _connect(client, "idle9")
    app = client.server.app
    world = app["world"]
    sessions = app["sessions"]
    player_id = str(character.id)

    await _wait_until(
        lambda: (
            player_id not in world.players
            and not sessions
            and not app["player_registry"].is_reserved(player_id)
        ),
        timeout=2.0,
    )
    await ws.close()


async def test_websocket_handler_returns_response_on_close(client, caplog):
    caplog.set_level(logging.ERROR)
    ws, _, character, _ = await _connect(client, "closer9")
    app = client.server.app
    world = app["world"]
    sessions = app["sessions"]
    player_id = str(character.id)

    await ws.close()
    await _wait_until(
        lambda: (
            player_id not in world.players
            and not sessions
            and not app["player_registry"].is_reserved(player_id)
        )
    )
    await asyncio.sleep(0.05)
    assert "Missing return statement on request handler" not in caplog.text
    assert (
        "AttributeError: 'NoneType' object has no attribute 'prepare'"
        not in caplog.text
    )
