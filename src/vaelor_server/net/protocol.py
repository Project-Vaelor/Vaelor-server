from .. import config
from ..config import ROLE_TITLE
from ..state import NpcState, ObjectState, PlayerState, WorldState

CATEGORIES = ("players", "npcs", "objects")


def in_aoi(
    x: float,
    z: float,
    origin: tuple[float, float, float] | None,
    radius: float | None = None,
) -> bool:
    if origin is None:
        return True
    max_radius = config.AOI_RADIUS if radius is None else radius
    dx = x - origin[0]
    dz = z - origin[2]
    return dx * dx + dz * dz <= max_radius * max_radius


def player_entity(p: PlayerState) -> dict:
    return {
        "username": p.username,
        "access_level": p.access_level,
        "role": ROLE_TITLE.get(p.access_level, ""),
        "x": p.x,
        "y": p.y,
        "z": p.z,
        "yaw": p.yaw,
        "vx": p.vx,
        "vy": p.vy,
        "vz": p.vz,
        "on_ground": p.on_ground,
        "ack": p.last_seq,
    }


def npc_entity(n: NpcState) -> dict:
    return {"x": n.x, "y": n.y, "z": n.z, "yaw": n.yaw, "scene": n.scene}


def object_entity(o: ObjectState) -> dict:
    return {"x": o.x, "y": o.y, "z": o.z, "active": o.active}


def full_for_cells(
    world: WorldState,
    cells: set,
    origin: tuple[float, float, float] | None = None,
    radius: float | None = None,
) -> dict:
    grid = world.grid
    result = {cat: {} for cat in CATEGORIES}
    max_radius = config.AOI_RADIUS if radius is None else radius

    for pid, p in world.players.items():
        if grid.cell_of(p.x, p.z) in cells and in_aoi(p.x, p.z, origin, max_radius):
            result["players"][pid] = player_entity(p)
    for nid, n in world.npcs.items():
        if grid.cell_of(n.x, n.z) in cells and in_aoi(n.x, n.z, origin, max_radius):
            result["npcs"][nid] = npc_entity(n)
    for oid, o in world.objects.items():
        if grid.cell_of(o.x, o.z) in cells and in_aoi(o.x, o.z, origin, max_radius):
            result["objects"][oid] = object_entity(o)

    return result


def diff(prev: dict, cur: dict) -> dict:
    out = {
        "players": {},
        "npcs": {},
        "objects": {},
        "removed": {"players": [], "npcs": [], "objects": []},
    }
    for cat in CATEGORIES:
        old = prev.get(cat) or {}
        new = cur.get(cat) or {}
        for key, value in new.items():
            if old.get(key) != value:
                out[cat][key] = value
        for key in old:
            if key not in new:
                out["removed"][cat].append(key)
    return out


def has_changes(delta: dict) -> bool:
    if any(delta[cat] for cat in CATEGORIES):
        return True
    return any(delta["removed"][cat] for cat in CATEGORIES)


def merge_entities(target: dict, source: dict) -> None:
    for cat in CATEGORIES:
        target.setdefault(cat, {}).update(source.get(cat) or {})
