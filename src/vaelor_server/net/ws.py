import json
import math

from aiohttp import web

from .. import config
from ..database.uow import UnitOfWork
from ..state import NpcState, PlayerState, WorldState
from .auth import account_by_token, character_for_account
from .broadcast import Session
from .protocol import full_for_cells


async def _save_character_position(player_id: str, player: PlayerState) -> None:
    if not player_id.isdigit():
        return
    try:
        async with UnitOfWork() as uow:
            character = await uow.characters.get_by_id(int(player_id))
            if character is None:
                return
            await uow.characters.update(
                character,
                position_x=player.x,
                position_y=player.y,
                position_z=player.z,
            )
    except Exception as exc:
        print(f"Не удалось сохранить позицию {player_id}: {exc}")


async def _handle_intent(world: WorldState, session: Session, data: dict) -> None:
    player = world.players.get(session.player_id)
    if player is None:
        return

    mx = float(data.get("mx", 0.0))
    mz = float(data.get("mz", 0.0))
    length = math.hypot(mx, mz)
    if length > 1.0:
        mx, mz = mx / length, mz / length

    seq = int(data.get("seq", 0))
    if seq <= player.last_seq:
        return
    if player.intents and seq <= player.intents[-1][0]:
        return
    if len(player.intents) >= config.MAX_QUEUED_INTENTS:
        dropped = player.intents.popleft()
        player.last_seq = max(player.last_seq, dropped[0])
    player.intents.append((seq, mx, mz, bool(data.get("jump"))))


async def _handle_chat(world: WorldState, session: Session, data: dict) -> None:
    text = str(data.get("text", ""))[:300]
    player = world.players.get(session.player_id)

    if text.startswith("/spawn"):
        if player is None or player.access_level < config.ACCESS_GM:
            world.emit(
                {
                    "type": "interact_error",
                    "player_id": session.player_id,
                    "message": "Недостаточно прав",
                }
            )
            return
        parts = text.split()
        if len(parts) == 5:
            try:
                npc_id, x, y, z = (
                    parts[1],
                    float(parts[2]),
                    float(parts[3]),
                    float(parts[4]),
                )
            except ValueError:
                world.emit(
                    {
                        "type": "interact_error",
                        "message": "Использование: /spawn <id> <x> <y> <z>",
                    }
                )
                return
            world.npcs[npc_id] = NpcState(id=npc_id, x=x, y=y, z=z)
            world.emit(
                {
                    "type": "chat_message",
                    "player_id": "server",
                    "username": "server",
                    "text": f"NPC {npc_id} заспавнен",
                }
            )
            return
        world.emit(
            {
                "type": "interact_error",
                "message": "Использование: /spawn <id> <x> <y> <z>",
            }
        )
        return

    world.emit(
        {
            "type": "chat_message",
            "role": config.ROLE_TITLE.get(player.access_level, "")
            if player is not None
            else "",
            "player_id": session.player_id,
            "username": player.username if player is not None else "server",
            "text": text,
        }
    )


async def _handle_interact(world: WorldState, session: Session, data: dict) -> None:
    obj = world.objects.get(str(data.get("object_id", "")))
    player = world.players.get(session.player_id)

    if obj is None or not obj.active:
        world.emit(
            {
                "type": "interact_error",
                "player_id": session.player_id,
                "message": "Объект не найден или неактивен",
            }
        )
        return
    if player is None:
        return

    dist = math.dist(player.pos, (obj.x, obj.y, obj.z))
    if dist > config.INTERACT_RANGE:
        world.emit(
            {
                "type": "interact_error",
                "player_id": session.player_id,
                "message": "Слишком далеко",
            }
        )
        return

    obj.active = False
    world.emit(
        {
            "type": "interact_success",
            "object_id": obj.id,
            "player_id": session.player_id,
            "message": "Древний алтарь активируется. Вы чувствуете холод.",
        }
    )


async def handle_message(world: WorldState, session: Session, data: dict) -> None:
    msg_type = data.get("type")
    if msg_type == "intent":
        await _handle_intent(world, session, data)
    elif msg_type == "chat_message":
        await _handle_chat(world, session, data)
    elif msg_type == "interact_request":
        await _handle_interact(world, session, data)


async def websocket_handler(request: web.Request) -> web.StreamResponse:
    app = request.app
    world: WorldState = app["world"]
    sessions: dict = app["sessions"]

    account = await account_by_token(request.headers.get("Authorization"))
    if account is None:
        return web.Response(status=401, text="Unauthorized")

    character_id = request.headers.get("X-Character-Id") or request.query.get(
        "character_id"
    )
    character = await character_for_account(account.id, character_id)
    if character is None:
        return web.Response(status=400, text="Character required")

    player_id = str(character.id)
    if player_id in world.players:
        return web.Response(status=409, text="Character already in game")

    ws = web.WebSocketResponse()
    await ws.prepare(request)

    stored_pos = (
        character.position_x,
        character.position_y,
        character.position_z,
    )
    position = None if stored_pos == (0.0, 0.0, 0.0) else stored_pos
    player = world.add_player(
        player_id,
        character.name,
        account.access_level,
        position=position,
    )
    subscribed = world.grid.subscriptions(world.grid.cell_of(player.x, player.z))
    full = full_for_cells(world, subscribed)

    session = Session(
        ws=ws,
        player_id=player_id,
        subscribed=subscribed,
        last_sent=full,
    )

    await ws.send_json(
        {
            "type": "welcome",
            "player_id": player_id,
            "username": player.username,
            "tick": world.tick,
            "tick_rate": config.TICK_RATE,
            "movement": player.movement,
            "cells": [[cx, cz] for cx, cz in sorted(subscribed)],
            "players": full["players"],
            "npcs": full["npcs"],
            "objects": full["objects"],
        }
    )
    sessions[ws] = session
    print(f"Игрок {player.username} подключился.")

    try:
        async for msg in ws:
            if msg.type != web.WSMsgType.TEXT:
                continue
            try:
                data = json.loads(msg.data)
            except (ValueError, TypeError):
                continue
            if isinstance(data, dict):
                await handle_message(world, session, data)
    finally:
        sessions.pop(ws, None)
        player = world.players.pop(player_id, None)
        if player is not None:
            await _save_character_position(player_id, player)
        print(
            f"Игрок {player.username if player is not None else player_id} отключился."
        )

    return ws
