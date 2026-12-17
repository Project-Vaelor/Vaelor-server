import math

from .. import config
from ..config import PLAYER_HALF_HEIGHT, PLAYER_RADIUS
from ..state import PlayerState
from ..world.grid import WorldGrid


def _clamp(v: float, low: float, high: float) -> float:
    return low if v < low else high if v > high else v


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _lerp_angle(a: float, b: float, t: float) -> float:
    delta = (b - a + math.pi) % (2.0 * math.pi) - math.pi
    return a + delta * t


STEP_EPS = 0.05
SUPPORT_MARGIN = 0.3
SNAP_TOL = 0.02


def _colliders_near(grid: WorldGrid, x: float, z: float) -> list[dict]:
    out: list[dict] = []
    cell = grid.cell_of(x, z)
    for c in grid.subscriptions(cell):
        out.extend(grid.chunks[c].colliders)
    return out


def _collider_bounds(collider: dict) -> tuple[float, float, float, float, float, float]:
    center = collider.get("center") or [0.0, 0.0, 0.0]
    cx, cy, cz = float(center[0]), float(center[1]), float(center[2])
    if collider.get("type", "box") == "box":
        size = collider.get("size") or [1.0, 1.0, 1.0]
        sx, sz = float(size[0]), float(size[2])
        height = float(size[1])
        return cx, cy, cz, sx / 2.0, height / 2.0, sz / 2.0
    radius = float(collider.get("radius", 0.5))
    height = float(collider.get("height", radius * 2.0))
    return cx, cy, cz, radius, height / 2.0, radius


def _resolve_horizontal(
    p: PlayerState, nx: float, ny: float, nz: float, colliders: list[dict]
) -> tuple[float, float]:
    feet = ny - PLAYER_HALF_HEIGHT
    head = ny + PLAYER_HALF_HEIGHT
    for collider in colliders:
        kind = collider.get("type", "box")
        bx, by, bz, half_x, half_y, half_z = _collider_bounds(collider)
        top = by + half_y
        bottom = by - half_y
        if not (feet < top - STEP_EPS and head > bottom):
            continue

        if kind == "box":
            hx = half_x + PLAYER_RADIUS
            hz = half_z + PLAYER_RADIUS
            dx = nx - bx
            dz = nz - bz
            if abs(dx) < hx and abs(dz) < hz:
                px = hx - abs(dx)
                pz = hz - abs(dz)
                if px < pz:
                    if dx >= 0.0:
                        nx = bx + hx
                        if p.vx < 0.0:
                            p.vx = 0.0
                    else:
                        nx = bx - hx
                        if p.vx > 0.0:
                            p.vx = 0.0
                else:
                    if dz >= 0.0:
                        nz = bz + hz
                        if p.vz < 0.0:
                            p.vz = 0.0
                    else:
                        nz = bz - hz
                        if p.vz > 0.0:
                            p.vz = 0.0
        else:
            dx = nx - bx
            dz = nz - bz
            dist = math.hypot(dx, dz)
            rr = half_x + PLAYER_RADIUS
            if dist < rr:
                if dist > 1e-6:
                    ux, uz = dx / dist, dz / dist
                else:
                    ux, uz = 1.0, 0.0
                nx = bx + ux * rr
                nz = bz + uz * rr
                dot = p.vx * ux + p.vz * uz
                if dot < 0.0:
                    p.vx -= dot * ux
                    p.vz -= dot * uz

    return nx, nz


def _support_height(
    nx: float, nz: float, colliders: list[dict], prev_feet: float
) -> float | None:
    best: float | None = None
    for collider in colliders:
        kind = collider.get("type", "box")
        bx, by, bz, half_x, half_y, half_z = _collider_bounds(collider)
        top = by + half_y
        if prev_feet < top - SNAP_TOL:
            continue
        dx = nx - bx
        dz = nz - bz
        if kind == "box":
            if (
                abs(dx) <= half_x + SUPPORT_MARGIN
                and abs(dz) <= half_z + SUPPORT_MARGIN
            ):
                best = top if best is None else max(best, top)
        elif math.hypot(dx, dz) <= half_x + SUPPORT_MARGIN:
            best = top if best is None else max(best, top)
    return best


def step_player(
    p: PlayerState, grid: WorldGrid, dt: float, tick: int | None = None
) -> None:
    p.movement = grid.movement_at(p.x, p.z, config.DEFAULT_MOVEMENT)

    move_x = 0.0
    move_z = 0.0
    jump = False
    if p.intents:
        intent = p.intents.popleft()
        seq, move_x, move_z, jump = intent[:4]
        received_tick = intent[4] if len(intent) > 4 else None
        p.last_seq = max(p.last_seq, seq)
        expired = (
            tick is not None
            and received_tick is not None
            and tick - received_tick > config.MAX_INTENT_AGE_TICKS
        )
        if expired or not (math.isfinite(move_x) and math.isfinite(move_z)):
            move_x = 0.0
            move_z = 0.0
            jump = False
    jump = bool(jump)

    m = p.movement
    speed = float(m.get("speed", 5.0))
    jump_velocity = float(m.get("jump_velocity", 4.5))
    ground_accel = float(m.get("ground_acceleration", 14.0))
    air_accel = float(m.get("air_acceleration", 3.0))
    turn_speed = float(m.get("turn_speed", 12.0))
    gravity = float(m.get("gravity", 9.8))

    if not p.on_ground:
        p.vy -= gravity * dt

    mx, mz = move_x, move_z
    length = math.hypot(mx, mz)
    if length > 1.0:
        mx, mz = mx / length, mz / length
        length = 1.0

    accel = ground_accel if p.on_ground else air_accel
    weight = _clamp(accel * dt, 0.0, 1.0)
    p.vx = _lerp(p.vx, mx * speed, weight)
    p.vz = _lerp(p.vz, mz * speed, weight)

    if p.on_ground and jump:
        p.vy = jump_velocity
        p.on_ground = False

    prev_feet = p.y - PLAYER_HALF_HEIGHT
    nx = p.x + p.vx * dt
    ny = p.y + p.vy * dt
    nz = p.z + p.vz * dt

    cur_cell = grid.cell_of(p.x, p.z)
    cur_chunk = grid.get(cur_cell)
    target_cell = grid.cell_of(nx, nz)
    if (
        target_cell != cur_cell
        and not grid.has_cell(target_cell)
        and cur_chunk is not None
    ):
        cx, cz = cur_cell
        size = cur_chunk.size
        x0, z0 = cx * size + PLAYER_RADIUS, cz * size + PLAYER_RADIUS
        x1, z1 = (cx + 1) * size - PLAYER_RADIUS, (cz + 1) * size - PLAYER_RADIUS
        nx, nz = _clamp(nx, x0, x1), _clamp(nz, z0, z1)

    colliders = _colliders_near(grid, nx, nz)
    chunk = grid.chunk_at(nx, nz)
    support = chunk.height_at(nx, nz) if chunk is not None else None
    prop_support = _support_height(nx, nz, colliders, prev_feet)
    if prop_support is not None:
        support = prop_support if support is None else max(support, prop_support)
    if support is None:
        p.on_ground = False
    else:
        ground = support + PLAYER_HALF_HEIGHT
        if ny <= ground:
            ny = ground
            p.vy = 0.0
            p.on_ground = True
        else:
            p.on_ground = False

    nx, nz = _resolve_horizontal(p, nx, ny, nz, colliders)

    if length > 0.01:
        target_yaw = math.atan2(-mx, -mz)
        p.yaw = _lerp_angle(p.yaw, target_yaw, _clamp(turn_speed * dt, 0.0, 1.0))

    p.x, p.y, p.z = nx, ny, nz
