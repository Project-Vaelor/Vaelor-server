from dataclasses import dataclass, field

from vaelor_server.config import KEYFRAME_EVERY
from vaelor_server.net.protocol import (
    CATEGORIES,
    diff,
    full_for_cells,
    has_changes,
    merge_entities,
)
from vaelor_server.net.validation import dumps_strict_json
from vaelor_server.state import WorldState


@dataclass
class Session:
    ws: object
    player_id: str
    subscribed: set = field(default_factory=set)
    last_sent: dict = field(default_factory=dict)
    owner: object | None = None


async def _send(session: Session, message: dict) -> bool:
    try:
        payload = dumps_strict_json(message)
    except (TypeError, ValueError) as exc:
        print(f"Пропущено некорректное исходящее сообщение: {exc}")
        return False
    try:
        await session.ws.send_str(payload)
        return True
    except Exception:
        return False


def _cells_payload(cells: set) -> list[list[int]]:
    return [[cx, cz] for cx, cz in sorted(cells)]


async def broadcast_tick(world: WorldState, sessions: dict) -> None:
    events = world.events
    world.events = []
    keyframe = world.tick % KEYFRAME_EVERY == 0
    grid = world.grid

    for session in list(sessions.values()):
        player = world.players.get(session.player_id)
        if player is None:
            continue

        desired = grid.subscriptions(grid.cell_of(player.x, player.z))
        left = session.subscribed - desired
        entered = desired - session.subscribed

        if left:
            removed = {cat: [] for cat in CATEGORIES}
            for cat in CATEGORIES:
                for key, ent in list((session.last_sent.get(cat) or {}).items()):
                    cell = grid.cell_of(ent.get("x", 0.0), ent.get("z", 0.0))
                    if cell in left:
                        removed[cat].append(key)
                        del session.last_sent[cat][key]
            session.subscribed -= left
            ok = await _send(
                session,
                {
                    "type": "chunk_leave",
                    "tick": world.tick,
                    "cells": _cells_payload(left),
                    "removed": removed,
                },
            )
            if not ok:
                continue

        if entered:
            chunk_entities = full_for_cells(world, entered)
            session.subscribed |= entered
            merge_entities(session.last_sent, chunk_entities)
            ok = await _send(
                session,
                {
                    "type": "chunk_enter",
                    "tick": world.tick,
                    "cells": _cells_payload(entered),
                    "players": chunk_entities["players"],
                    "npcs": chunk_entities["npcs"],
                    "objects": chunk_entities["objects"],
                },
            )
            if not ok:
                continue

        current = full_for_cells(world, session.subscribed)

        if keyframe:
            ok = await _send(
                session,
                {
                    "type": "snapshot",
                    "tick": world.tick,
                    "events": events,
                    "players": current["players"],
                    "npcs": current["npcs"],
                    "objects": current["objects"],
                },
            )
        else:
            delta = diff(session.last_sent, current)
            if has_changes(delta) or events:
                ok = await _send(
                    session,
                    {
                        "type": "delta",
                        "tick": world.tick,
                        "events": events,
                        **delta,
                    },
                )
            else:
                ok = True

        if not ok:
            continue
        session.last_sent = current
