import asyncio
import os
import secrets

from vaelor_server.config import ACCESS_MODERATOR, ACCESS_OBSERVER, ACCESS_PLAYER
from vaelor_server.database.security import hash_password
from vaelor_server.database.uow import UnitOfWork

TRUE_VALUES = {"1", "true", "yes", "on"}


def dev_seed_enabled() -> bool:
    return os.getenv("VAELOR_DEV_SEED", "").strip().lower() in TRUE_VALUES


def _dev_access_level() -> int:
    raw = os.getenv("VAELOR_DEV_ACCESS_LEVEL", str(ACCESS_PLAYER)).strip()
    try:
        level = int(raw)
    except ValueError:
        return ACCESS_PLAYER
    if level in {ACCESS_PLAYER, ACCESS_MODERATOR, ACCESS_OBSERVER}:
        return level
    return ACCESS_PLAYER


async def seed_dev_account() -> None:
    if not dev_seed_enabled():
        return

    username = os.getenv("VAELOR_DEV_USERNAME", "dev").strip() or "dev"
    password = os.getenv("VAELOR_DEV_PASSWORD", "")
    generated = not password
    if generated:
        password = secrets.token_urlsafe(12)
    access_level = _dev_access_level()

    async with UnitOfWork() as uow:
        if await uow.accounts.get_by_username(username) is not None:
            return
        account = await uow.accounts.create(
            username=username,
            password=await asyncio.to_thread(hash_password, password),
            access_level=access_level,
        )
        if await uow.characters.get_by_name(username) is None:
            await uow.characters.create(account_id=account.id, name=username)

    if generated:
        print(
            "[dev-seed] Создан dev-аккаунт "
            f"{username!r} (access_level={access_level}). "
            f"Сгенерированный пароль: {password}",
            flush=True,
        )
    else:
        print(
            "[dev-seed] Создан dev-аккаунт "
            f"{username!r} (access_level={access_level}).",
            flush=True,
        )
