from collections.abc import Sequence

from sqlalchemy import func, select

from vaelor_server.database.models.characters import CharactersModel
from vaelor_server.database.repositories.base import BaseRepository


def normalize_character_name(name: str) -> str:
    return name.strip().casefold()


class CharactersRepository(BaseRepository[CharactersModel]):
    model = CharactersModel

    async def create(self, **kwargs) -> CharactersModel:
        name = kwargs.get("name")
        if name is not None and "name_key" not in kwargs:
            kwargs["name_key"] = normalize_character_name(str(name))
        return await super().create(**kwargs)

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
            CharactersModel.name_key == normalize_character_name(name)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()
