from vaelor_server.database.models.players import PlayersModel
from vaelor_server.database.repositories.base import BaseRepository


class PlayersRepository(BaseRepository[PlayersModel]):
    model = PlayersModel

    async def get_by_username(self, username: str) -> PlayersModel | None:
        return await self.get(username=username)
