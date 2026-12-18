from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .. import config


class StrictMessage(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)


class LoginRequest(StrictMessage):
    username: str = Field(min_length=1, max_length=config.MAX_USERNAME_LENGTH)
    password: str = Field(min_length=1, max_length=config.MAX_PASSWORD_LENGTH)


class LogoutRequest(StrictMessage):
    all: bool = False


class CreateCharacterRequest(StrictMessage):
    name: str = Field(min_length=2, max_length=config.MAX_CHARACTER_NAME_LENGTH)

    @field_validator("name", mode="before")
    @classmethod
    def _strip_name(cls, value):
        return value.strip() if isinstance(value, str) else value


class IntentMessage(StrictMessage):
    type: Literal["intent"]
    seq: int = Field(default=0, ge=0, le=config.MAX_INTENT_SEQ)
    mx: float = Field(default=0.0, ge=-1.0, le=1.0)
    mz: float = Field(default=0.0, ge=-1.0, le=1.0)
    jump: bool = False


class ChatMessage(StrictMessage):
    type: Literal["chat_message"]
    text: str = Field(default="", max_length=config.MAX_CHAT_LENGTH)


class InteractRequest(StrictMessage):
    type: Literal["interact_request"]
    object_id: str = Field(min_length=1, max_length=config.MAX_OBJECT_ID_LENGTH)


class SpawnCommand(StrictMessage):
    npc_id: str = Field(min_length=1, max_length=config.MAX_NPC_ID_LENGTH)
    x: float = Field(ge=-config.MAX_WORLD_COORD, le=config.MAX_WORLD_COORD)
    y: float = Field(ge=-config.MAX_WORLD_COORD, le=config.MAX_WORLD_COORD)
    z: float = Field(ge=-config.MAX_WORLD_COORD, le=config.MAX_WORLD_COORD)


class TeleportCommand(StrictMessage):
    x: float = Field(ge=-config.MAX_WORLD_COORD, le=config.MAX_WORLD_COORD)
    y: float = Field(ge=-config.MAX_WORLD_COORD, le=config.MAX_WORLD_COORD)
    z: float = Field(ge=-config.MAX_WORLD_COORD, le=config.MAX_WORLD_COORD)
