import asyncio
from contextlib import suppress

from aiohttp import web

from . import config
from .database.seed import seed_dev_account
from .net.http_api import (
    characters_handler,
    chunk_handler,
    create_character_handler,
    delete_character_handler,
    login_handler,
    logout_handler,
)
from .net.login_limiter import LoginRateLimiter
from .net.loop import game_loop
from .net.player_sessions import PlayerSessionRegistry
from .net.ws import websocket_handler
from .persistence import autosave_loop, save_all_players
from .state import WorldState
from .world.grid import WorldGrid


async def start_background_tasks(app: web.Application) -> None:
    await seed_dev_account()
    app["game_loop"] = asyncio.create_task(game_loop(app["world"], app["sessions"]))
    app["autosave_loop"] = asyncio.create_task(autosave_loop(app["world"]))


async def cleanup_background_tasks(app: web.Application) -> None:
    for key in ("game_loop", "autosave_loop"):
        task = app.get(key)
        if task is None:
            continue
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
    await save_all_players(app["world"])


def create_app() -> web.Application:
    app = web.Application(client_max_size=config.MAX_HTTP_BODY_BYTES)
    app["world"] = WorldState(WorldGrid())
    app["sessions"] = {}
    app["login_limiter"] = LoginRateLimiter()
    app["player_registry"] = PlayerSessionRegistry()
    app["character_creation_locks"] = {}

    app.router.add_get("/ws", websocket_handler)
    app.router.add_post("/api/login", login_handler)
    app.router.add_post("/api/logout", logout_handler)
    app.router.add_get("/api/characters", characters_handler)
    app.router.add_post("/api/characters", create_character_handler)
    app.router.add_delete("/api/characters/{character_id}", delete_character_handler)
    app.router.add_get("/api/chunk/{cx}/{cz}", chunk_handler)
    app.on_startup.append(start_background_tasks)
    app.on_cleanup.append(cleanup_background_tasks)
    return app


def main() -> None:
    web.run_app(create_app(), port=8080)


if __name__ == "__main__":
    main()
