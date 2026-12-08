"""Correlation-ID propagation: one ID per request, in logs, audit events and
response headers, so one opportunity/workflow can be traced across API,
workflow and job calls (blueprint section 5, observability)."""

from __future__ import annotations

import contextvars
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

_correlation_id = contextvars.ContextVar("correlation_id", default=None)


def get_correlation_id() -> str | None:
    return _correlation_id.get()


def new_correlation_id() -> str:
    return str(uuid.uuid4())


class CorrelationMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        correlation_id = request.headers.get("X-Correlation-ID") or new_correlation_id()
        token = _correlation_id.set(correlation_id)
        started = time.perf_counter()
        try:
            response: Response = await call_next(request)
        finally:
            _correlation_id.reset(token)
        response.headers["X-Correlation-ID"] = correlation_id
        response.headers["X-Response-Time-Ms"] = str(
            int((time.perf_counter() - started) * 1000)
        )
        return response
