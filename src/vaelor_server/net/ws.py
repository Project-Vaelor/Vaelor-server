import asyncio
import contextlib
import math
import traceback

from aiohttp import web
from pydantic import ValidationError

from vaelor_server.schemas.messages import (
    ChatMessage,
    IntentMessage,
    InteractRequest,
    SpawnCommand,
    TeleportCommand,
)

from .. import config
from ..persistence import save_character_position
from ..state import NpcState, PlayerState, WorldState
from .auth import account_by_token, character_for_account
from .broadcast import Session
from .player_sessions import PlayerSessionRegistry
from .protocol import full_for_cells
from .validation import (
    InvalidMessage,
    MessageValidationError,
    dumps_strict_json,
    loads_strict_json,
)

MESSAGE_SCHEMAS = {
    "intent": IntentMessage,
    "chat_message": ChatMessage,
    "interact_request": InteractRequest,
}


def _format_error(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        errors = exc.errors(include_url=False)
        if errors:
            first = errors[0]
            location = ".".join(str(part) for part in first.get("loc", ()))
            message = str(first.get("msg", "Некорректное значение"))
            return f"{location}: {message}" if location else message
    return str(exc) or "Некорректное сообщение"


async def _send_ws_error(ws: web.WebSocketResponse, code: str, message: str) -> None:
    with contextlib.suppress(Exception):
        await ws.send_str(
            dumps_strict_json(
                {"type": "message_error", "code": code, "message": message}
            )
        )


async def _save_character_position(player_id: str, player: PlayerState) -> None:
    await save_character_position(player_id, player)


async def _finish_session(
    *,
    ws,
    registry: PlayerSessionRegistry,
    player_id: str,
    player: PlayerState | None,
    slot_lock: asyncio.Lock,
    reservation: object,
    lock_held: bool,
    session: Session | None = None,
) -> None:
    need_lock = player is not None or lock_held
    lock_acquired = lock_held
    if player is not None:
        registry.mark_finishing(player_id, reservation)
    try:
        if need_lock:
            if not lock_acquired:
                await slot_lock.acquire()
                lock_acquired = True
            if player is not None:
                await _save_character_position(player_id, player)
    finally:
        if lock_acquired:
            registry.release(player_id, reservation)
            slot_lock.release()
        else:
            registry.release(player_id, reservation)
        registry.cleanup(player_id)
        if session is not None:
            await session.stop()
        if not ws.closed:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(
                    ws.close(drain=False),
                    timeout=config.WS_CLOSE_TIMEOUT_SECONDS,
                )


async def _run_cleanup(coro) -> None:
    task = asyncio.ensure_future(coro)
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            if task.cancelled():
                raise
            cancelled = True
    if task.cancelled():
        raise asyncio.CancelledError
    task.result()
    if cancelled:
        raise asyncio.CancelledError


async def _handle_intent(
    world: WorldState, session: Session, message: IntentMessage
) -> None:
    player = world.players.get(session.player_id)
    if player is None:
        return

    mx = message.mx
    mz = message.mz
    if not (math.isfinite(mx) and math.isfinite(mz)):
        return
    length = math.hypot(mx, mz)
    if length > 1.0:
        mx, mz = mx / length, mz / length

    seq = message.seq
    if seq <= player.last_seq:
        return
    if player.intents and seq <= player.intents[-1][0]:
        return

    received_tick = world.tick
    while (
        player.intents
        and received_tick - player.intents[0][4] > config.MAX_INTENT_AGE_TICKS
    ):
        dropped = player.intents.popleft()
        player.last_seq = max(player.last_seq, dropped[0])
    if len(player.intents) >= config.MAX_QUEUED_INTENTS:
        dropped = player.intents.popleft()
        player.last_seq = max(player.last_seq, dropped[0])
    player.intents.append((seq, mx, mz, message.jump, received_tick))


async def _handle_chat(
    world: WorldState, session: Session, message: ChatMessage
) -> None:
    text = message.text
    player = world.players.get(session.player_id)

    if text.startswith("/spawn"):
        if player is None or player.access_level < config.ACCESS_OBSERVER:
            world.emit(
                {
                    "type": "interact_error",
                    "player_id": session.player_id,
                    "message": "Недостаточно прав",
                },
                target_player_id=session.player_id,
            )
            return
        parts = text.split()
        if len(parts) == 5:
            try:
                command = SpawnCommand(
                    npc_id=parts[1],
                    x=float(parts[2]),
                    y=float(parts[3]),
                    z=float(parts[4]),
                )
            except (ValueError, ValidationError):
                world.emit(
                    {
                        "type": "interact_error",
                        "player_id": session.player_id,
                        "message": (
                            "Использование: /spawn <id> <x> <y> <z> "
                            "с конечными координатами"
                        ),
                    },
                    target_player_id=session.player_id,
                )
                return
            world.npcs[command.npc_id] = NpcState(
                id=command.npc_id,
                x=command.x,
                y=command.y,
                z=command.z,
            )
            world.emit(
                {
                    "type": "chat_message",
                    "player_id": "server",
                    "username": "server",
                    "role": "system",
                    "text": f"NPC {command.npc_id} заспавнен",
                },
                target_player_id=session.player_id,
            )
            return
        world.emit(
            {
                "type": "interact_error",
                "player_id": session.player_id,
                "message": "Использование: /spawn <id> <x> <y> <z>",
            },
            target_player_id=session.player_id,
        )
        return

    if text.startswith("/tp"):
        if player is None or player.access_level < config.ACCESS_OBSERVER:
            world.emit(
                {
                    "type": "interact_error",
                    "player_id": session.player_id,
                    "message": "Недостаточно прав",
                },
                target_player_id=session.player_id,
            )
            return
        parts = text.split()
        if len(parts) == 4:
            try:
                command = TeleportCommand(
                    x=float(parts[1]),
                    y=float(parts[2]),
                    z=float(parts[3]),
                )
            except (ValueError, ValidationError):
                world.emit(
                    {
                        "type": "interact_error",
                        "player_id": session.player_id,
                        "message": (
                            "Использование: /tp <x> <y> <z> с конечными координатами"
                        ),
                    },
                    target_player_id=session.player_id,
                )
                return
            player = world.players[session.player_id]

            player.x = command.x
            player.y = command.y
            player.z = command.z

            world.emit(
                {
                    "type": "chat_message",
                    "player_id": "server",
                    "username": "server",
                    "role": "system",
                    "text": f"Игрок {player.username} телепортирован в {command.x},{command.y},{command.z},",
                },
                target_player_id=session.player_id,
            )
            return
        world.emit(
            {
                "type": "interact_error",
                "player_id": session.player_id,
                "message": "Использование: /tp <x> <y> <z>",
            },
            target_player_id=session.player_id,
        )
        return

    event = {
        "type": "chat_message",
        "role": config.ROLE_TITLE.get(player.access_level, "")
        if player is not None
        else "",
        "player_id": session.player_id,
        "username": player.username if player is not None else "server",
        "text": text,
    }
    if player is not None:
        world.emit(
            event,
            position=player.pos,
            radius=config.AOI_RADIUS,
        )
    else:
        world.emit(event)


async def _handle_interact(
    world: WorldState, session: Session, message: InteractRequest
) -> None:
    obj = world.objects.get(message.object_id)
    player = world.players.get(session.player_id)

    if obj is None or not obj.active:
        world.emit(
            {
                "type": "interact_error",
                "player_id": session.player_id,
                "message": "Объект не найден или неактивен",
            },
            target_player_id=session.player_id,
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
            },
            target_player_id=session.player_id,
        )
        return

    if obj.id == "shrine_01":
        obj.active = False
        world.emit(
            {
                "type": "interact_success",
                "object_id": obj.id,
                "player_id": session.player_id,
                "message": "Древний алтарь активируется. Вы чувствуете холод.",
            },
            target_player_id=session.player_id,
        )
        return

    if obj.id == "portal_to_main":
        player.x = 0.0
        player.y = 0.0
        player.z = 0.0
        world.emit(
            {
                "type": "interact_success",
                "object_id": obj.id,
                "player_id": session.player_id,
                "message": "Телепорт на спавн",
            },
            target_player_id=session.player_id,
        )
        return


async def handle_message(world: WorldState, session: Session, data: dict) -> None:
    if not isinstance(data, dict):
        raise MessageValidationError("Ожидается JSON-объект")
    msg_type = data.get("type")
    if not isinstance(msg_type, str):
        raise MessageValidationError("Поле type должно быть строкой")
    schema = MESSAGE_SCHEMAS.get(msg_type)
    if schema is None:
        raise MessageValidationError("Неизвестный тип сообщения")

    message = schema.model_validate(data)
    if isinstance(message, IntentMessage):
        await _handle_intent(world, session, message)
    elif isinstance(message, ChatMessage):
        await _handle_chat(world, session, message)
    elif isinstance(message, InteractRequest):
        await _handle_interact(world, session, message)


async def websocket_handler(request: web.Request) -> web.StreamResponse:
    app = request.app
    world: WorldState = app["world"]
    sessions: dict = app["sessions"]
    registry: PlayerSessionRegistry = app["player_registry"]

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
    reservation = await registry.reserve_waiting(player_id, world)
    if reservation is None:
        return web.Response(status=409, text="Character already in game")

    ws = web.WebSocketResponse(
        max_msg_size=config.MAX_WS_MESSAGE_BYTES,
        heartbeat=config.WS_HEARTBEAT_SECONDS,
        receive_timeout=config.WS_RECEIVE_TIMEOUT_SECONDS,
        timeout=config.WS_CLOSE_TIMEOUT_SECONDS,
    )
    slot_lock = registry.lock_for(player_id)
    lock_held = False
    player: PlayerState | None = None
    session: Session | None = None

    try:
        await ws.prepare(request)
        await slot_lock.acquire()
        lock_held = True

        fresh = await character_for_account(account.id, character_id)
        if fresh is None:
            return ws

        stored_pos = (
            fresh.position_x,
            fresh.position_y,
            fresh.position_z,
        )
        position = world.validated_position(stored_pos)
        player = world.add_player(
            player_id,
            fresh.name,
            account.access_level,
            position=position,
        )
        subscribed = world.grid.subscriptions(world.grid.cell_of(player.x, player.z))
        full = full_for_cells(
            world, subscribed, origin=player.pos, radius=config.AOI_RADIUS
        )
        session = Session(
            ws=ws,
            player_id=player_id,
            subscribed=subscribed,
            last_sent=full,
            owner=reservation,
        )

        await asyncio.wait_for(
            ws.send_str(
                dumps_strict_json(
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
            ),
            timeout=config.WS_SEND_TIMEOUT_SECONDS,
        )
        sessions[ws] = session
        session.start()
        print(f"Игрок {player.username} подключился.")

        slot_lock.release()
        lock_held = False

        loop = asyncio.get_running_loop()
        rate_window_start = loop.time()
        rate_count = 0
        rate_limited = False

        try:
            async for msg in ws:
                if msg.type == web.WSMsgType.ERROR:
                    break
                if msg.type != web.WSMsgType.TEXT:
                    continue

                now = loop.time()
                if now - rate_window_start >= 1.0:
                    rate_window_start = now
                    rate_count = 0
                    rate_limited = False
                if rate_count >= config.MAX_WS_MESSAGES_PER_SECOND:
                    if not rate_limited:
                        rate_limited = True
                        await _send_ws_error(
                            ws, "rate_limited", "Слишком много сообщений"
                        )
                    continue
                rate_count += 1

                try:
                    data = loads_strict_json(msg.data)
                except InvalidMessage:
                    await _send_ws_error(ws, "invalid_json", "Некорректный JSON")
                    continue
                if not isinstance(data, dict):
                    await _send_ws_error(ws, "invalid_message", "Ожидается JSON-объект")
                    continue

                try:
                    await handle_message(world, session, data)
                except (ValidationError, MessageValidationError) as exc:
                    await _send_ws_error(ws, "invalid_message", _format_error(exc))
                except Exception:
                    traceback.print_exc()
                    await _send_ws_error(
                        ws, "internal_error", "Ошибка обработки сообщения"
                    )
        except TimeoutError:
            print(f"Игрок {player.username} отключён по receive-timeout.")
    finally:
        if session is not None and sessions.get(ws) is session:
            sessions.pop(ws, None)
        had_player = player is not None and world.players.get(player_id) is player
        if had_player and player is not None:
            registry.mark_finishing(player_id, reservation)
            world.players.pop(player_id, None)
        await _run_cleanup(
            _finish_session(
                ws=ws,
                registry=registry,
                player_id=player_id,
                player=player if had_player else None,
                slot_lock=slot_lock,
                reservation=reservation,
                lock_held=lock_held,
                session=session,
            )
        )
    return ws
