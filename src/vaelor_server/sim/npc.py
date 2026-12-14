import math

from ..config import PLAYER_HALF_HEIGHT, PLAYER_RADIUS
from ..state import NpcState
from ..world.grid import WorldGrid


def _push_out(x: float, y: float, z: float, grid: WorldGrid) -> tuple[float, float]:
    cell = grid.cell_of(x, z)
    for c in grid.subscriptions(cell):
        for collider in grid.chunks[c].colliders:
            center = collider.get("center") or [0.0, 0.0, 0.0]
            bx, by, bz = float(center[0]), float(center[1]), float(center[2])
            if collider.get("type", "box") == "box":
                size = collider.get("size") or [1.0, 1.0, 1.0]
                half_x, half_z = float(size[0]) / 2.0, float(size[2]) / 2.0
                top = by + float(size[1]) / 2.0
                bottom = by - float(size[1]) / 2.0
            else:
                half_x = half_z = float(collider.get("radius", 0.5))
                height = float(collider.get("height", half_x * 2.0))
                top, bottom = by + height / 2.0, by - height / 2.0

            feet = y - PLAYER_HALF_HEIGHT
            head = y + PLAYER_HALF_HEIGHT
            if not (feet < top - 0.05 and head > bottom):
                continue

            hx = half_x + PLAYER_RADIUS
            hz = half_z + PLAYER_RADIUS
            dx = x - bx
            dz = z - bz
            if abs(dx) < hx and abs(dz) < hz:
                if hx - abs(dx) < hz - abs(dz):
                    x = bx + math.copysign(hx, dx if dx != 0.0 else 1.0)
                else:
                    z = bz + math.copysign(hz, dz if dz != 0.0 else 1.0)
    return x, z


def step_npc(npc: NpcState, grid: WorldGrid, dt: float) -> None:
    path = npc.path
    if len(path) < 2:
        return

    closed = path[0] == path[-1]
    segments = len(path) - 1
    if segments <= 0:
        return

    npc.segment = min(npc.segment, segments - 1)
    remaining = npc.speed * dt

    for _ in range(segments):
        a = path[npc.segment]
        b = path[npc.segment + 1]
        seg_len = math.dist(a, b)
        if seg_len < 1e-6:
            if not closed and npc.segment >= segments - 1:
                npc.progress = 1.0
                break
            npc.segment = (npc.segment + 1) % segments
            npc.progress = 0.0
            continue

        to_end = (1.0 - npc.progress) * seg_len
        if remaining < to_end:
            npc.progress += remaining / seg_len
            remaining = 0.0
            break

        remaining -= to_end
        if not closed and npc.segment >= segments - 1:
            npc.progress = 1.0
            remaining = 0.0
            break
        npc.segment = (npc.segment + 1) % segments
        npc.progress = 0.0
        if remaining <= 0.0:
            break

    a = path[npc.segment]
    b = path[npc.segment + 1]
    t = npc.progress
    npc.x = a[0] + (b[0] - a[0]) * t
    npc.y = a[1] + (b[1] - a[1]) * t
    npc.z = a[2] + (b[2] - a[2]) * t

    x, z = _push_out(npc.x, npc.y, npc.z, grid)
    npc.x, npc.z = x, z

    chunk = grid.chunk_at(x, z)
    height = chunk.height_at(x, z) if chunk is not None else None
    if height is not None:
        npc.y = height + PLAYER_HALF_HEIGHT

    dx, dz = b[0] - a[0], b[2] - a[2]
    if abs(dx) > 1e-6 or abs(dz) > 1e-6:
        npc.yaw = math.atan2(-dx, -dz)
