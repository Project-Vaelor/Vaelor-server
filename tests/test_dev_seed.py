from vaelor_server.config import ACCESS_OBSERVER, ACCESS_PLAYER
from vaelor_server.database.seed import seed_dev_account
from vaelor_server.database.uow import UnitOfWork


async def test_clean_start_without_dev_flag_creates_no_accounts(monkeypatch):
    monkeypatch.delenv("VAELOR_DEV_SEED", raising=False)
    await seed_dev_account()

    async with UnitOfWork() as uow:
        assert list(await uow.accounts.get_all(limit=100)) == []


async def test_hardcoded_default_accounts_are_not_created(monkeypatch):
    monkeypatch.setenv("VAELOR_DEV_SEED", "1")
    monkeypatch.delenv("VAELOR_DEV_USERNAME", raising=False)
    monkeypatch.delenv("VAELOR_DEV_PASSWORD", raising=False)
    monkeypatch.delenv("VAELOR_DEV_ACCESS_LEVEL", raising=False)

    await seed_dev_account()

    async with UnitOfWork() as uow:
        accounts = list(await uow.accounts.get_all(limit=100))
    assert len(accounts) == 1
    assert accounts[0].username not in {"fazzyt", "test"}
    assert accounts[0].access_level == ACCESS_PLAYER
    assert accounts[0].access_level != ACCESS_OBSERVER


async def test_dev_account_uses_env_credentials(monkeypatch):
    monkeypatch.setenv("VAELOR_DEV_SEED", "1")
    monkeypatch.setenv("VAELOR_DEV_USERNAME", "local_dev")
    monkeypatch.setenv("VAELOR_DEV_PASSWORD", "env-password-123")

    await seed_dev_account()

    async with UnitOfWork() as uow:
        account = await uow.accounts.get_by_username("local_dev")
    assert account is not None
    assert account.access_level == ACCESS_PLAYER
