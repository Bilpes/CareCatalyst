"""Consistent error envelope: {"error": {"code", "message", "details"}}."""

from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.status import (
    HTTP_400_BAD_REQUEST,
    HTTP_401_UNAUTHORIZED,
    HTTP_403_FORBIDDEN,
    HTTP_404_NOT_FOUND,
    HTTP_409_CONFLICT,
    HTTP_422_UNPROCESSABLE_ENTITY,
    HTTP_500_INTERNAL_SERVER_ERROR,
)


class AppError(Exception):
    status_code = HTTP_400_BAD_REQUEST
    code = "bad_request"

    def __init__(self, message: str, *, details: Any = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class AuthRequired(AppError):
    status_code = HTTP_401_UNAUTHORIZED
    code = "authentication_required"


class PermissionDenied(AppError):
    status_code = HTTP_403_FORBIDDEN
    code = "permission_denied"


class NotFound(AppError):
    status_code = HTTP_404_NOT_FOUND
    code = "not_found"


class Conflict(AppError):
    status_code = HTTP_409_CONFLICT
    code = "conflict"


class ValidationAppError(AppError):
    status_code = HTTP_422_UNPROCESSABLE_ENTITY
    code = "validation_failed"


class PolicyAppError(AppError):
    status_code = HTTP_422_UNPROCESSABLE_ENTITY
    code = "policy_violation"


def error_response(status_code: int, code: str, message: str,
                   details: Any = None) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message,
                           "details": details if details is not None else None}},
    )


def register_exception_handlers(app) -> None:
    import logging

    from apps.api.correlation import get_correlation_id

    logger = logging.getLogger("carecatalyst.errors")

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError):
        return error_response(exc.status_code, exc.code, exc.message, exc.details)

    @app.exception_handler(RequestValidationError)
    async def handle_validation(request: Request, exc: RequestValidationError):
        return error_response(
            HTTP_422_UNPROCESSABLE_ENTITY,
            "validation_failed",
            "Request payload failed schema validation.",
            details=exc.errors(),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception):
        logger.exception(
            "unhandled exception correlation_id=%s path=%s",
            get_correlation_id(), request.url.path,
        )
        return error_response(
            HTTP_500_INTERNAL_SERVER_ERROR,
            "internal_error",
            "An unexpected error occurred. The correlation ID is in the "
            "response headers; check app logs for details.",
        )
