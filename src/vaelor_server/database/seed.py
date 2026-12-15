from vaelor_server.config import ACCESS_GM, ACCESS_PLAYER
from vaelor_server.database.security import hash_password
from vaelor_server.database.uow import UnitOfWork

DEFAULT_ACCOUNTS = (
    ("fazzyt", "1234", ACCESS_GM),
    ("test", "1234", ACCESS_PLAYER),
)


async def seed_default_players() -> None:
    async with UnitOfWork() as uow:
        for username, password, access_level in DEFAULT_ACCOUNTS:
            account = await uow.accounts.get_by_username(username)
            if account is not None:
                continue
            account = await uow.accounts.create(
                username=username,
                password=hash_password(password),
                access_level=access_level,
            )
            await uow.characters.create(account_id=account.id, name=username)
