import asyncio
from dataclasses import dataclass, field

from vaelor_server.state import WorldState


@dataclass
class _PlayerSlot:
    reservation: object | None = None
    finishing: bool = False
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class PlayerSessionRegistry:
    def __init__(self) -> None:
        self._slots: dict[str, _PlayerSlot] = {}

    def _slot(self, player_id: str) -> _PlayerSlot:
        slot = self._slots.get(player_id)
        if slot is None:
            slot = _PlayerSlot()
            self._slots[player_id] = slot
        return slot

    def reserve(self, player_id: str, world: WorldState) -> object | None:
        if player_id in world.players:
            return None
        slot = self._slot(player_id)
        if slot.reservation is not None:
            return None
        token = object()
        slot.reservation = token
        slot.finishing = False
        return token

    async def reserve_waiting(self, player_id: str, world: WorldState) -> object | None:
        reservation = self.reserve(player_id, world)
        if reservation is not None:
            return reservation
        slot = self._slot(player_id)
        if slot.reservation is None or not slot.finishing:
            return None
        # Предыдущая сессия уже отключилась и сохраняет позицию.
        # Ждём завершения сохранения, чтобы новая сессия прочитала актуальные данные.
        async with slot.lock:
            pass
        return self.reserve(player_id, world)

    def mark_finishing(self, player_id: str, token: object) -> None:
        slot = self._slots.get(player_id)
        if slot is not None and slot.reservation is token:
            slot.finishing = True

    def release(self, player_id: str, token: object) -> bool:
        slot = self._slots.get(player_id)
        if slot is None or slot.reservation is not token:
            return False
        slot.reservation = None
        slot.finishing = False
        return True

    def is_reserved(self, player_id: str) -> bool:
        slot = self._slots.get(player_id)
        return slot is not None and slot.reservation is not None

    def lock_for(self, player_id: str) -> asyncio.Lock:
        return self._slot(player_id).lock

    def cleanup(self, player_id: str) -> None:
        slot = self._slots.get(player_id)
        if slot is None:
            return
        if slot.reservation is None and not slot.lock.locked():
            del self._slots[player_id]
