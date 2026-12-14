import asyncio
import traceback

from ..config import TICK_RATE
from ..sim.systems import tick
from ..state import WorldState
from .broadcast import broadcast_tick


async def game_loop(world: WorldState, sessions: dict) -> None:
    dt = 1.0 / TICK_RATE
    loop = asyncio.get_running_loop()
    next_tick = loop.time()

    try:
        while True:
            try:
                tick(world, dt)
                await broadcast_tick(world, sessions)
            except Exception:
                traceback.print_exc()

            next_tick += dt
            delay = next_tick - loop.time()
            if delay < -dt * 5:
                next_tick = loop.time()
                delay = 0.0
            await asyncio.sleep(max(0.0, delay))
    except asyncio.CancelledError:
        print("Игровой цикл остановлен.")
