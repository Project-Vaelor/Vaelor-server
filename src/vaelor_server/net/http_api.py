import asyncio
import logging
import math
import re

from aiohttp import web
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from .. import config
from ..database.models.characters import CharactersModel
from ..database.security import (
    DUMMY_PASSWORD_HASH,
    generate_session_token,
    hash_password,
    hash_session_token,
    needs_rehash,
    verify_password,
)
from ..database.uow import UnitOfWork
from ..schemas.messages import (
    CreateCharacterRequest,
    LoginRequest,
    LogoutRequest,
)
from ..state import WorldState
from ..timeutils import utcnow
from .auth import account_by_token, authenticate_request
from .login_limiter import LoginRateLimiter
from .player_sessions import PlayerSessionRegistry
from .validation import InvalidMessage, loads_strict_json

logger = logging.getLogger(__name__)

NAME_RE = re.compile(r"^[A-Za-zА-Яа-яЁё0-9_]{2,32}$")


def _character_json(character: CharactersModel) -> dict:
    return {
        "id": character.id,
        "name": character.name,
        "level": character.level,
        "x": character.position_x,
        "y": character.position_y,
        "z": character.position_z,
    }


def _bad_request(message: str = "Некорректные данные запроса") -> web.Response:
    return web.json_response({"error": message}, status=400)


def _rate_limited(retry_after: float) -> web.Response:
    return web.json_response(
        {"error": "Слишком много попыток входа. Повторите позже."},
        status=429,
        headers={"Retry-After": str(max(1, math.ceil(retry_after)))},
    )


async def _read_json_object(
    request: web.Request, *, required: bool = True
) -> dict | None:
    if not required and not request.can_read_body:
        return None
    raw = await request.read()
    if not raw:
        if required:
            raise InvalidMessage("Пустое тело запроса")
        return None
    data = loads_strict_json(raw)
    if not isinstance(data, dict):
        raise InvalidMessage("Тело запроса должно быть JSON-объектом")
    return data


async def login_handler(request: web.Request) -> web.Response:
    try:
        data = await _read_json_object(request)
    except InvalidMessage as exc:
        return _bad_request(str(exc))
    try:
        payload = LoginRequest.model_validate(data)
    except ValidationError:
        return _bad_request()

    limiter: LoginRateLimiter = request.app["login_limiter"]
    client_ip = request.remote or "unknown"
    username = payload.username

    retry_after = limiter.check(client_ip, username)
    if retry_after > 0:
        logger.warning(
            "login rate limited: username=%r ip=%s retry_after=%.2fs",
            username,
            client_ip,
            retry_after,
        )
        return _rate_limited(retry_after)

    delay = limiter.backoff_delay(client_ip, username)
    if delay > 0:
        await asyncio.sleep(delay)

    async with UnitOfWork() as uow:
        account = await uow.accounts.get_by_username(username)
        stored_hash = account.password if account is not None else DUMMY_PASSWORD_HASH
        password_ok = await asyncio.to_thread(
            verify_password, payload.password, stored_hash
        )
        if account is None or not password_ok:
            failures = limiter.record_failure(client_ip, username)
            logger.warning(
                "login failed: username=%r ip=%s reason=%s failures=%d",
                username,
                client_ip,
                "unknown_user" if account is None else "invalid_password",
                failures,
            )
            return web.json_response({"error": "Неверный логин или пароль"}, status=401)

        limiter.record_success(client_ip, username)

        if needs_rehash(account.password):
            upgraded_hash = await asyncio.to_thread(hash_password, payload.password)
            await uow.accounts.update(account, password=upgraded_hash)
            logger.info("login password hash upgraded: username=%r", username)

        token = generate_session_token()
        now = utcnow()
        expires_at = now + config.SESSION_TTL
        await uow.sessions.create(
            account_id=account.id,
            token_hash=hash_session_token(token),
            created_at=now,
            expires_at=expires_at,
            revoked_at=None,
        )

    return web.json_response(
        {
            "token": token,
            "username": account.username,
            "access_level": account.access_level,
            "max_characters": config.MAX_CHARACTERS_PER_ACCOUNT,
            "expires_at": expires_at.isoformat(),
        },
        status=200,
    )


async def logout_handler(request: web.Request) -> web.Response:
    auth = await authenticate_request(request.headers.get("Authorization"))
    if auth is None:
        return web.json_response({"error": "Unauthorized"}, status=401)

    account, session = auth
    revoke_all = request.query.get("all", "").lower() in {"1", "true", "yes"}
    try:
        data = await _read_json_object(request, required=False)
        if data is not None:
            payload = LogoutRequest.model_validate(data)
            revoke_all = revoke_all or payload.all
    except InvalidMessage as exc:
        return _bad_request(str(exc))
    except ValidationError:
        return _bad_request()

    async with UnitOfWork() as uow:
        if revoke_all:
            await uow.sessions.revoke_all_for_account(account.id, utcnow())
        else:
            stored = await uow.sessions.get_by_id(session.id)
            if stored is not None and stored.revoked_at is None:
                await uow.sessions.update(stored, revoked_at=utcnow())

    return web.json_response({"ok": True}, status=200)


async def characters_handler(request: web.Request) -> web.Response:
    account = await account_by_token(request.headers.get("Authorization"))
    if account is None:
        return web.json_response({"error": "Unauthorized"}, status=401)

    async with UnitOfWork() as uow:
        characters = await uow.characters.list_by_account(account.id)

    return web.json_response(
        {
            "characters": [_character_json(c) for c in characters],
            "max_characters": config.MAX_CHARACTERS_PER_ACCOUNT,
        },
        status=200,
    )


async def create_character_handler(request: web.Request) -> web.Response:
    account = await account_by_token(request.headers.get("Authorization"))
    if account is None:
        return web.json_response({"error": "Unauthorized"}, status=401)

    try:
        data = await _read_json_object(request)
        payload = CreateCharacterRequest.model_validate(data)
    except InvalidMessage as exc:
        return _bad_request(str(exc))
    except ValidationError:
        return _bad_request("Некорректные данные персонажа")

    name = payload.name
    if not NAME_RE.fullmatch(name):
        return _bad_request("Имя: 2–32 символа, буквы, цифры и подчёркивание")

    locks: dict[int, asyncio.Lock] = request.app["character_creation_locks"]
    lock = locks.setdefault(account.id, asyncio.Lock())
    world: WorldState = request.app["world"]

    async with lock:
        try:
            async with UnitOfWork() as uow:
                count = await uow.characters.count_by_account(account.id)
                if count >= config.MAX_CHARACTERS_PER_ACCOUNT:
                    return web.json_response(
                        {"error": "Достигнут лимит персонажей на аккаунте"},
                        status=409,
                    )
                if await uow.characters.get_by_name(name) is not None:
                    return web.json_response(
                        {"error": "Имя персонажа уже занято"}, status=409
                    )
                x, y, z = world.spawn_pos()
                character = await uow.characters.create(
                    account_id=account.id,
                    name=name,
                    level=1,
                    position_x=x,
                    position_y=y,
                    position_z=z,
                )
        except IntegrityError:
            logger.warning(
                "Конфликт при создании персонажа: account=%s name=%r",
                account.id,
                name,
            )
            return web.json_response({"error": "Имя персонажа уже занято"}, status=409)

    return web.json_response({"character": _character_json(character)}, status=201)


async def delete_character_handler(request: web.Request) -> web.Response:
    account = await account_by_token(request.headers.get("Authorization"))
    if account is None:
        return web.json_response({"error": "Unauthorized"}, status=401)

    raw_character_id = request.match_info["character_id"]
    if not raw_character_id.isdigit() or len(raw_character_id) > 19:
        return _bad_request("Bad character id")
    try:
        character_id = int(raw_character_id)
    except ValueError:
        return _bad_request("Bad character id")

    world: WorldState = request.app["world"]
    registry: PlayerSessionRegistry = request.app["player_registry"]
    async with UnitOfWork() as uow:
        character = await uow.characters.get_by_id(character_id)
        if character is None or character.account_id != account.id:
            return web.json_response({"error": "Персонаж не найден"}, status=404)

    player_id = str(character_id)
    reservation = registry.reserve(player_id, world)
    if reservation is None:
        return web.json_response({"error": "Персонаж в игре"}, status=409)

    slot_lock = registry.lock_for(player_id)
    lock_held = False
    try:
        await slot_lock.acquire()
        lock_held = True
        async with UnitOfWork() as uow:
            character = await uow.characters.get_by_id(character_id)
            if character is None or character.account_id != account.id:
                return web.json_response({"error": "Персонаж не найден"}, status=404)
            await uow.characters.delete(character)
    finally:
        if lock_held:
            registry.release(player_id, reservation)
            slot_lock.release()
        else:
            registry.release(player_id, reservation)
        registry.cleanup(player_id)

    return web.json_response({"ok": True}, status=200)


async def chunk_handler(request: web.Request) -> web.Response:
    if await account_by_token(request.headers.get("Authorization")) is None:
        return web.Response(status=401, text="Unauthorized")

    try:
        cx = int(request.match_info["cx"])
        cz = int(request.match_info["cz"])
    except ValueError:
        return web.Response(status=400, text="Bad cell")

    world: WorldState = request.app["world"]
    chunk = world.grid.get((cx, cz))
    if chunk is None:
        return web.Response(status=404, text="No chunk")

    return web.json_response(chunk.raw)
