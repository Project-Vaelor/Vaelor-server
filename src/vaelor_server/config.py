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

players = {
    "fazzyt": {
        "id": "1",
        "username": "fazzyt",
        "password": "1234",
        "admin": True,
    },
    "test": {"id": "2", "username": "test", "password": "1234", "admin": False},
}
