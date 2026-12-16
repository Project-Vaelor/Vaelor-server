import os
import tempfile

_TEST_DIR = tempfile.mkdtemp(prefix="vaelor-server-tests-")
os.environ["VAELOR_DATABASE_URL"] = f"sqlite+aiosqlite:///{_TEST_DIR}/test.db"
os.environ.pop("VAELOR_DEV_SEED", None)
os.environ.pop("VAELOR_DEV_USERNAME", None)
os.environ.pop("VAELOR_DEV_PASSWORD", None)
os.environ.pop("VAELOR_DEV_ACCESS_LEVEL", None)

import pytest  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from vaelor_server.__main__ import create_app  # noqa: E402
from vaelor_server.database.engine import engine  # noqa: E402
from vaelor_server.database.models import BaseModel  # noqa: E402


@pytest.fixture(autouse=True)
async def _clean_database():
    async with engine.begin() as conn:
        await conn.run_sync(BaseModel.metadata.drop_all)
        await conn.run_sync(BaseModel.metadata.create_all)
    yield


@pytest.fixture
async def client():
    server = TestServer(create_app())
    test_client = TestClient(server)
    await test_client.start_server()
    try:
        yield test_client
    finally:
        await test_client.close()
