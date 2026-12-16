from types import TracebackType
from typing import Self

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vaelor_server.database.engine import async_session_factory
from vaelor_server.database.repositories.accounts import AccountsRepository
from vaelor_server.database.repositories.characters import CharactersRepository
from vaelor_server.database.repositories.sessions import SessionsRepository


class UnitOfWork:
    session: AsyncSession | None = None
    accounts: AccountsRepository | None = None
    characters: CharactersRepository | None = None
    sessions: SessionsRepository | None = None

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] = async_session_factory,
    ) -> None:
        self._session_factory = session_factory

    async def __aenter__(self) -> Self:
        self.session = self._session_factory()
        self.accounts = AccountsRepository(self.session)
        self.characters = CharactersRepository(self.session)
        self.sessions = SessionsRepository(self.session)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        session = self.session
        if session is None:
            return
        try:
            if exc_type is None:
                await session.commit()
            else:
                await session.rollback()
        finally:
            await session.close()
            self.session = None
            self.accounts = None
            self.characters = None
            self.sessions = None

    async def commit(self) -> None:
        if self.session is not None:
            await self.session.commit()

    async def rollback(self) -> None:
        if self.session is not None:
            await self.session.rollback()
