import os
from datetime import timedelta
from pathlib import Path

CELL_SIZE = 32.0
TICK_RATE = 60
KEYFRAME_EVERY = 60
SUBSCRIBE_RADIUS = 1

PLAYER_RADIUS = 0.4
PLAYER_HALF_HEIGHT = 0.9
INTERACT_RANGE = 5.0

WORLD_DIR = Path(__file__).parent / "data" / "world"

DEFAULT_MOVEMENT = {
    "speed": 5.0,
    "jump_velocity": 4.5,
    "ground_acceleration": 14.0,
    "air_acceleration": 3.0,
    "turn_speed": 12.0,
    "gravity": 9.8,
}

DATABASE_URL = os.getenv("VAELOR_DATABASE_URL", "sqlite+aiosqlite:///database.db")

SESSION_TTL_DAYS = int(os.getenv("VAELOR_SESSION_TTL_DAYS", "30"))
SESSION_TTL = timedelta(days=SESSION_TTL_DAYS)

MAX_CHARACTERS_PER_ACCOUNT = 10
MAX_QUEUED_INTENTS = 240

MAX_AUTHORIZATION_LENGTH = 1024
MAX_TOKEN_LENGTH = 256
MAX_USERNAME_LENGTH = 128
MAX_PASSWORD_LENGTH = 256
MAX_CHARACTER_NAME_LENGTH = 32
MAX_CHAT_LENGTH = 300
MAX_OBJECT_ID_LENGTH = 128
MAX_NPC_ID_LENGTH = 64
MAX_WORLD_COORD = 1_000_000.0
MAX_INTENT_SEQ = 2**63 - 1

MAX_WS_MESSAGE_BYTES = 16 * 1024
MAX_WS_MESSAGES_PER_SECOND = 120
MAX_HTTP_BODY_BYTES = 64 * 1024

ACCESS_PLAYER = 1
ACCESS_MODERATOR = 2
ACCESS_GM = 3

ROLE_TITLE = {
    1: "player",
    2: "moderator",
    3: "observer",
}
