import asyncio
import json
import math

import pytest

from tests.helpers import create_account, login
from vaelor_server import config
from vaelor_server.net.validation import InvalidMessage, loads_strict_json


async def _connect_ws(client, username: str, access_level: int = config.ACCESS_PLAYER):
    account, character = await create_account(
        username,
        access_level=access_level,
        character_name=f"{username}_char",
    )
    data = await login(client, username)
    ws = await client.ws_connect(
        "/ws",
        headers={
            "Authorization": f"Bearer {data['token']}",
            "X-Character-Id": str(character.id),
        },
    )
    welcome = await _receive_json(ws)
    assert welcome["type"] == "welcome"
    return ws, account, character, data["token"]


async def _receive_json(ws, timeout: float = 2.0) -> dict:
    msg = await asyncio.wait_for(ws.receive(), timeout=timeout)
    assert msg.type.name == "TEXT", msg
    packet = loads_strict_json(msg.data)
    assert isinstance(packet, dict)
    return packet


async def _wait_for_chat(ws, text: str, timeout: float = 2.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        remaining = deadline - loop.time()
        assert remaining > 0, f"Не дождались chat_message {text!r}"
        packet = await _receive_json(ws, remaining)
        for event in packet.get("events") or []:
            if event.get("type") == "chat_message" and event.get("text") == text:
                return


async def _wait_for_ack(ws, player_id: str, ack: int, timeout: float = 3.0) -> dict:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        remaining = deadline - loop.time()
        assert remaining > 0, f"Не дождались ack >= {ack}"
        packet = await _receive_json(ws, remaining)
        players = packet.get("players")
        if isinstance(players, dict) and player_id in players:
            player_data = players[player_id]
            if isinstance(player_data, dict) and int(player_data.get("ack", -1)) >= ack:
                return player_data


@pytest.mark.parametrize(
    "raw",
    [
        "NaN",
        "Infinity",
        "-Infinity",
        "1e999",
        "-1e999",
        "[NaN]",
        '{"type":"intent","mx":NaN}',
    ],
)
def test_loads_strict_json_rejects_nonfinite_numbers(raw):
    with pytest.raises(InvalidMessage):
        loads_strict_json(raw)


async def test_ws_malformed_and_nonfinite_messages_do_not_crash_or_poison(client):
    ws, _, character, _ = await _connect_ws(client, "badinput")
    player_id = str(character.id)
    world = client.server.app["world"]
    player = world.players[player_id]

    invalid_messages = [
        "not json",
        "[]",
        "null",
        '"string"',
        '{"type":"intent","seq":1,"mx":NaN,"mz":0,"jump":false}',
        '{"type":"intent","seq":2,"mx":Infinity,"mz":0,"jump":false}',
        '{"type":"intent","seq":3,"mx":-Infinity,"mz":0,"jump":false}',
        '{"type":"intent","seq":4,"mx":1e999,"mz":0,"jump":false}',
        json.dumps({"type": "intent", "seq": 5, "mx": "0.5", "mz": 0}),
        json.dumps({"type": "intent", "seq": "x", "mx": 0, "mz": 0}),
        json.dumps({"type": "intent", "seq": 6, "mx": None, "mz": 0}),
        json.dumps({"type": "intent", "seq": 7, "mx": 2, "mz": 0}),
        json.dumps({"type": "intent", "seq": 8, "mx": 0, "mz": 0, "jump": "false"}),
        json.dumps(
            {"type": "intent", "seq": 9, "mx": 0, "mz": 0, "jump": False, "x": 1}
        ),
        json.dumps({"type": "intent", "seq": -1, "mx": 0, "mz": 0}),
        json.dumps({"type": "unknown"}),
        json.dumps({"type": 123}),
        json.dumps({"type": "chat_message", "text": "x" * 500}),
        json.dumps({"type": "chat_message", "text": ["hi"]}),
        json.dumps({"type": "interact_request", "object_id": 123}),
    ]
    for message in invalid_messages:
        await ws.send_str(message)

    # Соединение живо: следующее корректное сообщение обрабатывается.
    await ws.send_str(
        json.dumps({"type": "chat_message", "text": "marker-after-invalid"})
    )
    await _wait_for_chat(ws, "marker-after-invalid")
    assert not ws.closed

    assert player.last_seq == 0
    assert len(player.intents) == 0
    for value in (
        player.x,
        player.y,
        player.z,
        player.vx,
        player.vy,
        player.vz,
        player.yaw,
    ):
        assert math.isfinite(value)

    await ws.send_str(
        json.dumps({"type": "intent", "seq": 1, "mx": 0.5, "mz": 0.0, "jump": False})
    )
    player_data = await _wait_for_ack(ws, player_id, 1)
    assert player_data["ack"] >= 1
    for key in ("x", "y", "z", "yaw", "vx", "vy", "vz"):
        assert math.isfinite(player_data[key])

    for npc in world.npcs.values():
        assert all(math.isfinite(v) for v in (npc.x, npc.y, npc.z, npc.yaw))

    await ws.close()


async def test_spawn_rejects_nonfinite_and_out_of_range_coordinates(client):
    ws, _, _, _ = await _connect_ws(
        client, "observerspawn", access_level=config.ACCESS_OBSERVER
    )
    world = client.server.app["world"]

    for coords in (
        "nan 0 0",
        "inf 0 0",
        "-inf 0 0",
        "1e999 0 0",
        "1e309 0 0",
        "1000001 0 0",
    ):
        await ws.send_str(
            json.dumps({"type": "chat_message", "text": f"/spawn ghost {coords}"})
        )

    await ws.send_str(json.dumps({"type": "chat_message", "text": "spawn-check"}))
    await _wait_for_chat(ws, "spawn-check")
    assert "ghost" not in world.npcs

    await ws.send_str(
        json.dumps({"type": "chat_message", "text": "/spawn ghost 1.5 2.5 3.5"})
    )
    await _wait_for_chat(ws, "NPC ghost заспавнен")
    npc = world.npcs["ghost"]
    assert (npc.x, npc.y, npc.z) == (1.5, 2.5, 3.5)
    assert all(math.isfinite(v) for v in (npc.x, npc.y, npc.z))

    await ws.close()


async def test_http_rejects_bad_json_types_and_oversized_fields(client):
    await create_account("httpuser", character_name="httpchar")

    bad_login_bodies = [
        b"",
        b"[]",
        b"null",
        b'"string"',
        b"{bad",
        b'{"username":NaN,"password":"secret-password"}',
        b'{"username":"httpuser","password":Infinity}',
        b'{"username":"httpuser","password":1e999}',
        b'{"username":123,"password":"secret-password"}',
        json.dumps(
            {"username": "a" * (config.MAX_USERNAME_LENGTH + 1), "password": "x"}
        ).encode(),
        json.dumps(
            {
                "username": "httpuser",
                "password": "p" * (config.MAX_PASSWORD_LENGTH + 1),
            }
        ).encode(),
        b'{"username":"httpuser","password":"secret-password","extra":1}',
    ]
    for body in bad_login_bodies:
        response = await client.post(
            "/api/login",
            data=body,
            headers={"Content-Type": "application/json"},
        )
        assert response.status == 400, (body[:80], response.status)
        await response.read()

    data = await login(client, "httpuser")
    token = data["token"]
    headers = {"Authorization": f"Bearer {token}"}

    bad_character_bodies = [
        b"[]",
        b"null",
        b"{bad",
        b'{"name":NaN}',
        b'{"name":123}',
        b'{"name":"x"}',
        json.dumps({"name": "a" * 500}).encode(),
        b'{"name":"validname","extra":1}',
    ]
    for body in bad_character_bodies:
        response = await client.post(
            "/api/characters",
            data=body,
            headers={**headers, "Content-Type": "application/json"},
        )
        assert response.status == 400, (body[:80], response.status)
        await response.read()

    response = await client.get("/api/characters", headers=headers)
    assert response.status == 200
    payload = await response.json()
    assert [c["name"] for c in payload["characters"]] == ["httpchar"]

    for authorization in ("9" * 2000, "Bearer " + "a" * 2000):
        response = await client.get(
            "/api/characters", headers={"Authorization": authorization}
        )
        assert response.status == 401
        await response.read()

    response = await client.post(
        "/api/logout",
        data=b"[]",
        headers={**headers, "Content-Type": "application/json"},
    )
    assert response.status == 400
    await response.read()

    response = await client.post(
        "/api/logout",
        headers={**headers, "Content-Type": "application/json"},
        data=b"not json",
    )
    assert response.status == 400
    await response.read()

    response = await client.post(
        "/api/login",
        data=b'{"username":"' + b"a" * (config.MAX_HTTP_BODY_BYTES + 100) + b'"}',
        headers={"Content-Type": "application/json"},
    )
    assert response.status in {400, 413}
    await response.read()

    response = await client.post("/api/logout", headers=headers)
    assert response.status == 200
    await response.read()


async def test_ws_oversized_message_is_rejected_and_server_stays_alive(client):
    ws, _, _, _ = await _connect_ws(client, "bigmsg")
    await ws.send_str("x" * (config.MAX_WS_MESSAGE_BYTES + 100))

    closed = False
    for _ in range(200):
        try:
            msg = await ws.receive(timeout=0.05)
        except TimeoutError:
            if ws.closed:
                closed = True
                break
            continue
        if msg.type.name in {"CLOSE", "CLOSED", "ERROR"}:
            closed = True
            break
    await ws.close()
    assert closed or ws.closed

    ws2, _, _, _ = await _connect_ws(client, "bigmsg2")
    await ws2.send_str(json.dumps({"type": "chat_message", "text": "still-alive"}))
    await _wait_for_chat(ws2, "still-alive")
    await ws2.close()


async def test_ws_message_rate_limit_does_not_disconnect(client, monkeypatch):
    monkeypatch.setattr(config, "MAX_WS_MESSAGES_PER_SECOND", 2)
    ws, _, _, _ = await _connect_ws(client, "ratelimit")

    for index in range(5):
        await ws.send_str(json.dumps({"type": "chat_message", "text": f"rate-{index}"}))

    found_limit = False
    for _ in range(100):
        packet = await _receive_json(ws, timeout=1.0)
        if (
            packet.get("type") == "message_error"
            and packet.get("code") == "rate_limited"
        ):
            found_limit = True
            break
    assert found_limit
    assert not ws.closed

    await asyncio.sleep(1.05)
    await ws.send_str(json.dumps({"type": "chat_message", "text": "after-rate"}))
    await _wait_for_chat(ws, "after-rate")
    await ws.close()
