from vaelor_server.database.models import PlayersModel
from vaelor_server.database.uow import UnitOfWork


async def account_by_token(token: str | None) -> PlayersModel | None:
    if not token or not token.isdigit():
        return None
    async with UnitOfWork() as uow:
        return await uow.players.get_by_id(int(token))
