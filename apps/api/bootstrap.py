"""Container entrypoint: bootstrap, migrate, seed, initialise Qdrant, serve.

Used by docker-compose:
  - `migrator` service (one-shot): python -m apps.api.bootstrap --wait-sql
    --bootstrap --migrate --seed --init-qdrant
  - `api` service: uvicorn (see container-entrypoint in compose) with
    `--factory` calling apps.api.main:create_app

The SA password is used ONLY for bootstrap (creating the database and the two
least-privilege logins). The application itself runs as `carecatalyst_app`
(data read/write, no DDL) and migrations run as `carecatalyst_migrate`
(db_owner), keeping migration and runtime credentials separate (blueprint v1.1
section 8).
"""

from __future__ import annotations

import argparse
import logging
import sys
import time

import httpx
import sqlalchemy
from alembic import command
from alembic.config import Config

from apps.api.main import create_app
from apps.api.seed import seed
from apps.api.settings import Settings, get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("carecatalyst.bootstrap")


def _sql_escape(value: str) -> str:
    """Escape a string literal for T-SQL (single quotes doubled)."""
    return value.replace("'", "''")


def wait_for_sql(settings: Settings, timeout_s: int = 180) -> None:
    deadline = time.time() + timeout_s
    url = settings.sa_database_url
    logger.info("waiting for SQL Server at %s:%s ...",
                settings.sqlserver_host, settings.sqlserver_port)
    while True:
        try:
            engine = sqlalchemy.create_engine(
                url, pool_pre_ping=True, connect_args={"timeout": 5}
            )
            with engine.connect() as conn:
                conn.execute(sqlalchemy.text("SELECT 1"))
            engine.dispose()
            logger.info("SQL Server is up")
            return
        except Exception as exc:  # noqa: BLE001
            if time.time() > deadline:
                logger.error("SQL Server did not become ready within %ss", timeout_s)
                raise SystemExit(1) from exc
            logger.info("... not ready yet (%s); retrying", exc.__class__.__name__)
            time.sleep(3)


def bootstrap_sa(settings: Settings) -> None:
    """Create the database (if missing) and the two least-privilege logins."""
    engine = sqlalchemy.create_engine(settings.sa_database_url,
                                      pool_pre_ping=True)
    database = settings.sqlserver_database
    app_user = settings.sqlserver_user
    migrate_user = settings.sqlserver_migrate_user

    with engine.begin() as conn:
        exists = conn.execute(
            sqlalchemy.text(
                "SELECT COUNT(1) FROM sys.databases WHERE name = :name"
            ),
            {"name": database},
        ).scalar()
        if not exists:
            logger.info("creating database %s", database)
            conn.execute(sqlalchemy.text(f"CREATE DATABASE [{database}]"))
        for login, password in ((app_user, settings.sqlserver_password),
                                (migrate_user, settings.sqlserver_migrate_password)):
            found = conn.execute(
                sqlalchemy.text(
                    "SELECT COUNT(1) FROM sys.sql_logins WHERE name = :login"
                ),
                {"login": login},
            ).scalar()
            if not found:
                logger.info("creating login %s", login)
                conn.execute(sqlalchemy.text(
                    f"CREATE LOGIN [{login}] WITH PASSWORD = "
                    f"'{_sql_escape(password)}', CHECK_POLICY = OFF"
                ))
    engine.dispose()

    # Create users inside the application database and grant least privilege.
    engine = sqlalchemy.create_engine(settings.sa_database_url, pool_pre_ping=True)
    with engine.begin() as conn:
        conn.execute(sqlalchemy.text(f"USE [{database}]"))
        for login in (app_user, migrate_user):
            found = conn.execute(
                sqlalchemy.text(
                    "SELECT COUNT(1) FROM sys.database_principals "
                    "WHERE name = :login"
                ),
                {"login": login},
            ).scalar()
            if not found:
                conn.execute(sqlalchemy.text(
                    f"CREATE USER [{login}] FOR LOGIN [{login}]"
                ))
        conn.execute(sqlalchemy.text(
            f"ALTER ROLE db_datareader ADD MEMBER [{app_user}]"
        ))
        conn.execute(sqlalchemy.text(
            f"ALTER ROLE db_datawriter ADD MEMBER [{app_user}]"
        ))
        conn.execute(sqlalchemy.text(
            f"ALTER ROLE db_owner ADD MEMBER [{migrate_user}]"
        ))
    engine.dispose()
    logger.info("bootstrap complete (database + least-privilege logins)")


def run_migrations(settings: Settings) -> None:
    logger.info("running alembic migrations (as %s)",
                settings.sqlserver_migrate_user)
    cfg = Config("alembic.ini")
    cfg.set_main_option("script_location", "infrastructure/sql/alembic")
    cfg.set_main_option("sqlalchemy.url", settings.migrate_database_url)
    command.upgrade(cfg, "head")
    logger.info("migrations complete")


def run_seed(settings: Settings) -> None:
    if not settings.admin_initial_password:
        raise SystemExit(
            "CC_ADMIN_INITIAL_PASSWORD is empty: the platform admin cannot be "
            "seeded. Set it in .env (first-run scripts generate one)."
        )
    app = create_app(settings=settings)
    with app.state.session_factory() as db:
        seed(
            db,
            admin_email=settings.admin_email,
            admin_name=settings.admin_name,
            admin_password=settings.admin_initial_password,
        )
    logger.info("seed complete (admin: %s)", settings.admin_email)


def init_qdrant(settings: Settings) -> None:
    url = settings.qdrant_url.rstrip("/")
    collection = settings.qdrant_collection
    payload = {"vectors": {"size": settings.qdrant_vector_size,
                           "distance": "Cosine"}}
    try:
        response = httpx.put(
            f"{url}/collections/{collection}", json=payload, timeout=10.0
        )
        if response.status_code in (200, 201):
            logger.info("qdrant collection '%s' created", collection)
        elif response.status_code == 409:
            logger.info("qdrant collection '%s' already exists", collection)
        else:
            raise SystemExit(
                f"qdrant init failed with {response.status_code}: "
                f"{response.text}"
            )
    except httpx.HTTPError as exc:
        raise SystemExit(
            f"could not reach Qdrant at {url} ({exc}). Is the stack running "
            "(docker compose ps)? See README troubleshooting."
        ) from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CareCatalyst container entrypoint")
    parser.add_argument("--wait-sql", action="store_true")
    parser.add_argument("--bootstrap", action="store_true")
    parser.add_argument("--migrate", action="store_true")
    parser.add_argument("--seed", action="store_true")
    parser.add_argument("--init-qdrant", action="store_true")
    args = parser.parse_args(argv)

    settings = get_settings()
    if args.wait_sql:
        wait_for_sql(settings)
    if args.bootstrap:
        bootstrap_sa(settings)
    if args.migrate:
        run_migrations(settings)
    if args.seed:
        run_seed(settings)
    if args.init_qdrant:
        init_qdrant(settings)
    return 0


if __name__ == "__main__":
    sys.exit(main())
