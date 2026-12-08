"""Health endpoints: full component status and a simple readiness probe."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path

import httpx
from fastapi import APIRouter, Request, Response
from sqlalchemy import text

from apps.api.settings import integration_status

router = APIRouter(tags=["health"])
logger = logging.getLogger("carecatalyst.health")


def _check_database(request: Request) -> dict:
    try:
        with request.app.state.session_factory() as db:
            db.execute(text("SELECT 1"))
        return {"status": "ok", "required": True, "detail": "SQL Server reachable"}
    except Exception as exc:  # noqa: BLE001
        return {"status": "unavailable", "required": True,
                "detail": f"database error: {exc}"}


def _check_storage(request: Request) -> dict:
    try:
        root = Path(request.app.state.storage_root)
        root.mkdir(parents=True, exist_ok=True)
        probe = root / ".health-probe"
        probe.write_bytes(b"ok")
        if probe.read_bytes() != b"ok":
            raise OSError("probe mismatch")
        return {"status": "ok", "required": True,
                "detail": f"storage writable at {root}"}
    except Exception as exc:  # noqa: BLE001
        return {"status": "unavailable", "required": True,
                "detail": f"storage error: {exc}"}


def _check_qdrant(request: Request) -> dict:
    url = request.app.state.settings.qdrant_url
    try:
        response = httpx.get(f"{url}/readyz", timeout=2.0)
        if response.status_code == 200:
            return {"status": "ok", "required": False, "informational": True,
                    "detail": "Qdrant ready (functionally used from Phase 2)"}
        return {"status": "unavailable", "required": False, "informational": True,
                "detail": f"Qdrant readyz returned {response.status_code}"}
    except httpx.HTTPError as exc:
        return {"status": "unavailable", "required": False, "informational": True,
                "detail": f"Qdrant not reachable: {exc}"}


def _check_llm(request: Request) -> dict:
    settings = request.app.state.settings
    default_provider = settings.llm_default_provider
    components = {}
    for name, health in request.app.state.llm_gateway.health_report().items():
        enabled = name == "mock" or name == default_provider
        if health.status == "unavailable" and not enabled:
            # Optional, not-enabled providers (e.g. Ollama without the llm
            # profile) are reported as disabled, not degraded.
            components[name] = {
                "status": "disabled",
                "required": False,
                "detail": "not enabled (see README 'Enable Ollama')",
                "external": health.is_external,
            }
            continue
        components[name] = {
            "status": health.status,
            "required": name == "mock",  # the deterministic mock must always work
            "detail": health.detail,
            "external": health.is_external,
        }
    return components


def _all_checks(request: Request) -> list[dict]:
    llm = _check_llm(request)
    flat = [
        _check_database(request),
        _check_storage(request),
        _check_qdrant(request),
        *llm.values(),
    ]
    return flat


@router.get("/health")
def health(request: Request) -> dict:
    checks = _all_checks(request)
    if any(c["status"] != "ok" for c in checks if c.get("required")):
        status = "unavailable"
    elif any(
        c["status"] == "unavailable"
        for c in checks
        if not c.get("informational")  # Qdrant becomes required in Phase 2
    ):
        status = "degraded"
    else:
        status = "ok"
    return {
        "status": status,
        "app": "CareCatalyst",
        "phase": "1",
        "version": "0.1.0",
        "time_utc": datetime.now(UTC).isoformat(),
        "components": {
            "database": checks[0],
            "storage": checks[1],
            "qdrant": checks[2],
            "llm": {name: c for name, c in
                    [("mock", checks[3]),
                     ("ollama", checks[4] if len(checks) > 4 else {}),
                     ("gemini", checks[5] if len(checks) > 5 else {})]},
        },
        "integrations": integration_status(request.app.state.settings),
    }


@router.get("/health/ready")
def ready(request: Request, response: Response) -> dict:
    checks = _all_checks(request)
    failed = [c for c in checks if c.get("required") and c["status"] != "ok"]
    if failed:
        response.status_code = 503
        return {"status": "unavailable", "failed": failed}
    return {"status": "ok"}
