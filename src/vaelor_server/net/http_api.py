from aiohttp import web

from ..database.security import verify_password
from ..database.uow import UnitOfWork
from ..state import WorldState
from .auth import account_by_token


async def login_handler(request: web.Request) -> web.Response:
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid JSON"}, status=400)

    username = str(data.get("username") or "")
    password = str(data.get("password") or "")

    async with UnitOfWork() as uow:
        player = await uow.players.get_by_username(username)

    if player is not None and verify_password(password, player.password):
        return web.json_response({"token": str(player.id)}, status=200)

    return web.json_response({"error": "Неверный логин или пароль"}, status=401)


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
