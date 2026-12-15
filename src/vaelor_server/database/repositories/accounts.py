from vaelor_server.database.models.accounts import AccountsModel
from vaelor_server.database.repositories.base import BaseRepository


class AccountsRepository(BaseRepository[AccountsModel]):
    model = AccountsModel

    async def get_by_username(self, username: str) -> AccountsModel | None:
        return await self.get(username=username)
