import hashlib
import hmac
import os
import secrets
from dataclasses import dataclass

ALGORITHM = "pbkdf2_sha256"
PARAMS_VERSION = 2
LEGACY_VERSION = 1
ITERATIONS = 600_000
SALT_BYTES = 16
MAX_ITERATIONS = 5_000_000

DUMMY_SALT = "00" * SALT_BYTES
DUMMY_PASSWORD_HASH = (
    f"{ALGORITHM}${PARAMS_VERSION}${ITERATIONS}${DUMMY_SALT}$"
    "923ec8e5282aaca8b202a3b4d4d91c573fc0785cf8aed70b5c3ce9d4449d5d47"
)


@dataclass(frozen=True)
class PasswordHash:
    version: int
    iterations: int
    salt: bytes
    digest: str


def _derive(password: str, salt: bytes, iterations: int) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations).hex()


def hash_password(password: str) -> str:
    salt = os.urandom(SALT_BYTES)
    digest = _derive(password, salt, ITERATIONS)
    return f"{ALGORITHM}${PARAMS_VERSION}${ITERATIONS}${salt.hex()}${digest}"


def parse_password_hash(stored: str) -> PasswordHash | None:
    parts = stored.split("$")
    if not parts or parts[0] != ALGORITHM:
        return None
    if len(parts) == 4:
        version = LEGACY_VERSION
        raw_iterations, salt_hex, digest = parts[1:]
    elif len(parts) == 5:
        try:
            version = int(parts[1])
        except ValueError:
            return None
        if version != PARAMS_VERSION:
            return None
        raw_iterations, salt_hex, digest = parts[2:]
    else:
        return None
    try:
        iterations = int(raw_iterations)
        salt = bytes.fromhex(salt_hex)
        bytes.fromhex(digest)
    except ValueError:
        return None
    if iterations <= 0 or iterations > MAX_ITERATIONS or not salt or len(digest) != 64:
        return None
    return PasswordHash(version, iterations, salt, digest)


def verify_password(password: str, stored: str) -> bool:
    parsed = parse_password_hash(stored)
    if parsed is None:
        return False
    expected = _derive(password, parsed.salt, parsed.iterations)
    return hmac.compare_digest(expected, parsed.digest)


def needs_rehash(stored: str) -> bool:
    parsed = parse_password_hash(stored)
    return (
        parsed is None
        or parsed.version != PARAMS_VERSION
        or parsed.iterations != ITERATIONS
    )


def generate_session_token() -> str:
    return secrets.token_urlsafe(32)


def hash_session_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
