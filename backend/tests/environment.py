"""在任何 app 导入前选择隔离测试库，避免测试发现顺序影响引擎配置。"""
import os
import secrets
from sqlalchemy.engine import make_url

_TEST_SIGNING_KEY = secrets.token_hex(32)


def configure_test_environment():
    database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url:
        url = make_url(database_url)
        if url.drivername != "postgresql+asyncpg" or not url.database or not url.database.endswith("_test"):
            raise RuntimeError("TEST_DATABASE_URL must point to an isolated *_test PostgreSQL database")
        os.environ["DATABASE_URL"] = database_url
    os.environ["AI_MOCK_MODE"] = "true"
    os.environ["SECRET_KEY"] = _TEST_SIGNING_KEY
