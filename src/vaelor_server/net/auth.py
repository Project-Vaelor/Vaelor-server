from vaelor_server import config
from vaelor_server.database.models import AccountsModel, CharactersModel, SessionsModel
from vaelor_server.database.security import hash_session_token
from vaelor_server.database.uow import UnitOfWork
from vaelor_server.timeutils import ensure_utc, utcnow


def parse_bearer_token(authorization: str | None) -> str | None:
    if not authorization or len(authorization) > config.MAX_AUTHORIZATION_LENGTH:
        return None
    parts = authorization.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    if (
        not token
        or len(token) > config.MAX_TOKEN_LENGTH
        or any(ch.isspace() for ch in token)
    ):
        return None
    return token


async def authenticate_request(
    authorization: str | None,
) -> tuple[AccountsModel, SessionsModel] | None:
    token = parse_bearer_token(authorization)
    if token is None:
        return None

    token_hash = hash_session_token(token)
    now = utcnow()
    async with UnitOfWork() as uow:
        session = await uow.sessions.get_by_token_hash(token_hash)
        if session is None or session.revoked_at is not None:
            return None
        if ensure_utc(session.expires_at) <= now:
            return None
        account = await uow.accounts.get_by_id(session.account_id)
        if account is None:
            return None
        return account, session


async def account_by_token(authorization: str | None) -> AccountsModel | None:
    auth = await authenticate_request(authorization)
    if auth is None:
        return None
    return auth[0]


async def character_for_account(
    account_id: int, character_id: str | None
) -> CharactersModel | None:
    if not character_id or len(character_id) > 19 or not character_id.isdigit():
        return None
    async with UnitOfWork() as uow:
        character = await uow.characters.get_by_id(int(character_id))
    if character is None or character.account_id != account_id:
        return None
    return character
