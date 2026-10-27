import os

# Point the app at a throwaway database *before* anything imports app.config.
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://locasync:locasync@localhost:5432/locasync_test"
)
os.environ["REDIS_URL"] = os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/15")
os.environ["API_KEY"] = "test-key"

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.db import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _migrate():
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    command.upgrade(Config("alembic.ini"), "head")


@pytest.fixture
def db():
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE projects, keys, translations, jobs RESTART IDENTITY CASCADE"))
    with SessionLocal() as session:
        yield session


@pytest.fixture
def client(db):
    return TestClient(app, headers={"X-API-Key": "test-key"})


@pytest.fixture
def project(client):
    r = client.post("/projects", json={"slug": "demo", "target_locales": ["fr", "de"]})
    assert r.status_code == 201, r.text
    return r.json()
