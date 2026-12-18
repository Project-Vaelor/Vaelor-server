import argparse
import asyncio
import getpass
import os
import sys

from vaelor_server.config import ACCESS_OBSERVER, ACCESS_PLAYER
from vaelor_server.database.security import hash_password
from vaelor_server.database.uow import UnitOfWork
from vaelor_server.timeutils import utcnow

PASSWORD_ENV = "VAELOR_ACCOUNT_PASSWORD"


def _resolve_password(value: str | None) -> str:
    if value:
        return value
    env_value = os.getenv(PASSWORD_ENV, "")
    if env_value:
        return env_value
    if not sys.stdin.isatty():
        raise SystemExit(
            f"Пароль не задан: используйте --password или переменную {PASSWORD_ENV}"
        )
    password = getpass.getpass("Пароль: ")
    confirm = getpass.getpass("Повторите пароль: ")
    if password != confirm:
        raise SystemExit("Пароли не совпадают")
    if not password:
        raise SystemExit("Пароль не может быть пустым")
    return password


async def _create_account(args: argparse.Namespace) -> int:
    username = args.username.strip()
    if not username:
        print("Имя аккаунта не может быть пустым", file=sys.stderr)
        return 1
    password = _resolve_password(args.password)
    access_level = ACCESS_OBSERVER if args.admin else ACCESS_PLAYER

    async with UnitOfWork() as uow:
        if await uow.accounts.get_by_username(username) is not None:
            print(f"Аккаунт {username!r} уже существует", file=sys.stderr)
            return 1
        account = await uow.accounts.create(
            username=username,
            password=await asyncio.to_thread(hash_password, password),
            access_level=access_level,
        )
    print(f"Создан аккаунт {account.username!r} (id={account.id}).")
    return 0


async def _set_password(args: argparse.Namespace) -> int:
    password = _resolve_password(args.password)
    async with UnitOfWork() as uow:
        account = await uow.accounts.get_by_username(args.username)
        if account is None:
            print(f"Аккаунт {args.username!r} не найден", file=sys.stderr)
            return 1
        await uow.accounts.update(
            account,
            password=await asyncio.to_thread(hash_password, password),
        )
        revoked = 0
        if not args.no_revoke_sessions:
            revoked = await uow.sessions.revoke_all_for_account(account.id, utcnow())
    print(f"Пароль аккаунта {args.username!r} изменён; отозвано сессий: {revoked}.")
    return 0


async def _revoke_sessions(args: argparse.Namespace) -> int:
    async with UnitOfWork() as uow:
        account = await uow.accounts.get_by_username(args.username)
        if account is None:
            print(f"Аккаунт {args.username!r} не найден", file=sys.stderr)
            return 1
        revoked = await uow.sessions.revoke_all_for_account(account.id, utcnow())
    print(f"Отозвано сессий аккаунта {args.username!r}: {revoked}.")
    return 0


async def _delete_account(args: argparse.Namespace) -> int:
    async with UnitOfWork() as uow:
        account = await uow.accounts.get_by_username(args.username)
        if account is None:
            print(f"Аккаунт {args.username!r} не найден", file=sys.stderr)
            return 1
        await uow.sessions.delete_for_account(account.id)
        for character in await uow.characters.list_by_account(account.id):
            await uow.characters.delete(character)
        await uow.accounts.delete(account)
    print(f"Аккаунт {args.username!r} удалён.")
    return 0


async def _list_accounts(_args: argparse.Namespace) -> int:
    async with UnitOfWork() as uow:
        accounts = await uow.accounts.get_all(limit=1000)
    for account in accounts:
        print(f"{account.id}\t{account.username}\taccess_level={account.access_level}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vaelor-server-admin",
        description="Управление аккаунтами Vaelor-server",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    create = subparsers.add_parser("create-account", help="Создать аккаунт")
    create.add_argument("--username", required=True)
    create.add_argument("--password", default=None)
    create.add_argument(
        "--admin",
        action="store_true",
        help="Выдать максимальный уровень доступа (observer)",
    )
    create.set_defaults(func=_create_account)

    set_password = subparsers.add_parser(
        "set-password", help="Сменить пароль и отозвать сессии"
    )
    set_password.add_argument("--username", required=True)
    set_password.add_argument("--password", default=None)
    set_password.add_argument("--no-revoke-sessions", action="store_true")
    set_password.set_defaults(func=_set_password)

    revoke = subparsers.add_parser(
        "revoke-sessions", help="Отозвать все сессии аккаунта"
    )
    revoke.add_argument("--username", required=True)
    revoke.set_defaults(func=_revoke_sessions)

    delete = subparsers.add_parser("delete-account", help="Удалить аккаунт")
    delete.add_argument("--username", required=True)
    delete.set_defaults(func=_delete_account)

    list_accounts = subparsers.add_parser("list-accounts", help="Список аккаунтов")
    list_accounts.set_defaults(func=_list_accounts)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    raise SystemExit(asyncio.run(args.func(args)))


if __name__ == "__main__":
    main()
