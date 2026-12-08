"""Test configuration.

Two execution modes, same tests:
- Local/quick (default): SQLite with schemas flattened (CC_FLAT_SCHEMAS=1).
- CI SQL Server path: set CC_TEST_DATABASE_URL to an existing SQL Server
  database whose schema was created by `alembic upgrade head`
  (CC_TEST_USE_ALEMBIC=1), proving migration/model parity on the real dialect.
  That database is shared across tests, so every test uses unique data
  (unique emails / fresh opportunities) instead of count-based assertions.
"""

from __future__ import annotations

import os
import sys
import tempfile
import uuid
from pathlib import Path

# Env must be set BEFORE importing anything from apps/ or domain/.
if not os.environ.get("CC_TEST_DATABASE_URL"):
    os.environ["CC_FLAT_SCHEMAS"] = "1"  # SQLite: no schema qualifiers
os.environ.setdefault("CC_DISABLE_WORKER", "1")
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault(
    "APP_SESSION_SECRET", "test-session-secret-0123456789abcdef0123456789abcdef"
)
os.environ.setdefault("SQLSERVER_PASSWORD", "test-app-password")
os.environ.setdefault("SQLSERVER_MIGRATE_PASSWORD", "test-migrate-password")
os.environ.setdefault("CC_ADMIN_EMAIL", "admin@example.com")
os.environ.setdefault("CC_ADMIN_NAME", "Test Admin")
os.environ.setdefault("CC_ADMIN_INITIAL_PASSWORD", "Test-Admin-Passw0rd!")
os.environ.setdefault("CC_STORAGE_ROOT", tempfile.mkdtemp(prefix="cc-storage-"))
os.environ.setdefault("CC_LOG_DIR", tempfile.mkdtemp(prefix="cc-logs-"))

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
os.chdir(REPO_ROOT)  # config/ resolves relative to the repo root

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from apps.api.main import create_app  # noqa: E402
from apps.api.seed import seed  # noqa: E402
from apps.api.settings import Settings  # noqa: E402

TEST_PASSWORD = "Test-Passw0rd!"


@pytest.fixture
def app(tmp_path):
    settings = Settings()
    url = os.environ.get("CC_TEST_DATABASE_URL") or f"sqlite:///{tmp_path}/cc.db"
    application = create_app(
        settings=settings,
        database_url=url,
        storage_root=str(tmp_path / "storage"),
    )
    if not os.environ.get("CC_TEST_USE_ALEMBIC"):
        # Production schema is owned by alembic; in tests (SQLite path) create
        # it directly. The SQL Server CI path uses the alembic-created schema.
        from domain.db import Base

        Base.metadata.create_all(application.state.engine)
    with application.state.session_factory() as db:
        seed(
            db,
            admin_email=settings.admin_email,
            admin_name=settings.admin_name,
            admin_password=settings.admin_initial_password,
        )
    return application


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app)


def make_user(app, client: TestClient, *, email: str, roles: list[str],
              password: str = TEST_PASSWORD) -> TestClient:
    """Create a user via the admin API and return an authenticated client.

    Emails are uniquified (subaddress-style) so the shared SQL Server test
    database never collides between tests.
    """
    local, _, domain = email.partition("@")
    unique_email = f"{local}.{uuid.uuid4().hex[:8]}@{domain}"
    response = client.post(
        "/api/admin/users",
        json={"email": unique_email, "password": password,
              "full_name": local.replace("_", " ").title(), "roles": roles},
    )
    assert response.status_code == 201, response.text
    user_client = TestClient(app)
    login = user_client.post(
        "/api/auth/login", json={"email": unique_email, "password": password}
    )
    assert login.status_code == 200, login.text
    return user_client


@pytest.fixture
def admin_client(app) -> TestClient:
    settings = app.state.settings
    admin_client = TestClient(app)
    login = admin_client.post(
        "/api/auth/login",
        json={"email": settings.admin_email,
              "password": settings.admin_initial_password},
    )
    assert login.status_code == 200, login.text
    return admin_client


@pytest.fixture
def sales_client(app, admin_client) -> TestClient:
    return make_user(app, admin_client, email="sales@example.com", roles=["sales"])


@pytest.fixture
def ceo_client(app, admin_client) -> TestClient:
    return make_user(app, admin_client, email="ceo@example.com", roles=["ceo"])


@pytest.fixture
def engineer_client(app, admin_client) -> TestClient:
    return make_user(app, admin_client, email="eng@example.com", roles=["engineer"])


@pytest.fixture
def db_session(app):
    """Direct DB session for asserting on persistence (audit, jobs, ...)."""
    session = app.state.session_factory()
    try:
        yield session
        session.rollback()
    finally:
        session.close()


def run_jobs_once(app) -> None:
    from services.jobs.runner import JobRunner

    runner = JobRunner(app.state.session_factory,
                       storage_root=app.state.storage_root)
    runner.run_once()
