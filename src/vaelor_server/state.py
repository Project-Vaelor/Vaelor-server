import math
from collections import deque
from dataclasses import dataclass, field

from . import config
from .config import ACCESS_PLAYER, DEFAULT_MOVEMENT, PLAYER_HALF_HEIGHT
from .world.grid import WorldGrid


@dataclass
class PlayerState:
    id: str
    username: str = ""
    access_level: int = ACCESS_PLAYER
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    vx: float = 0.0
    vy: float = 0.0
    vz: float = 0.0
    yaw: float = 0.0
    on_ground: bool = False
    last_seq: int = 0
    intents: deque = field(default_factory=deque)
    movement: dict = field(default_factory=lambda: dict(DEFAULT_MOVEMENT))

    @property
    def pos(self) -> tuple[float, float, float]:
        return self.x, self.y, self.z


@dataclass
class NpcState:
    id: str
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    yaw: float = 0.0
    path: list = field(default_factory=list)
    scene: str = ""
    segment: int = 0
    progress: float = 0.0
    speed: float = 1.6


@dataclass
class ObjectState:
    id: str
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    active: bool = True


class WorldState:
    def __init__(self, grid: WorldGrid) -> None:
        self.grid = grid
        self.players: dict[str, PlayerState] = {}
        self.npcs: dict[str, NpcState] = {}
        self.objects: dict[str, ObjectState] = {}
        self.tick: int = 0
        self.events: list[dict] = []
        self._spawn_cursor = 0
        self._load_chunks()

    def _load_chunks(self) -> None:
        for cell in sorted(self.grid.chunks):
            chunk = self.grid.chunks[cell]
            for npc in chunk.npcs:
                npc_id = str(npc.get("id") or npc.get("npc_id"))
                pos = npc.get("pos") or [0.0, 0.0, 0.0]
                path = [
                    (float(p[0]), float(p[1]), float(p[2]))
                    for p in (npc.get("path") or [])
                ]
                self.npcs[npc_id] = NpcState(
                    id=npc_id,
                    x=float(pos[0]),
                    y=float(pos[1]),
                    z=float(pos[2]),
                    path=path,
                    scene=str(npc.get("scene") or ""),
                    speed=float(npc.get("speed", 1.6)),
                )
            for obj in chunk.objects:
                obj_id = str(obj.get("id"))
                pos = obj.get("pos") or [0.0, 0.0, 0.0]
                self.objects[obj_id] = ObjectState(
                    id=obj_id,
                    x=float(pos[0]),
                    y=float(pos[1]),
                    z=float(pos[2]),
                    active=bool(obj.get("active", True)),
                )

    def spawn_pos(self) -> tuple[float, float, float]:
        spawns = self.grid.all_spawns()
        if not spawns:
            return 0.0, PLAYER_HALF_HEIGHT, 0.0
        pos = spawns[self._spawn_cursor % len(spawns)]
        self._spawn_cursor += 1
        return pos

    def validated_position(
        self, position: tuple[float, float, float] | None
    ) -> tuple[float, float, float] | None:
        if position is None:
            return None
        x, y, z = position
        if not all(math.isfinite(value) for value in (x, y, z)):
            return None
        chunk = self.grid.chunk_at(x, z)
        if chunk is None:
            return None
        height = chunk.height_at(x, z)
        if height is None:
            return None
        ground_y = height + config.PLAYER_HALF_HEIGHT
        if y < ground_y - 0.05:
            return None
        if y > ground_y + config.MAX_SAVED_Y_ABOVE_GROUND:
            return None
        return x, y, z

    def add_player(
        self,
        player_id: str,
        username: str,
        access_level: int,
        position: tuple[float, float, float] | None = None,
    ) -> PlayerState:
        x, y, z = position if position is not None else self.spawn_pos()
        player = PlayerState(
            id=player_id,
            username=username,
            access_level=access_level,
            x=x,
            y=y,
            z=z,
            on_ground=True,
            movement=self.grid.movement_at(x, z, DEFAULT_MOVEMENT),
        )
        self.players[player_id] = player
        return player

    def emit(
        self,
        event: dict,
        *,
        target_player_id: str | None = None,
        position: tuple[float, float, float] | None = None,
        radius: float | None = None,
        cell: tuple[int, int] | None = None,
    ) -> None:
        route: dict = {}
        if target_player_id is not None:
            route["target_player_id"] = str(target_player_id)
        if position is not None:
            route["position"] = (
                float(position[0]),
                float(position[1]),
                float(position[2]),
            )
        if radius is not None:
            route["radius"] = float(radius)
        if cell is not None:
            route["cell"] = (int(cell[0]), int(cell[1]))
        if route:
            event = {**event, "_route": route}
        limit = max(1, config.MAX_WORLD_EVENTS)
        overflow = len(self.events) - limit + 1
        if overflow > 0:
            del self.events[:overflow]
        self.events.append(event)
