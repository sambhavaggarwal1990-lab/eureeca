"""Test harness: a REAL PostgreSQL test database (never the dev DB), schema built by Alembic."""
import os
import tempfile

os.environ.update({
    "ENVIRONMENT": "test",
    "DATABASE_URL": os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://eurecaa:eurecaa@localhost:5432/eurecaa_test"),
    "SECRET_KEY": "test-secret-key-test-secret-key-test-secret-key",
    "RATE_LIMIT_ENABLED": "false",
    "SCHEDULER_ENABLED": "false",
    "DEV_EXPOSE_OTP": "true",
    "EMAIL_PROVIDER": "console",
    "PAYMENT_PROVIDER": "mock",
    "STORAGE_BACKEND": "local",
    "VIDEO_PROVIDER": "mock",  # most tests don't care about meeting links; test_limits_media_meet.py covers "manual"
    "UPLOAD_DIR": tempfile.mkdtemp(prefix="eurecaa-test-uploads-"),
    "ADMIN_EMAIL": "",
    "ADMIN_PASSWORD": "",
})
assert "_test" in os.environ["DATABASE_URL"], "refusing to run tests against a non-test database"

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.database import Base, SessionLocal, engine  # noqa: E402
from app.core.ratelimit import reset_rate_limits  # noqa: E402
from app.integrations import email as email_mod  # noqa: E402
from app.main import app  # noqa: E402
from app.services.reference import ensure_admin, seed_reference_data  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _schema():
    with engine.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    command.upgrade(Config("alembic.ini"), "head")  # also proves the migration works
    yield


@pytest.fixture(autouse=True)
def _clean():
    reset_rate_limits()
    email_mod.OUTBOX.clear()
    yield
    tables = [t.name for t in reversed(Base.metadata.sorted_tables)]
    with engine.begin() as c:
        c.execute(text("TRUNCATE " + ", ".join(f'"{t}"' for t in tables) + " RESTART IDENTITY CASCADE"))


@pytest.fixture
def db():
    with SessionLocal() as s:
        seed_reference_data(s)
        yield s


@pytest.fixture
def client(db):
    return TestClient(app)


@pytest.fixture
def admin_token(client, db):
    ensure_admin(db, "admin@eurecaa.test.in", "AdminPass123")
    r = client.post("/api/v1/auth/login", json={"email": "admin@eurecaa.test.in", "password": "AdminPass123"})
    assert r.status_code == 200, r.text
    return r.json()["token"]
