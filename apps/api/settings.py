"""Application settings: environment variables + non-secret YAML config.

Secrets come ONLY from environment variables (.env locally, secret manager
in production). config/app.yaml and config/models.yaml carry non-secret
configuration and may reference environment variables with ${VAR:default}.
Startup validation fails CLOSED with actionable messages when a required
secret is missing (blueprint: "fail safely when provider credentials or
required configuration are missing").
"""

from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::([^}]*))?\}")


class ConfigurationError(Exception):
    """Startup validation failure with an actionable message."""


def _expand(value, env: dict[str, str]):
    if isinstance(value, str):
        def repl(match: re.Match) -> str:
            var, default = match.group(1), match.group(2)
            return env.get(var, default if default is not None else "")

        return _ENV_PATTERN.sub(repl, value)
    if isinstance(value, dict):
        return {k: _expand(v, env) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand(v, env) for v in value]
    return value


def load_yaml_config(path: Path, env: dict[str, str] | None = None) -> dict:
    if not path.is_file():
        raise ConfigurationError(
            f"Required configuration file not found: {path}. "
            "Run from the repository root or set CC_CONFIG_DIR."
        )
    with open(path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    return _expand(data, env if env is not None else dict(os.environ))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8",
                                      extra="ignore", case_sensitive=False)

    # --- application ---
    app_env: str = Field(default="local", alias="APP_ENV")
    session_secret: str = Field(default="", alias="APP_SESSION_SECRET")
    session_ttl_hours: int = Field(default=12, alias="APP_SESSION_TTL_HOURS")

    # --- SQL Server ---
    mssql_sa_password: str = Field(default="", alias="MSSQL_SA_PASSWORD")
    sqlserver_host: str = Field(default="sqlserver", alias="SQLSERVER_HOST")
    sqlserver_port: int = Field(default=1433, alias="SQLSERVER_PORT")
    sqlserver_database: str = Field(default="CareCatalyst", alias="SQLSERVER_DATABASE")
    sqlserver_user: str = Field(default="carecatalyst_app", alias="SQLSERVER_USER")
    sqlserver_password: str = Field(default="", alias="SQLSERVER_PASSWORD")
    sqlserver_migrate_user: str = Field(
        default="carecatalyst_migrate", alias="SQLSERVER_MIGRATE_USER"
    )
    sqlserver_migrate_password: str = Field(
        default="", alias="SQLSERVER_MIGRATE_PASSWORD"
    )

    # --- Qdrant ---
    qdrant_url: str = Field(default="http://qdrant:6333", alias="QDRANT_URL")
    qdrant_collection: str = Field(
        default="carecatalyst_chunks", alias="QDRANT_COLLECTION"
    )
    qdrant_vector_size: int = Field(default=384, alias="QDRANT_VECTOR_SIZE")

    # --- LLM providers ---
    llm_default_provider: str = Field(default="mock", alias="LLM_DEFAULT_PROVIDER")
    ollama_base_url: str = Field(
        default="http://ollama:11434", alias="OLLAMA_BASE_URL"
    )
    ollama_model: str = Field(default="", alias="OLLAMA_MODEL")
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="", alias="GEMINI_MODEL")

    # --- platform admin seed ---
    admin_email: str = Field(default="admin@example.local", alias="CC_ADMIN_EMAIL")
    admin_name: str = Field(default="Platform Administrator", alias="CC_ADMIN_NAME")
    admin_initial_password: str = Field(
        default="", alias="CC_ADMIN_INITIAL_PASSWORD"
    )

    # --- storage / logs ---
    storage_root: str = Field(default="/data/documents", alias="CC_STORAGE_ROOT")
    log_dir: str = Field(default="/data/logs", alias="CC_LOG_DIR")

    # --- web ---
    cors_origins: str = Field(
        default="http://localhost:3000,http://127.0.0.1:3000", alias="CORS_ORIGINS"
    )
    config_dir: str = Field(default="config", alias="CC_CONFIG_DIR")

    # ---------------------------------------------------------------- helpers
    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def _sqlserver_url(self, user: str, password: str) -> str:
        return (
            f"mssql+pymssql://{user}:{password}"
            f"@{self.sqlserver_host}:{self.sqlserver_port}/{self.sqlserver_database}"
        )

    @property
    def database_url(self) -> str:
        return self._sqlserver_url(self.sqlserver_user, self.sqlserver_password)

    @property
    def migrate_database_url(self) -> str:
        return self._sqlserver_url(
            self.sqlserver_migrate_user, self.sqlserver_migrate_password
        )

    @property
    def sa_database_url(self) -> str:
        return self._sqlserver_url("sa", self.mssql_sa_password)

    def load_app_config(self) -> dict:
        return load_yaml_config(Path(self.config_dir) / "app.yaml")

    def load_models_config(self) -> dict:
        return load_yaml_config(Path(self.config_dir) / "models.yaml")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def validate_startup(settings: Settings) -> None:
    """Fail closed with actionable messages BEFORE serving traffic."""
    problems: list[str] = []
    if len(settings.session_secret) < 32:
        problems.append(
            "APP_SESSION_SECRET is missing or shorter than 32 characters. "
            "Generate one with the first-run script (or: "
            "python -c \"import secrets;print(secrets.token_urlsafe(48))\")."
        )
    if not settings.sqlserver_password:
        problems.append(
            "SQLSERVER_PASSWORD is empty. Copy .env.example to .env and fill "
            "the placeholder values, or run scripts/first-run."
        )
    if not settings.sqlserver_migrate_password:
        problems.append("SQLSERVER_MIGRATE_PASSWORD is empty (migrations login).")
    if not settings.admin_email or "@" not in settings.admin_email:
        problems.append("CC_ADMIN_EMAIL must be a valid email address.")
    if problems:
        raise ConfigurationError(
            "Refusing to start — configuration failed validation:\n  - "
            + "\n  - ".join(problems)
        )


def integration_status(settings: Settings) -> list[dict]:
    """Human-readable list of which integrations are live, mocked or disabled
    (blueprint: startup validation must show which integrations are mocked)."""
    return [
        {"name": "database", "mode": "live", "detail": "SQL Server (system of record)"},
        {"name": "vector store", "mode": "live",
         "detail": f"Qdrant ({settings.qdrant_collection}); used functionally from Phase 2"},
        {"name": "file storage", "mode": "live",
         "detail": f"local volume at {settings.storage_root}"},
        {"name": "llm", "mode": "mocked" if settings.llm_default_provider == "mock" else "live",
         "detail": f"default provider '{settings.llm_default_provider}'; "
                   "switch to ollama after pulling a model"},
        {"name": "email", "mode": "mocked",
         "detail": "mock sink only; external sending gated on company OAuth approval (OPEN)"},
        {"name": "voice", "mode": "disabled", "detail": "optional in V1 (blueprint v1.1)"},
        {"name": "demo factory", "mode": "disabled",
         "detail": "sandbox threat model and resource controls must be implemented first"},
    ]
