from dataclasses import dataclass, field

from ..schemas.world import ChunkSchema


@dataclass
class Chunk:
    location: str
    cell: tuple[int, int]
    size: float
    raw: dict
    terrain: dict = field(default_factory=dict)
    movement: dict = field(default_factory=dict)
    spawns: list = field(default_factory=list)
    colliders: list = field(default_factory=list)

    def __post_init__(self) -> None:
        self.raw = self.raw or {}
        self.schema = ChunkSchema.model_validate(self.raw)
        self.terrain = self.schema.terrain.model_dump(mode="json")
        self.movement = self.schema.movement.model_dump(exclude_none=True)
        self.spawns = [list(s) for s in self.schema.spawns]
        self.props = [p.model_dump(mode="json") for p in self.schema.props]
        self.objects = [o.model_dump(mode="json") for o in self.schema.objects]
        self.npcs = [n.model_dump(mode="json") for n in self.schema.npcs]
        self.colliders = []
        for item in self.props + self.objects:
            self.colliders.extend(item["colliders"])

    def covers(self, x: float, z: float) -> bool:
        cx, cz = self.cell
        x0, z0 = cx * self.size, cz * self.size
        return x0 <= x <= x0 + self.size and z0 <= z <= z0 + self.size

    def height_at(self, x: float, z: float) -> float | None:
        if not self.covers(x, z):
            return None

        if self.terrain.get("type", "flat") == "flat":
            return float(self.terrain.get("ground_y", 0.0))

        heights = self.terrain.get("heights") or []
        samples = self.terrain.get("samples") or [0, 0]
        w, h = int(samples[0]), int(samples[1])
        if w < 2 or h < 2 or not heights:
            return None

        step = float(self.terrain.get("step", 1.0))
        origin = self.terrain.get("origin") or [
            self.cell[0] * self.size,
            self.cell[1] * self.size,
        ]
        fx = (x - float(origin[0])) / step
        fz = (z - float(origin[1])) / step
        if fx < 0.0 or fz < 0.0 or fx > w - 1 or fz > h - 1:
            return None

        x0 = min(int(fx), w - 2)
        z0 = min(int(fz), h - 2)
        tx = fx - x0
        tz = fz - z0

        i = z0 * w + x0
        h00 = float(heights[i])
        h10 = float(heights[i + 1])
        h01 = float(heights[i + w])
        h11 = float(heights[i + w + 1])

        top = h00 + (h10 - h00) * tx
        bottom = h01 + (h11 - h01) * tx
        return top + (bottom - top) * tz
