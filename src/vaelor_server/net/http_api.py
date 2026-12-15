import re

from aiohttp import web

from .. import config
from ..database.models.characters import CharactersModel
from ..database.security import verify_password
from ..database.uow import UnitOfWork
from ..state import WorldState
from .auth import account_by_token

NAME_RE = re.compile(r"^[A-Za-zА-Яа-яЁё0-9_]{2,32}$")


def _character_json(character: CharactersModel) -> dict:
    return {
        "id": character.id,
        "name": character.name,
        "level": character.level,
        "x": character.position_x,
        "y": character.position_y,
        "z": character.position_z,
    }


async def login_handler(request: web.Request) -> web.Response:
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid JSON"}, status=400)

    username = str(data.get("username") or "")
    password = str(data.get("password") or "")

    async with UnitOfWork() as uow:
        account = await uow.accounts.get_by_username(username)

    if account is not None and verify_password(password, account.password):
        return web.json_response(
            {
                "token": str(account.id),
                "username": account.username,
                "access_level": account.access_level,
                "max_characters": config.MAX_CHARACTERS_PER_ACCOUNT,
            },
            status=200,
        )

    return web.json_response({"error": "Неверный логин или пароль"}, status=401)


async def characters_handler(request: web.Request) -> web.Response:
    account = await account_by_token(request.headers.get("Authorization"))
    if account is None:
        return web.json_response({"error": "Unauthorized"}, status=401)

    async with UnitOfWork() as uow:
        characters = await uow.characters.list_by_account(account.id)

    return web.json_response(
        {
            "characters": [_character_json(c) for c in characters],
            "max_characters": config.MAX_CHARACTERS_PER_ACCOUNT,
        },
        status=200,
    )


async def create_character_handler(request: web.Request) -> web.Response:
    account = await account_by_token(request.headers.get("Authorization"))
    if account is None:
        return web.json_response({"error": "Unauthorized"}, status=401)

    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid JSON"}, status=400)

    name = str(data.get("name") or "").strip()
    if not NAME_RE.fullmatch(name):
        return web.json_response(
            {
                "error": (
                    "Имя: 2–32 символа, буквы, цифры и подчёркивание"
                )
            },
            status=400,
        )

    async with UnitOfWork() as uow:
        count = await uow.characters.count_by_account(account.id)
        if count >= config.MAX_CHARACTERS_PER_ACCOUNT:
            return web.json_response(
                {"error": "Достигнут лимит персонажей на аккаунте"}, status=409
            )
        if await uow.characters.get_by_name(name) is not None:
            return web.json_response(
                {"error": "Имя персонажа уже занято"}, status=409
            )
        world: WorldState = request.app["world"]
        x, y, z = world.spawn_pos()
        character = await uow.characters.create(
            account_id=account.id,
            name=name,
            level=1,
            position_x=x,
            position_y=y,
            position_z=z,
        )

    return web.json_response({"character": _character_json(character)}, status=201)


async def delete_character_handler(request: web.Request) -> web.Response:
    account = await account_by_token(request.headers.get("Authorization"))
    if account is None:
        return web.json_response({"error": "Unauthorized"}, status=401)

    try:
        character_id = int(request.match_info["character_id"])
    except ValueError:
        return web.json_response({"error": "Bad character id"}, status=400)

    async with UnitOfWork() as uow:
        character = await uow.characters.get_by_id(character_id)
        if character is None or character.account_id != account.id:
            return web.json_response({"error": "Персонаж не найден"}, status=404)
        await uow.characters.delete(character)

    return web.json_response({"ok": True}, status=200)


async def chunk_handler(request: web.Request) -> web.Response:
    if await account_by_token(request.headers.get("Authorization")) is None:
        return web.Response(status=401, text="Unauthorized")

    try:
        cx = int(request.match_info["cx"])
        cz = int(request.match_info["cz"])
    except ValueError:
        return web.Response(status=400, text="Bad cell")

    world: WorldState = request.app["world"]
    chunk = world.grid.get((cx, cz))
    if chunk is None:
        return web.Response(status=404, text="No chunk")

    return web.json_response(chunk.raw)
