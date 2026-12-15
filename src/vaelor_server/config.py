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

DATABASE_URL = "sqlite+aiosqlite:///database.db"

MAX_CHARACTERS_PER_ACCOUNT = 10
MAX_QUEUED_INTENTS = 240

ACCESS_PLAYER = 1
ACCESS_MODERATOR = 2
ACCESS_GM = 3

ROLE_TITLE = {
    1: "player",
    2: "moderator",
    3: "observer",
}
