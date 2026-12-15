from vaelor_server.database.models import AccountsModel, CharactersModel
from vaelor_server.database.uow import UnitOfWork


async def account_by_token(token: str | None) -> AccountsModel | None:
    if not token or not token.isdigit():
        return None
    async with UnitOfWork() as uow:
        return await uow.accounts.get_by_id(int(token))


async def character_for_account(
    account_id: int, character_id: str | None
) -> CharactersModel | None:
    if not character_id or not character_id.isdigit():
        return None
    async with UnitOfWork() as uow:
        character = await uow.characters.get_by_id(int(character_id))
    if character is None or character.account_id != account_id:
        return None
    return character
