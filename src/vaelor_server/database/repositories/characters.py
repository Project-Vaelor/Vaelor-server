from collections.abc import Sequence

from sqlalchemy import func, select

from vaelor_server.database.models.characters import CharactersModel
from vaelor_server.database.repositories.base import BaseRepository


class CharactersRepository(BaseRepository[CharactersModel]):
    model = CharactersModel

    async def list_by_account(self, account_id: int) -> Sequence[CharactersModel]:
        stmt = (
            select(CharactersModel)
            .where(CharactersModel.account_id == account_id)
            .order_by(CharactersModel.id)
        )
        result = await self.session.execute(stmt)
        return result.scalars().all()

    async def count_by_account(self, account_id: int) -> int:
        stmt = (
            select(func.count())
            .select_from(CharactersModel)
            .where(CharactersModel.account_id == account_id)
        )
        result = await self.session.execute(stmt)
        return int(result.scalar_one())

    async def get_by_name(self, name: str) -> CharactersModel | None:
        stmt = select(CharactersModel).where(
            func.lower(CharactersModel.name) == name.lower()
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()
