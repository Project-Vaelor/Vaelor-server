from datetime import datetime

from sqlalchemy import delete, update

from vaelor_server.database.models.sessions import SessionsModel
from vaelor_server.database.repositories.base import BaseRepository


class SessionsRepository(BaseRepository[SessionsModel]):
    model = SessionsModel

    async def get_by_token_hash(self, token_hash: str) -> SessionsModel | None:
        return await self.get(token_hash=token_hash)

    async def revoke_all_for_account(
        self, account_id: int, revoked_at: datetime
    ) -> int:
        stmt = (
            update(SessionsModel)
            .where(
                SessionsModel.account_id == account_id,
                SessionsModel.revoked_at.is_(None),
            )
            .values(revoked_at=revoked_at)
        )
        result = await self.session.execute(stmt)
        await self.session.flush()
        return int(result.rowcount or 0)

    async def delete_for_account(self, account_id: int) -> None:
        stmt = delete(SessionsModel).where(SessionsModel.account_id == account_id)
        await self.session.execute(stmt)
        await self.session.flush()
