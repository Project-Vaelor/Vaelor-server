import asyncio
import hashlib
import logging
import threading
import time

import pytest

from tests.helpers import create_account, login
from vaelor_server import config
from vaelor_server.database import security
from vaelor_server.database.uow import UnitOfWork
from vaelor_server.net import http_api
from vaelor_server.net.login_limiter import LoginRateLimiter


def _legacy_hash(password: str, salt: str = "00112233445566778899aabbccddeeff") -> str:
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt), 200_000
    ).hex()
    return f"pbkdf2_sha256$200000${salt}${digest}"


async def _create_legacy_account(username: str, encoded: str) -> None:
    async with UnitOfWork() as uow:
        await uow.accounts.create(
            username=username,
            password=encoded,
            access_level=config.ACCESS_PLAYER,
        )


def _set_limiter(client, **overrides) -> LoginRateLimiter:
    params = {
        "ip_capacity": 100,
        "ip_refill_rate": 100.0,
        "account_capacity": 100,
        "account_refill_rate": 100.0,
        "backoff_after": 100,
        "backoff_base": 0.0,
        "backoff_max": 0.0,
        "failure_window": 60.0,
        "idle_ttl": 600.0,
        "max_entries": 1000,
    }
    params.update(overrides)
    replacement = LoginRateLimiter(**params)
    limiter = client.server.app["login_limiter"]
    limiter.__dict__.update(replacement.__dict__)
    return limiter


def _make_limiter(**overrides) -> LoginRateLimiter:
    params = {
        "ip_capacity": 100,
        "ip_refill_rate": 1.0,
        "account_capacity": 100,
        "account_refill_rate": 1.0,
        "backoff_after": 3,
        "backoff_base": 0.5,
        "backoff_max": 4.0,
        "failure_window": 60.0,
        "idle_ttl": 600.0,
        "max_entries": 100,
    }
    params.update(overrides)
    return LoginRateLimiter(**params)


def test_password_hash_uses_current_version_and_iterations():
    assert security.ALGORITHM == "pbkdf2_sha256"
    assert security.ITERATIONS >= 600_000
    encoded = security.hash_password("correct horse battery staple")
    parts = encoded.split("$")
    assert len(parts) == 5
    assert parts[0] == security.ALGORITHM
    assert int(parts[1]) == security.PARAMS_VERSION
    assert int(parts[2]) == security.ITERATIONS
    assert security.verify_password("correct horse battery staple", encoded)
    assert not security.verify_password("wrong", encoded)
    assert not security.needs_rehash(encoded)


def test_legacy_hash_verifies_and_requires_rehash():
    legacy = _legacy_hash("old-secret")
    assert security.parse_password_hash(legacy) is not None
    assert security.verify_password("old-secret", legacy)
    assert not security.verify_password("wrong", legacy)
    assert security.needs_rehash(legacy)


@pytest.mark.parametrize(
    "stored",
    [
        "",
        "plain-text",
        "sha256$abc$def$ghi",
        "pbkdf2_sha256$200000$zz$00",
        "pbkdf2_sha256$2$0$00$" + "0" * 64,
        "pbkdf2_sha256$99$600000$00$" + "0" * 64,
    ],
)
def test_invalid_stored_hash_is_rejected_and_needs_rehash(stored):
    assert security.parse_password_hash(stored) is None
    assert not security.verify_password("anything", stored)
    assert security.needs_rehash(stored)


async def test_login_upgrades_legacy_hash_on_success(client):
    legacy = _legacy_hash("legacy-password")
    await _create_legacy_account("legacyuser", legacy)

    data = await login(client, "legacyuser", "legacy-password")
    assert data["token"]

    async with UnitOfWork() as uow:
        account = await uow.accounts.get_by_username("legacyuser")
        assert account is not None
        upgraded = account.password
    assert upgraded != legacy
    assert not security.needs_rehash(upgraded)
    assert security.verify_password("legacy-password", upgraded)

    second = await login(client, "legacyuser", "legacy-password")
    assert second["token"]


async def test_wrong_password_does_not_upgrade_legacy_hash(client):
    legacy = _legacy_hash("legacy-password")
    await _create_legacy_account("legacywrong", legacy)

    response = await client.post(
        "/api/login",
        json={"username": "legacywrong", "password": "wrong-password"},
    )
    assert response.status == 401
    async with UnitOfWork() as uow:
        account = await uow.accounts.get_by_username("legacywrong")
        assert account is not None
        assert account.password == legacy


async def test_login_pbkdf2_runs_off_event_loop_and_upgrades_hash(client, monkeypatch):
    legacy = _legacy_hash("thread-password")
    await _create_legacy_account("threaduser", legacy)

    main_thread = threading.get_ident()
    calls: list[int] = []
    real_pbkdf2 = hashlib.pbkdf2_hmac

    def slow_pbkdf2(*args, **kwargs):
        calls.append(threading.get_ident())
        time.sleep(0.15)
        return real_pbkdf2(*args, **kwargs)

    monkeypatch.setattr(security.hashlib, "pbkdf2_hmac", slow_pbkdf2)
    loop = asyncio.get_running_loop()
    started = loop.time()
    task = asyncio.create_task(login(client, "threaduser", "thread-password"))
    await asyncio.sleep(0.03)
    elapsed = loop.time() - started

    assert elapsed < 0.12
    assert not task.done()

    data = await task
    assert data["token"]
    assert len(calls) == 2
    assert all(thread_id != main_thread for thread_id in calls)


async def test_login_failures_are_logged_without_passwords(client, caplog):
    await create_account("knownuser")
    caplog.set_level(logging.WARNING, logger="vaelor_server.net.http_api")

    attempts = (
        ("ghostuser", "UnknownSecret!321"),
        ("knownuser", "WrongSecret!123"),
    )
    for username, password in attempts:
        response = await client.post(
            "/api/login",
            json={"username": username, "password": password},
        )
        assert response.status == 401
        body = await response.json()
        assert body["error"] == "Неверный логин или пароль"

    logs = "\n".join(record.getMessage() for record in caplog.records)
    assert "username='ghostuser'" in logs
    assert "reason=unknown_user" in logs
    assert "username='knownuser'" in logs
    assert "reason=invalid_password" in logs
    assert "ip=" in logs
    assert "UnknownSecret!321" not in logs
    assert "WrongSecret!123" not in logs


async def test_login_rate_limit_blocks_flood_without_pbkdf2(
    client, monkeypatch, caplog
):
    await create_account("flooduser")
    _set_limiter(
        client,
        account_capacity=2,
        account_refill_rate=0.01,
        ip_capacity=100,
        ip_refill_rate=1.0,
        backoff_after=100,
        backoff_base=0.0,
        backoff_max=0.0,
    )
    calls: list[int] = []
    real_pbkdf2 = hashlib.pbkdf2_hmac

    def counting_pbkdf2(*args, **kwargs):
        calls.append(threading.get_ident())
        return real_pbkdf2(*args, **kwargs)

    monkeypatch.setattr(security.hashlib, "pbkdf2_hmac", counting_pbkdf2)
    caplog.set_level(logging.WARNING, logger="vaelor_server.net.http_api")

    for _ in range(2):
        response = await client.post(
            "/api/login",
            json={"username": "flooduser", "password": "wrong-secret"},
        )
        assert response.status == 401
    assert len(calls) == 2

    for _ in range(4):
        response = await client.post(
            "/api/login",
            json={"username": "flooduser", "password": "wrong-secret"},
        )
        assert response.status == 429
        assert int(response.headers["Retry-After"]) >= 1
        body = await response.json()
        assert "Слишком много" in body["error"]
    assert len(calls) == 2

    logs = "\n".join(record.getMessage() for record in caplog.records)
    assert "login failed" in logs
    assert "invalid_password" in logs
    assert "login rate limited" in logs
    assert "wrong-secret" not in logs


async def test_login_backoff_delays_after_failures(client, monkeypatch):
    await create_account("backoffuser")
    _set_limiter(
        client,
        backoff_after=1,
        backoff_base=0.15,
        backoff_max=0.15,
    )
    monkeypatch.setattr(http_api, "verify_password", lambda password, stored: False)

    response = await client.post(
        "/api/login",
        json={"username": "backoffuser", "password": "wrong-secret"},
    )
    assert response.status == 401

    started = time.perf_counter()
    response = await client.post(
        "/api/login",
        json={"username": "backoffuser", "password": "wrong-secret"},
    )
    elapsed = time.perf_counter() - started
    assert response.status == 401
    assert elapsed >= 0.14


def test_token_bucket_limits_by_ip_and_refills():
    limiter = _make_limiter(ip_capacity=2, ip_refill_rate=1.0)
    assert limiter.check("10.0.0.1", "a", now=0.0) == 0.0
    assert limiter.check("10.0.0.1", "b", now=0.0) == 0.0
    retry = limiter.check("10.0.0.1", "c", now=0.1)
    assert retry == pytest.approx(0.9)
    assert limiter.check("10.0.0.2", "c", now=0.1) == 0.0
    assert limiter.check("10.0.0.1", "d", now=1.1) == 0.0


def test_token_bucket_limits_by_account_across_ips():
    limiter = _make_limiter(account_capacity=2, account_refill_rate=1.0)
    assert limiter.check("10.0.0.1", "same", now=0.0) == 0.0
    assert limiter.check("10.0.0.2", "same", now=0.0) == 0.0
    retry = limiter.check("10.0.0.3", "same", now=0.2)
    assert retry == pytest.approx(0.8)
    assert limiter.check("10.0.0.1", "other", now=0.2) == 0.0


def test_backoff_grows_after_failures_and_caps():
    limiter = _make_limiter(
        backoff_after=3,
        backoff_base=0.5,
        backoff_max=4.0,
    )
    for _ in range(2):
        limiter.record_failure("1.1.1.1", "acct", now=0.0)
        assert limiter.backoff_delay("1.1.1.1", "acct", now=0.0) == 0.0

    limiter.record_failure("1.1.1.1", "acct", now=0.0)
    assert limiter.backoff_delay("1.1.1.1", "acct", now=0.0) == pytest.approx(0.5)

    limiter.record_failure("1.1.1.1", "acct", now=0.0)
    assert limiter.backoff_delay("1.1.1.1", "acct", now=0.0) == pytest.approx(1.0)

    limiter.record_failure("1.1.1.1", "acct", now=0.0)
    assert limiter.backoff_delay("1.1.1.1", "acct", now=0.0) == pytest.approx(2.0)

    limiter.record_failure("1.1.1.1", "acct", now=0.0)
    assert limiter.backoff_delay("1.1.1.1", "acct", now=0.0) == pytest.approx(4.0)

    limiter.record_failure("1.1.1.1", "acct", now=0.0)
    assert limiter.backoff_delay("1.1.1.1", "acct", now=0.0) == pytest.approx(4.0)


def test_backoff_applies_per_ip_and_expires():
    limiter = _make_limiter(
        backoff_after=2,
        backoff_base=0.5,
        backoff_max=4.0,
        failure_window=10.0,
    )
    limiter.record_failure("9.9.9.9", "first", now=0.0)
    limiter.record_failure("9.9.9.9", "second", now=0.0)
    assert limiter.backoff_delay("9.9.9.9", "third", now=0.0) == pytest.approx(0.5)
    assert limiter.backoff_delay("9.9.9.9", "third", now=10.5) == 0.0


def test_success_resets_account_failures():
    limiter = _make_limiter(backoff_after=2, backoff_base=0.5)
    limiter.record_failure("2.2.2.2", "acct", now=0.0)
    limiter.record_failure("3.3.3.3", "acct", now=0.0)
    assert limiter.backoff_delay("4.4.4.4", "acct", now=0.0) == pytest.approx(0.5)

    limiter.record_success("4.4.4.4", "acct", now=0.0)
    assert limiter.backoff_delay("4.4.4.4", "acct", now=0.0) == 0.0


def test_limiter_prunes_stale_and_bounded_entries():
    limiter = _make_limiter(idle_ttl=5.0, max_entries=2)
    assert limiter.check("old-ip", "old-acct", now=0.0) == 0.0
    assert limiter.check("new-ip", "new-acct", now=10.0) == 0.0
    assert "old-ip" not in limiter._ip_entries
    assert "old-acct" not in limiter._account_entries

    assert limiter.check("ip-1", "acct-1", now=10.0) == 0.0
    assert limiter.check("ip-2", "acct-2", now=10.0) == 0.0
    assert limiter.check("ip-3", "acct-3", now=10.0) == 0.0
    assert len(limiter._ip_entries) == 2
    assert len(limiter._account_entries) == 2
