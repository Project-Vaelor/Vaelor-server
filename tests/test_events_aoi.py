from vaelor_server import config
from vaelor_server.net.broadcast import Session, broadcast_tick
from vaelor_server.net.protocol import full_for_cells, player_entity
from vaelor_server.net.ws import handle_message
from vaelor_server.state import PlayerState, WorldState
from vaelor_server.world.grid import WorldGrid


def _outbox_events(session: Session) -> list[dict]:
    events: list[dict] = []
    for message in session.outbox:
        events.extend(message.get("events") or [])
    return events


def _event_texts(events: list[dict]) -> list[str]:
    return [str(event.get("text") or event.get("message") or "") for event in events]


def test_role_model_is_unified():
    assert config.ROLE_TITLE == {1: "player", 2: "moderator", 3: "observer"}
    for level, expected in (
        (config.ACCESS_PLAYER, "player"),
        (config.ACCESS_MODERATOR, "moderator"),
        (config.ACCESS_OBSERVER, "observer"),
    ):
        assert (
            player_entity(PlayerState(id="1", access_level=level))["role"] == expected
        )


async def test_aoi_filters_entities_and_routes_events(monkeypatch):
    monkeypatch.setattr(config, "AOI_RADIUS", 10.0)
    world = WorldState(WorldGrid())
    p1 = world.add_player("1", "alice", config.ACCESS_PLAYER, position=(1.0, 1.15, 1.0))
    p2 = world.add_player("2", "bob", config.ACCESS_PLAYER, position=(40.0, 1.15, 20.0))
    p3 = world.add_player("3", "carol", config.ACCESS_PLAYER, position=(5.0, 1.15, 5.0))

    cells = {(0, 0)}
    visible = full_for_cells(world, cells, origin=p1.pos, radius=config.AOI_RADIUS)
    assert set(visible["players"]) == {"1", "3"}
    assert "2" not in visible["players"]
    assert set(full_for_cells(world, cells, origin=None)["players"]) == {"1", "3"}
    # p2 в другой клетке; для его клетки AOI-фильтр не должен показывать дальних соседей.
    p2_cells = {(1, 0)}
    p2_visible = full_for_cells(
        world, p2_cells, origin=p2.pos, radius=config.AOI_RADIUS
    )
    assert "2" in p2_visible["players"]
    assert "1" not in p2_visible["players"]

    s1 = Session(ws=object(), player_id="1")
    s2 = Session(ws=object(), player_id="2")
    s3 = Session(ws=object(), player_id="3")
    sessions = {"s1": s1, "s2": s2, "s3": s3}

    world.emit(
        {
            "type": "chat_message",
            "player_id": "1",
            "username": "alice",
            "role": "player",
            "text": "near-chat",
        },
        position=p1.pos,
        radius=config.AOI_RADIUS,
    )
    world.emit(
        {"type": "interact_success", "player_id": "1", "message": "participant-only"},
        target_player_id="1",
    )
    world.emit(
        {"type": "interact_error", "player_id": "2", "message": "error-for-bob"},
        target_player_id="2",
    )
    world.emit(
        {
            "type": "chat_message",
            "player_id": "server",
            "username": "server",
            "role": "system",
            "text": "system-for-alice",
        },
        target_player_id="1",
    )
    world.emit(
        {
            "type": "chat_message",
            "player_id": "1",
            "username": "alice",
            "text": "cell-chat",
        },
        cell=(0, 0),
    )

    await broadcast_tick(world, sessions)

    e1 = _event_texts(_outbox_events(s1))
    e2 = _event_texts(_outbox_events(s2))
    e3 = _event_texts(_outbox_events(s3))
    for events in (_outbox_events(s1), _outbox_events(s2), _outbox_events(s3)):
        assert all("_route" not in event for event in events)

    assert "near-chat" in e1 and "near-chat" not in e2
    assert (
        "participant-only" in e1
        and "participant-only" not in e2
        and "participant-only" not in e3
    )
    assert "error-for-bob" in e2 and "error-for-bob" not in e1
    assert "system-for-alice" in e1 and "system-for-alice" not in e2
    assert "cell-chat" in e1 and "cell-chat" in e3 and "cell-chat" not in e2

    assert all(player in world.players for player in ("1", "2", "3"))
    assert p1.pos == (1.0, 1.15, 1.0)
    assert p2.pos == (40.0, 1.15, 20.0)
    assert p3.pos == (5.0, 1.15, 5.0)


async def test_spawn_errors_are_addressed_and_success_is_system_message(monkeypatch):
    monkeypatch.setattr(config, "AOI_RADIUS", 10.0)
    world = WorldState(WorldGrid())
    world.add_player(
        "observer", "Admin", config.ACCESS_OBSERVER, position=(1.0, 1.15, 1.0)
    )
    world.add_player(
        "player", "Player", config.ACCESS_PLAYER, position=(2.0, 1.15, 2.0)
    )
    observer_session = Session(ws=object(), player_id="observer")
    player_session = Session(ws=object(), player_id="player")

    await handle_message(
        world,
        player_session,
        {"type": "chat_message", "text": "/spawn ghost 1 2 3"},
    )
    assert len(world.events) == 1
    error = world.events.pop()
    assert error["type"] == "interact_error"
    assert error["player_id"] == "player"
    assert error["_route"]["target_player_id"] == "player"

    await handle_message(
        world,
        observer_session,
        {"type": "chat_message", "text": "/spawn ghost nan 2 3"},
    )
    error = world.events.pop()
    assert error["type"] == "interact_error"
    assert error["player_id"] == "observer"
    assert error["_route"]["target_player_id"] == "observer"
    assert "ghost" not in world.npcs

    await handle_message(
        world,
        observer_session,
        {"type": "chat_message", "text": "/spawn ghost 1 2"},
    )
    error = world.events.pop()
    assert error["type"] == "interact_error"
    assert error["player_id"] == "observer"
    assert error["_route"]["target_player_id"] == "observer"

    await handle_message(
        world,
        observer_session,
        {"type": "chat_message", "text": "/spawn ghost 1.5 2.5 3.5"},
    )
    assert "ghost" in world.npcs
    success = world.events.pop()
    assert success["type"] == "chat_message"
    assert success["player_id"] == "server"
    assert success["username"] == "server"
    assert success["role"] == "system"
    assert success["text"] == "NPC ghost заспавнен"
    assert success["_route"]["target_player_id"] == "observer"

    world.emit(success)
    sessions = {"observer": observer_session, "player": player_session}
    await broadcast_tick(world, sessions)
    observer_events = _event_texts(_outbox_events(observer_session))
    player_events = _event_texts(_outbox_events(player_session))
    assert "NPC ghost заспавнен" in observer_events
    assert "NPC ghost заспавнен" not in player_events
