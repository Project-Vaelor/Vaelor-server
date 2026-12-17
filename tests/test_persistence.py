import asyncio
import contextlib
import math

import pytest

from tests.helpers import create_account, login
from vaelor_server import config
from vaelor_server.__main__ import cleanup_background_tasks, create_app
from vaelor_server.database.engine import engine
from vaelor_server.database.uow import UnitOfWork
from vaelor_server.persistence import (
    autosave_loop,
    save_all_players,
    save_character_position,
)
from vaelor_server.state import WorldState
from vaelor_server.world.grid import WorldGrid


async def test_sqlite_pragmas_enabled():
    async with engine.connect() as conn:
        foreign_keys = (await conn.exec_driver_sql("PRAGMA foreign_keys")).scalar_one()
        journal_mode = (await conn.exec_driver_sql("PRAGMA journal_mode")).scalar_one()
        busy_timeout = (await conn.exec_driver_sql("PRAGMA busy_timeout")).scalar_one()
    assert foreign_keys == 1
    assert str(journal_mode).lower() == "wal"
    assert int(busy_timeout) == config.SQLITE_BUSY_TIMEOUT_MS


async def test_foreign_key_cascade_deletes_character_and_sessions(client):
    account, character = await create_account("fkuser", character_name="fk_char")
    token = (await login(client, "fkuser"))["token"]
    assert token

    async with UnitOfWork() as uow:
        stored_account = await uow.accounts.get_by_id(account.id)
        await uow.accounts.delete(stored_account)

    async with UnitOfWork() as uow:
        assert await uow.characters.get_by_id(character.id) is None
        assert list(await uow.sessions.get_all(limit=100)) == []


def test_saved_position_validation():
    world = WorldState(WorldGrid())
    spawn = world.spawn_pos()
    assert world.validated_position(spawn) == spawn

    invalid_positions = [
        None,
        (0.0, 0.0, 0.0),
        (math.nan, 1.15, 4.92),
        (math.inf, 1.15, 4.92),
        (100000.0, 1.15, 100000.0),
        (0.0, -10.0, 4.92),
        (0.0, 1.15 + config.MAX_SAVED_Y_ABOVE_GROUND + 1.0, 4.92),
    ]
    for position in invalid_positions:
        assert world.validated_position(position) is None


async def test_invalid_saved_position_falls_back_to_spawn_on_connect(client):
    _, character = await create_account("badpos", character_name="badpos_char")
    async with UnitOfWork() as uow:
        stored = await uow.characters.get_by_id(character.id)
        await uow.characters.update(
            stored,
            position_x=99999.0,
            position_y=-100.0,
            position_z=99999.0,
        )

    token = (await login(client, "badpos"))["token"]
    ws = await client.ws_connect(
        "/ws",
        headers={
            "Authorization": f"Bearer {token}",
            "X-Character-Id": str(character.id),
        },
    )
    welcome = await ws.receive_json()
    assert welcome["type"] == "welcome"
    world = client.server.app["world"]
    player = world.players[str(character.id)]
    assert world.grid.chunk_at(player.x, player.z) is not None
    assert (player.x, player.z) != (99999.0, 99999.0)
    assert player.y > 0.0
    await ws.close()


async def test_save_character_position_retries_transient_errors(monkeypatch):
    _, character = await create_account("retrysave", character_name="retry_char")
    player = WorldState(WorldGrid()).add_player(
        str(character.id), "retry_char", config.ACCESS_PLAYER, position=(1.0, 1.15, 2.0)
    )
    player.x, player.y, player.z = 3.5, 1.15, 4.25

    real_uow = UnitOfWork
    calls = 0

    class FlakyUnitOfWork:
        def __init__(self) -> None:
            self._inner = None

        async def __aenter__(self):
            nonlocal calls
            calls += 1
            if calls < 3:
                raise RuntimeError("database is locked")
            self._inner = real_uow()
            return await self._inner.__aenter__()

        async def __aexit__(self, exc_type, exc, tb):
            return await self._inner.__aexit__(exc_type, exc, tb)

    monkeypatch.setattr("vaelor_server.persistence.UnitOfWork", FlakyUnitOfWork)
    monkeypatch.setattr(config, "SAVE_RETRY_DELAY_SECONDS", 0.0)

    assert await save_character_position(str(character.id), player) is True
    assert calls == 3

    async with UnitOfWork() as uow:
        stored = await uow.characters.get_by_id(character.id)
    assert (stored.position_x, stored.position_y, stored.position_z) == (
        3.5,
        1.15,
        4.25,
    )


async def test_save_all_players_and_shutdown_cleanup(monkeypatch):
    app = create_app()
    world = app["world"]
    _, first = await create_account("save1", character_name="save_one")
    _, second = await create_account("save2", character_name="save_two")

    p1 = world.add_player(
        str(first.id), "save_one", config.ACCESS_PLAYER, position=(1.0, 1.15, 2.0)
    )
    p1.x = 6.0
    p1.z = -3.0
    p2 = world.add_player(
        str(second.id), "save_two", config.ACCESS_PLAYER, position=(2.0, 1.15, 3.0)
    )
    p2.x = -8.5

    saved = await save_all_players(world)
    assert saved == 2

    p1.x = 10.0
    p2.z = 11.0
    app["game_loop"] = asyncio.create_task(asyncio.sleep(3600))
    app["autosave_loop"] = asyncio.create_task(asyncio.sleep(3600))
    await cleanup_background_tasks(app)

    async with UnitOfWork() as uow:
        c1 = await uow.characters.get_by_id(first.id)
        c2 = await uow.characters.get_by_id(second.id)
    assert (c1.position_x, c1.position_z) == (10.0, -3.0)
    assert (c2.position_x, c2.position_z) == (-8.5, 11.0)


async def test_autosave_loop_calls_save_all_players(monkeypatch):
    calls = []

    async def fake_save_all(world) -> int:
        calls.append(world)
        return 0

    monkeypatch.setattr("vaelor_server.persistence.save_all_players", fake_save_all)
    monkeypatch.setattr(config, "AUTOSAVE_INTERVAL_SECONDS", 0.01)

    world = WorldState(WorldGrid())
    task = asyncio.create_task(autosave_loop(world))
    await asyncio.sleep(0.04)
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    assert len(calls) >= 1
    assert all(item is world for item in calls)


async def test_character_names_are_unique_case_insensitively_for_cyrillic(client):
    await create_account("cyrillic")
    token = (await login(client, "cyrillic"))["token"]
    headers = {"Authorization": f"Bearer {token}"}

    response = await client.post(
        "/api/characters", headers=headers, json={"name": "Иван"}
    )
    assert response.status == 201

    for name in ("иван", "ИВАН", "ИвАн"):
        response = await client.post(
            "/api/characters", headers=headers, json={"name": name}
        )
        assert response.status == 409, name
        assert "занято" in (await response.json())["error"]


async def test_concurrent_character_creation_respects_limit_without_500(client):
    await create_account("raceacc")
    token = (await login(client, "raceacc"))["token"]
    headers = {"Authorization": f"Bearer {token}"}

    responses = await asyncio.gather(
        *(
            client.post(
                "/api/characters", headers=headers, json={"name": f"hero{index}"}
            )
            for index in range(config.MAX_CHARACTERS_PER_ACCOUNT + 5)
        )
    )
    statuses = [response.status for response in responses]
    for response in responses:
        await response.read()

    assert statuses.count(201) == config.MAX_CHARACTERS_PER_ACCOUNT
    assert statuses.count(409) == 5
    assert 500 not in statuses

    listing = await client.get("/api/characters", headers=headers)
    payload = await listing.json()
    assert len(payload["characters"]) == config.MAX_CHARACTERS_PER_ACCOUNT


async def test_concurrent_same_character_name_across_accounts_returns_conflict(client):
    await create_account("namea")
    await create_account("nameb")
    token_a = (await login(client, "namea"))["token"]
    token_b = (await login(client, "nameb"))["token"]

    responses = await asyncio.gather(
        client.post(
            "/api/characters",
            headers={"Authorization": f"Bearer {token_a}"},
            json={"name": "Общий"},
        ),
        client.post(
            "/api/characters",
            headers={"Authorization": f"Bearer {token_b}"},
            json={"name": "общий"},
        ),
    )
    statuses = sorted(response.status for response in responses)
    assert statuses == [201, 409]
    for response in responses:
        await response.read()


if __name__ == "__main__":
    pytest.main()
