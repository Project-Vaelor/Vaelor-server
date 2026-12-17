import asyncio
import logging
import math

from . import config
from .database.uow import UnitOfWork
from .state import PlayerState, WorldState

logger = logging.getLogger(__name__)


async def save_character_position(player_id: str, player: PlayerState) -> bool:
    if not player_id.isdigit():
        return False
    if not all(math.isfinite(value) for value in player.pos):
        return False

    attempts = max(1, config.SAVE_RETRY_ATTEMPTS)
    for attempt in range(attempts):
        try:
            async with UnitOfWork() as uow:
                character = await uow.characters.get_by_id(int(player_id))
                if character is None:
                    return False
                await uow.characters.update(
                    character,
                    position_x=player.x,
                    position_y=player.y,
                    position_z=player.z,
                )
            return True
        except Exception as exc:
            logger.warning(
                "Не удалось сохранить позицию %s (попытка %d/%d): %s",
                player_id,
                attempt + 1,
                attempts,
                exc,
            )
            if attempt + 1 < attempts:
                await asyncio.sleep(config.SAVE_RETRY_DELAY_SECONDS * (2**attempt))
    return False


async def save_all_players(world: WorldState) -> int:
    saved = 0
    for player_id, player in list(world.players.items()):
        if await save_character_position(player_id, player):
            saved += 1
    return saved


async def autosave_loop(world: WorldState) -> None:
    loop = asyncio.get_running_loop()
    last_save = loop.time()
    while True:
        interval = max(0.01, config.AUTOSAVE_INTERVAL_SECONDS)
        await asyncio.sleep(min(0.1, interval))
        now = loop.time()
        if now - last_save < interval:
            continue
        last_save = now
        try:
            await save_all_players(world)
        except Exception:
            logger.exception("Ошибка периодического autosave")
