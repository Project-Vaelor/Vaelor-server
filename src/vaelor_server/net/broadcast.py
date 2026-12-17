import asyncio
import contextlib
from collections import deque
from dataclasses import dataclass, field

from vaelor_server import config
from vaelor_server.net.protocol import (
    CATEGORIES,
    diff,
    full_for_cells,
    has_changes,
    in_aoi,
    merge_entities,
)
from vaelor_server.net.validation import dumps_strict_json
from vaelor_server.state import WorldState

STATE_MESSAGE_TYPES = {"delta", "snapshot"}


@dataclass
class Session:
    ws: object
    player_id: str
    subscribed: set = field(default_factory=set)
    last_sent: dict = field(default_factory=dict)
    owner: object | None = None
    outbox: deque = field(default_factory=deque)
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    closed: bool = False
    sender_task: asyncio.Task | None = None

    def start(self) -> None:
        if self.sender_task is None:
            self.sender_task = asyncio.create_task(self._send_loop())

    async def stop(self) -> None:
        self.closed = True
        self.wake.set()
        if self.sender_task is not None:
            self.sender_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.sender_task
            self.sender_task = None

    def has_queued_state(self) -> bool:
        return any(
            message.get("type") in STATE_MESSAGE_TYPES for message in self.outbox
        )

    def enqueue(self, message: dict) -> bool:
        if self.closed:
            return False
        msg_type = message.get("type")
        if (
            msg_type in STATE_MESSAGE_TYPES
            and self.outbox
            and self.outbox[-1].get("type") in STATE_MESSAGE_TYPES
        ):
            previous = self.outbox[-1]
            old_events = previous.get("events")
            if old_events:
                merged = list(old_events) + list(message.get("events") or [])
                limit = max(1, config.MAX_WORLD_EVENTS)
                if len(merged) > limit:
                    merged = merged[-limit:]
                message = {**message, "events": merged}
            self.outbox[-1] = message
        else:
            if len(self.outbox) >= config.WS_MAX_OUTBOX_MESSAGES:
                self.closed = True
                self.wake.set()
                return False
            self.outbox.append(message)
        self.wake.set()
        return True

    async def _force_close(self) -> None:
        if getattr(self.ws, "closed", False):
            return
        close = getattr(self.ws, "close", None)
        if close is None:
            return
        with contextlib.suppress(Exception):
            await asyncio.wait_for(
                close(drain=False), timeout=config.WS_CLOSE_TIMEOUT_SECONDS
            )

    async def _send_loop(self) -> None:
        while True:
            if self.closed:
                await self._force_close()
                return
            if not self.outbox:
                self.wake.clear()
                await self.wake.wait()
                continue
            message = self.outbox.popleft()
            try:
                payload = dumps_strict_json(message)
            except (TypeError, ValueError) as exc:
                print(f"Пропущено некорректное исходящее сообщение: {exc}")
                continue
            try:
                await asyncio.wait_for(
                    self.ws.send_str(payload),
                    timeout=config.WS_SEND_TIMEOUT_SECONDS,
                )
            except Exception:
                self.closed = True
                self.wake.set()
                await self._force_close()
                return


def _cells_payload(cells: set) -> list[list[int]]:
    return [[cx, cz] for cx, cz in sorted(cells)]


def _public_event(event: dict) -> dict:
    return {key: value for key, value in event.items() if key != "_route"}


def _event_visible_to(event: dict, session: Session, player: object, grid) -> bool:
    route = event.get("_route")
    if not isinstance(route, dict):
        return True
    target = route.get("target_player_id")
    if target is not None and str(target) != session.player_id:
        return False
    cell = route.get("cell")
    if cell is not None and grid.cell_of(player.x, player.z) != tuple(cell):
        return False
    position = route.get("position")
    if position is None:
        return True
    return in_aoi(
        player.x,
        player.z,
        tuple(position),
        route.get("radius"),
    )


async def broadcast_tick(world: WorldState, sessions: dict) -> None:
    raw_events = list(world.events)
    world.events = []
    keyframe = world.tick % config.KEYFRAME_EVERY == 0
    grid = world.grid

    for session in list(sessions.values()):
        if session.closed:
            continue
        player = world.players.get(session.player_id)
        if player is None:
            continue
        events = [
            _public_event(event)
            for event in raw_events
            if _event_visible_to(event, session, player, grid)
        ]
        origin = player.pos
        radius = config.AOI_RADIUS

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
            if not session.enqueue(
                {
                    "type": "chunk_leave",
                    "tick": world.tick,
                    "cells": _cells_payload(left),
                    "removed": removed,
                }
            ):
                continue

        if entered:
            chunk_entities = full_for_cells(
                world, entered, origin=origin, radius=radius
            )
            session.subscribed |= entered
            merge_entities(session.last_sent, chunk_entities)
            if not session.enqueue(
                {
                    "type": "chunk_enter",
                    "tick": world.tick,
                    "cells": _cells_payload(entered),
                    "players": chunk_entities["players"],
                    "npcs": chunk_entities["npcs"],
                    "objects": chunk_entities["objects"],
                }
            ):
                continue

        current = full_for_cells(
            world, session.subscribed, origin=origin, radius=radius
        )
        pending_state = session.has_queued_state()

        if not keyframe:
            delta = diff(session.last_sent, current)
            if not has_changes(delta) and not events:
                if not pending_state:
                    session.last_sent = current
                continue
        else:
            delta = None

        if keyframe or pending_state:
            message = {
                "type": "snapshot",
                "tick": world.tick,
                "events": events,
                "players": current["players"],
                "npcs": current["npcs"],
                "objects": current["objects"],
            }
        else:
            message = {
                "type": "delta",
                "tick": world.tick,
                "events": events,
                **delta,
            }

        if session.enqueue(message):
            session.last_sent = current
