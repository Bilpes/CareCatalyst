"""FastAPI application factory and runtime wiring."""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from apps.api.correlation import CorrelationMiddleware
from apps.api.errors import register_exception_handlers
from apps.api.logging_setup import setup_logging
from apps.api.routers import (
    admin,
    approvals,
    auth,
    documents,
    health,
    opportunities,
)
from apps.api.settings import (
    ConfigurationError,
    Settings,
    get_settings,
    integration_status,
    validate_startup,
)
from services.auth import sessions as auth_sessions
from services.jobs.runner import JobRunner
from services.llm_gateway.gemini_provider import GeminiProvider
from services.llm_gateway.mock_provider import MockProvider
from services.llm_gateway.ollama_provider import OllamaProvider
from services.llm_gateway.router import LLMGateway

logger = logging.getLogger("carecatalyst.main")


def _build_engine(database_url: str):
    connect_args = {}
    if database_url.startswith("sqlite"):
        connect_args = {"check_same_thread": False}
    return create_engine(
        database_url,
        pool_pre_ping=True,
        connect_args=connect_args,
        future=True,
    )


def _build_llm_gateway(settings: Settings, models_config: dict) -> LLMGateway:
    llm_cfg = models_config.get("llm", {})
    policy = llm_cfg.get("policy", {})
    embeddings = llm_cfg.get("embeddings", {})
    mock_dims = int(embeddings.get("mock_dimensions", 384))
    providers_cfg = llm_cfg.get("providers", {})

    ollama_cfg = providers_cfg.get("ollama", {})
    gemini_cfg = providers_cfg.get("gemini", {})
    providers = {
        "mock": MockProvider(embedding_dimensions=mock_dims),
        "ollama": OllamaProvider(
            base_url=ollama_cfg.get("base_url", settings.ollama_base_url),
            model=ollama_cfg.get("model", settings.ollama_model) or "",
        ),
        "gemini": GeminiProvider(
            model=gemini_cfg.get("model", settings.gemini_model),
            api_key=settings.gemini_api_key or None,
        ),
    }
    if not gemini_cfg.get("model") and not settings.gemini_api_key:
        # Gemini stays disabled (fail closed) without credentials.
        del providers["gemini"]

    default_provider = llm_cfg.get("default_provider", "mock") or "mock"
    if default_provider not in providers:
        default_provider = "mock"

    return LLMGateway(
        providers=providers,
        default_provider=default_provider,
        external_allowed_for=set(policy.get("external_allowed_for",
                                            ["public", "synthetic"])),
        confidential_default=policy.get("confidential_default", "ollama"),
        fallback=policy.get("fallback_on_provider_error", "mock"),
        embeddings_provider=embeddings.get("default_provider", "mock"),
    )


def create_app(
    *,
    settings: Settings | None = None,
    database_url: str | None = None,
    storage_root: str | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    validate_startup(settings)
    app_config = settings.load_app_config()
    models_config = settings.load_models_config()

    setup_logging(settings.log_dir)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        for row in integration_status(settings):
            logger.info(
                "integration status name=%s mode=%s detail=%s",
                row["name"], row["mode"], row["detail"],
            )
        job_runner: JobRunner | None = None
        if os.getenv("CC_DISABLE_WORKER") != "1":
            job_config = app_config.get("jobs", {})
            job_runner = JobRunner(
                app.state.session_factory,
                storage_root=app.state.storage_root,
                backoff_seconds=int(job_config.get("backoff_seconds", 5)),
            )
            job_runner.start_background(
                poll_interval_seconds=int(job_config.get("poll_interval_seconds", 2))
            )
        else:
            logger.info("background job worker disabled (CC_DISABLE_WORKER=1)")
        yield
        if job_runner is not None:
            job_runner.stop_background()

    app = FastAPI(
        title="CareCatalyst API",
        version="0.1.0",
        description="AI-powered IT Business Operating System — Phase 0+1 "
                    "(local foundation + core platform)",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Correlation-ID"],
    )
    app.add_middleware(CorrelationMiddleware)
    register_exception_handlers(app)

    engine = _build_engine(database_url or settings.database_url)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False,
                                   future=True)

    app.state.settings = settings
    app.state.app_config = app_config
    app.state.session_factory = session_factory
    app.state.engine = engine
    app.state.storage_root = storage_root or settings.storage_root
    app.state.session_cookie_name = app_config["session"]["cookie_name"]
    app.state.llm_gateway = _build_llm_gateway(settings, models_config)

    uploads_cfg = app_config.get("uploads", {})
    app.state.upload_config = lambda: {
        "allowed_extensions": uploads_cfg.get(
            "allowed_extensions",
            ["pdf", "docx", "xlsx", "pptx", "txt", "md", "csv"],
        ),
        "max_size_mb": int(uploads_cfg.get("max_size_mb", 50)),
    }
    app.state.user_permissions = auth_sessions.user_permissions

    Path(app.state.storage_root).mkdir(parents=True, exist_ok=True)

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(opportunities.router)
    app.include_router(documents.router)
    app.include_router(approvals.router)
    app.include_router(admin.router)
    return app


def get_app() -> FastAPI:
    """Uvicorn entrypoint with a readable fail-closed message."""
    try:
        return create_app()
    except ConfigurationError as exc:
        import sys

        print(
            f"\nCareCatalyst API refuses to start.\n{exc}\n\n"
            "Copy .env.example to .env and fill in the values (or run "
            "scripts/first-run), then try again.",
            file=sys.stderr,
        )
        raise
