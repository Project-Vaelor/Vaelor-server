from aiohttp.test_utils import TestClient

from vaelor_server.config import ACCESS_PLAYER
from vaelor_server.database.security import hash_password
from vaelor_server.database.uow import UnitOfWork


async def create_account(
    username: str,
    password: str = "secret-password",
    access_level: int = ACCESS_PLAYER,
    character_name: str | None = None,
):
    async with UnitOfWork() as uow:
        account = await uow.accounts.create(
            username=username,
            password=hash_password(password),
            access_level=access_level,
        )
        character = None
        if character_name is not None:
            character = await uow.characters.create(
                account_id=account.id, name=character_name
            )
    return account, character


async def login(client: TestClient, username: str, password: str = "secret-password"):
    response = await client.post(
        "/api/login", json={"username": username, "password": password}
    )
    assert response.status == 200, await response.text()
    return await response.json()
