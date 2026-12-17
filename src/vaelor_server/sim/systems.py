from ..config import TICK_RATE
from ..state import WorldState
from .movement import step_player
from .npc import step_npc


def tick(world: WorldState, dt: float = 1.0 / TICK_RATE) -> None:
    world.tick += 1
    for player in world.players.values():
        step_player(player, world.grid, dt, world.tick)
    for npc in world.npcs.values():
        step_npc(npc, world.grid, dt)
