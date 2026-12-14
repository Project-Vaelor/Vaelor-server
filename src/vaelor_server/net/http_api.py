from aiohttp import web

from .. import config
from ..state import WorldState
from .ws import account_by_token


async def login_handler(request: web.Request) -> web.Response:
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid JSON"}, status=400)

    username = data.get("username")
    password = data.get("password")

    player = config.players.get(username)
    if player and player["password"] == password:
        return web.json_response({"token": str(player["id"])}, status=200)

    return web.json_response({"error": "Неверный логин или пароль"}, status=401)


async def chunk_handler(request: web.Request) -> web.Response:
    if account_by_token(request.headers.get("Authorization")) is None:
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
