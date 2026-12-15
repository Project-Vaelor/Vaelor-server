import json
import math
from pathlib import Path

from ..config import CELL_SIZE, SUBSCRIBE_RADIUS, WORLD_DIR
from .chunk import Chunk


def cell_of(x: float, z: float, size: float = CELL_SIZE) -> tuple[int, int]:
    return math.floor(x / size), math.floor(z / size)


class WorldGrid:
    def __init__(self, world_dir: Path = WORLD_DIR) -> None:
        self.world_dir = Path(world_dir)
        self.chunks: dict[tuple[int, int], Chunk] = {}
        self.index: dict[tuple[int, int], Path] = {}
        self._scan()

    def _scan(self) -> None:
        if not self.world_dir.is_dir():
            return
        for path in sorted(self.world_dir.glob("*/*.json")):
            location = path.parent.name
            try:
                cx_s, cz_s = path.stem.split("_")
                cell = (int(cx_s), int(cz_s))
            except ValueError:
                continue
            self.index[cell] = path
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                chunk = Chunk(
                    location=location,
                    cell=cell,
                    size=float(raw.get("size", CELL_SIZE)),
                    raw=raw,
                )
            except ValueError as exc:
                raise ValueError(f"Invalid chunk {path}: {exc}") from exc
            if chunk.schema.cell != cell:
                raise ValueError(
                    f"Invalid chunk {path}: cell {chunk.schema.cell} != {cell}"
                )
            if chunk.schema.location != location:
                raise ValueError(
                    f"Invalid chunk {path}: location '{chunk.schema.location}'"
                )
            self.chunks[cell] = chunk

    def has_cell(self, cell: tuple[int, int]) -> bool:
        return cell in self.chunks

    def get(self, cell: tuple[int, int]) -> Chunk | None:
        return self.chunks.get(cell)

    def cell_of(self, x: float, z: float) -> tuple[int, int]:
        return cell_of(x, z)

    def chunk_at(self, x: float, z: float) -> Chunk | None:
        return self.chunks.get(cell_of(x, z))

    def subscriptions(self, cell: tuple[int, int]) -> set[tuple[int, int]]:
        cx, cz = cell
        cells = set()
        for dx in range(-SUBSCRIBE_RADIUS, SUBSCRIBE_RADIUS + 1):
            for dz in range(-SUBSCRIBE_RADIUS, SUBSCRIBE_RADIUS + 1):
                c = (cx + dx, cz + dz)
                if c in self.chunks:
                    cells.add(c)
        return cells

    def all_spawns(self) -> list[tuple[float, float, float]]:
        spawns: list[tuple[float, float, float]] = []
        for cell in sorted(self.chunks):
            for s in self.chunks[cell].spawns:
                spawns.append((float(s[0]), float(s[1]), float(s[2])))
        return spawns

    def movement_at(self, x: float, z: float, default: dict) -> dict:
        chunk = self.chunk_at(x, z)
        movement = dict(default)
        if chunk and chunk.movement:
            movement.update(chunk.movement)
        return movement
