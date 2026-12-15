from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Vec3 = tuple[float, float, float]
Vec2 = tuple[float, float]
Int2 = tuple[int, int]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class FlatTerrain(StrictModel):
    type: Literal["flat"] = "flat"
    ground_y: float = 0.0


class HeightmapTerrain(StrictModel):
    type: Literal["heightmap"]
    heights: list[float] = Field(min_length=1)
    samples: Int2
    origin: Vec2
    step: float = Field(default=1.0, gt=0.0)

    @model_validator(mode="after")
    def _check_size(self) -> "HeightmapTerrain":
        w, h = self.samples
        if w < 2 or h < 2:
            raise ValueError("samples must be at least 2x2")
        if len(self.heights) != w * h:
            raise ValueError(
                f"expected {w * h} heights for samples {w}x{h}, got {len(self.heights)}"
            )
        return self


Terrain = Annotated[FlatTerrain | HeightmapTerrain, Field(discriminator="type")]


class BoxCollider(StrictModel):
    type: Literal["box"] = "box"
    center: Vec3
    size: Vec3


class CylinderCollider(StrictModel):
    type: Literal["cylinder"]
    center: Vec3
    radius: float = Field(gt=0.0)
    height: float = Field(gt=0.0)


Collider = Annotated[BoxCollider | CylinderCollider, Field(discriminator="type")]


class MovementSchema(StrictModel):
    gravity: float | None = None
    jump_velocity: float | None = None
    ground_acceleration: float | None = None
    air_acceleration: float | None = None
    speed: float | None = None
    turn_speed: float | None = None


class PropSchema(StrictModel):
    scene: str
    pos: Vec3
    rot: Vec3 = (0.0, 0.0, 0.0)
    colliders: list[Collider] = Field(default_factory=list)


class ObjectSchema(StrictModel):
    id: str
    scene: str
    pos: Vec3
    rot: Vec3 = (0.0, 0.0, 0.0)
    active: bool = True
    colliders: list[Collider] = Field(default_factory=list)


class NpcSchema(StrictModel):
    id: str
    pos: Vec3
    path: list[Vec3] = Field(default_factory=list)
    scene: str = ""
    speed: float = 1.6


class ChunkSchema(StrictModel):
    location: str
    cell: Int2
    size: float = Field(gt=0.0)
    terrain: Terrain
    movement: MovementSchema = Field(default_factory=MovementSchema)
    spawns: list[Vec3] = Field(default_factory=list)
    props: list[PropSchema] = Field(default_factory=list)
    objects: list[ObjectSchema] = Field(default_factory=list)
    npcs: list[NpcSchema] = Field(default_factory=list)
