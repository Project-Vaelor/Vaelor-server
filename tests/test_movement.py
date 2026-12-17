import json
from pathlib import Path

import pytest

from vaelor_server import config
from vaelor_server.net.broadcast import Session
from vaelor_server.net.ws import handle_message
from vaelor_server.sim.movement import step_player
from vaelor_server.state import PlayerState, WorldState
from vaelor_server.world.grid import WorldGrid

PARITY_FIXTURE = Path(__file__).parent / "fixtures" / "movement_parity.json"


def _make_player(**kwargs) -> PlayerState:
    defaults = {
        "id": "1",
        "x": 0.0,
        "y": config.PLAYER_HALF_HEIGHT,
        "z": 4.92086219787598,
        "on_ground": True,
    }
    defaults.update(kwargs)
    return PlayerState(**defaults)


def test_neutral_input_still_simulates_gravity_and_friction():
    grid = WorldGrid()
    dt = 1.0 / config.TICK_RATE

    falling = _make_player(y=5.0, on_ground=False, vy=0.0)
    step_player(falling, grid, dt)
    assert falling.vy < 0.0
    assert falling.y < 5.0
    assert not falling.on_ground

    braking = _make_player(vx=5.0, vz=0.0, on_ground=True)
    step_player(braking, grid, dt)
    assert 0.0 < braking.vx < 5.0
    assert braking.on_ground


async def test_intent_queue_is_bounded_and_expires_old_intents():
    world = WorldState(WorldGrid())
    world.tick = 10
    player = world.add_player("1", "tester", config.ACCESS_PLAYER)
    session = Session(ws=object(), player_id="1")

    for seq in range(1, 21):
        await handle_message(
            world,
            session,
            {"type": "intent", "seq": seq, "mx": 1.0, "mz": 0.0, "jump": False},
        )

    assert len(player.intents) == config.MAX_QUEUED_INTENTS
    assert [intent[0] for intent in player.intents] == [17, 18, 19, 20]
    assert all(intent[4] == 10 for intent in player.intents)

    world.tick = 20
    dt = 1.0 / config.TICK_RATE
    for _ in range(config.MAX_QUEUED_INTENTS):
        step_player(player, world.grid, dt, world.tick)

    assert not player.intents
    assert player.vx == 0.0
    assert player.vz == 0.0
    assert player.last_seq == 20


async def test_intent_enqueue_prunes_expired_entries():
    world = WorldState(WorldGrid())
    world.tick = 0
    player = world.add_player("1", "tester", config.ACCESS_PLAYER)
    session = Session(ws=object(), player_id="1")

    await handle_message(
        world,
        session,
        {"type": "intent", "seq": 1, "mx": 1.0, "mz": 0.0, "jump": False},
    )
    world.tick = config.MAX_INTENT_AGE_TICKS + 1
    await handle_message(
        world,
        session,
        {"type": "intent", "seq": 2, "mx": -1.0, "mz": 0.0, "jump": False},
    )

    assert [intent[0] for intent in player.intents] == [2]
    assert player.last_seq == 1


def test_movement_params_update_when_entering_another_chunk(tmp_path):
    location = tmp_path / "test"
    location.mkdir()
    for cell, speed in (((0, 0), 10.0), ((1, 0), 2.0)):
        chunk = {
            "location": "test",
            "cell": list(cell),
            "size": 32.0,
            "terrain": {"type": "flat", "ground_y": 0.0},
            "movement": {"speed": speed},
            "spawns": [],
            "props": [],
            "objects": [],
            "npcs": [],
        }
        (location / f"{cell[0]}_{cell[1]}.json").write_text(json.dumps(chunk))

    grid = WorldGrid(tmp_path)
    player = _make_player(x=31.5, y=config.PLAYER_HALF_HEIGHT, z=4.0)
    dt = 1.0 / config.TICK_RATE

    seq = 0
    while player.x <= 32.0 and seq < 120:
        seq += 1
        player.intents.append((seq, 1.0, 0.0, False))
        step_player(player, grid, dt)
    assert player.x > 32.0
    assert player.movement["speed"] == 10.0

    player.intents.append((seq + 1, 1.0, 0.0, False))
    step_player(player, grid, dt)
    assert player.movement["speed"] == 2.0


def test_golden_movement_parity_with_client():
    fixture = json.loads(PARITY_FIXTURE.read_text())
    grid = WorldGrid()
    start = fixture["start"]
    player = PlayerState(
        id="1",
        x=start["pos"][0],
        y=start["pos"][1],
        z=start["pos"][2],
        vx=start["vel"][0],
        vy=start["vel"][1],
        vz=start["vel"][2],
        yaw=start["yaw"],
        on_ground=start["on_ground"],
    )

    for index, (intent, expected) in enumerate(
        zip(fixture["inputs"], fixture["snapshots"][1:], strict=True), start=1
    ):
        player.intents.append((index, intent["mx"], intent["mz"], intent["jump"]))
        step_player(player, grid, fixture["dt"])
        actual = [
            player.x,
            player.y,
            player.z,
            player.vx,
            player.vy,
            player.vz,
            player.yaw,
        ]
        expected_values = expected["pos"] + expected["vel"] + [expected["yaw"]]
        assert actual == pytest.approx(expected_values, abs=1e-4)
        assert player.on_ground is expected["on_ground"]
