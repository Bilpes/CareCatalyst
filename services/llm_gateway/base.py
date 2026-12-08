"""Provider-neutral LLM gateway contract (blueprint v1.1 section 4).

Every provider implements the same typed operations; agents and services never
see provider-specific SDK calls. The gateway enforces the confidentiality
routing policy BEFORE prompt construction or any network transmission.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable


class LLMError(Exception):
    """Base error for LLM gateway failures."""

    retryable = False


class ProviderUnavailable(LLMError):
    """Provider could not be reached or is not configured."""

    retryable = True


class ProviderNotConfigured(LLMError):
    """Provider credentials/configuration missing (fail closed, clear message)."""

    retryable = False


class PolicyViolation(LLMError):
    """Request refused by the data-classification routing policy.

    Deliberately NOT retried against another provider: routing confidential
    content to an unapproved external provider must fail, not silently drift.
    """

    retryable = False


class StructuredValidationError(LLMError):
    """Provider output failed JSON-schema validation."""

    retryable = False


@dataclass(frozen=True)
class TextResult:
    provider: str
    model: str
    text: str
    latency_ms: int
    usage: dict | None = None
    note: str | None = None


@dataclass(frozen=True)
class StructuredResult:
    provider: str
    model: str
    data: dict
    validation: str  # "passed" | "failed"
    latency_ms: int
    usage: dict | None = None
    note: str | None = None


@dataclass(frozen=True)
class EmbeddingResult:
    provider: str
    model: str
    vectors: list[list[float]] = field(default_factory=list)
    dimensions: int = 0


@dataclass(frozen=True)
class ProviderHealth:
    provider: str
    status: str  # "ok" | "unavailable" | "disabled"
    detail: str
    is_external: bool = False


@runtime_checkable
class LLMProvider(Protocol):
    """Typed operations required from every provider adapter."""

    name: str
    is_external: bool

    def generate_text(self, prompt: str, *, model: str | None = None,
                      timeout_s: float | None = None,
                      correlation_id: str | None = None) -> TextResult: ...

    def generate_structured(self, prompt: str, schema: dict, *,
                            model: str | None = None,
                            timeout_s: float | None = None,
                            correlation_id: str | None = None) -> StructuredResult: ...

    def embed_texts(self, texts: list[str], *, model: str | None = None,
                    timeout_s: float | None = None,
                    correlation_id: str | None = None) -> EmbeddingResult: ...

    def health_check(self, timeout_s: float = 3.0) -> ProviderHealth: ...
