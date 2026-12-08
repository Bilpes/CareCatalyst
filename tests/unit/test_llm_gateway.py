"""Unit tests: LLM gateway policy (fail closed) and mock determinism."""

from __future__ import annotations

import pytest

from services.llm_gateway.base import (
    LLMError,
    PolicyViolation,
    ProviderNotConfigured,
    ProviderUnavailable,
)
from services.llm_gateway.gemini_provider import GeminiProvider
from services.llm_gateway.mock_provider import MockProvider
from services.llm_gateway.ollama_provider import OllamaProvider
from services.llm_gateway.router import LLMGateway

SCHEMA = {
    "type": "object",
    "required": ["title", "count"],
    "properties": {
        "title": {"type": "string"},
        "count": {"type": "integer"},
    },
}


def build_gateway(**overrides) -> LLMGateway:
    kwargs = dict(
        providers={"mock": MockProvider()},
        default_provider="mock",
        external_allowed_for={"public", "synthetic"},
        confidential_default="ollama",
        fallback="mock",
        embeddings_provider="mock",
    )
    kwargs.update(overrides)
    return LLMGateway(**kwargs)


class FailingOllama:
    """Ollama adapter pointed at a dead port: deterministic unavailability."""

    name = "ollama"
    is_external = False

    def __init__(self):
        self._inner = OllamaProvider(base_url="http://127.0.0.1:1",
                                     model="dead-model")

    def generate_text(self, *args, **kwargs):
        return self._inner.generate_text(*args, **kwargs)

    def generate_structured(self, *args, **kwargs):
        return self._inner.generate_structured(*args, **kwargs)

    def embed_texts(self, *args, **kwargs):
        return self._inner.embed_texts(*args, **kwargs)

    def health_check(self, timeout_s: float = 3.0):
        return self._inner.health_check(timeout_s)


def test_unknown_classification_fails_closed():
    gateway = build_gateway()
    with pytest.raises(PolicyViolation, match="Unknown data classification"):
        gateway.generate_text("prompt", classification="top-secret")


def test_confidential_never_routes_to_gemini():
    gateway = build_gateway(providers={
        "mock": MockProvider(),
        "gemini": GeminiProvider(model="gemini-test", api_key="k"),
    })
    with pytest.raises(PolicyViolation, match="Blocked before prompt"):
        gateway.generate_text("prompt", classification="confidential",
                              requested_provider="gemini")


def test_external_allowed_for_public():
    class FakeExternal(MockProvider):
        # Pretends to be a hosted provider WITHOUT real network calls:
        # routing behaviour is what is under test, not the provider itself.
        name = "gemini"
        is_external = True

    gateway = build_gateway(providers={
        "mock": MockProvider(),
        "gemini": FakeExternal(),
    })
    result = gateway.generate_text("prompt", classification="public",
                                   requested_provider="gemini")
    assert result.provider == "gemini"


def test_fallback_stays_policy_compliant_on_provider_error():
    gateway = build_gateway(
        providers={"mock": MockProvider(), "ollama": FailingOllama()},
        default_provider="ollama",
    )
    result = gateway.generate_text("prompt", classification="internal")
    assert result.provider == "mock"
    assert result.note and "fallback" in result.note


def test_gemini_without_key_fails_closed_with_clear_message():
    gateway = build_gateway(providers={
        "mock": MockProvider(),
        "gemini": GeminiProvider(model="", api_key=None),
    })
    with pytest.raises((ProviderNotConfigured, PolicyViolation, LLMError)):
        gateway.generate_text("prompt", classification="public",
                              requested_provider="gemini")


def test_mock_generate_text_is_deterministic_and_labelled():
    gateway = build_gateway()
    first = gateway.generate_text("hello", classification="internal")
    second = gateway.generate_text("hello", classification="internal")
    assert first.text == second.text
    assert "MOCK" in first.text


def test_mock_structured_output_schema_valid():
    gateway = build_gateway()
    result = gateway.generate_structured("make a title", SCHEMA,
                                         classification="synthetic")
    assert result.validation == "passed"
    assert isinstance(result.data["title"], str)
    assert isinstance(result.data["count"], int)


def test_mock_embeddings_deterministic_and_normalised():
    gateway = build_gateway()
    first = gateway.embed_texts(["alpha"], classification="internal")
    second = gateway.embed_texts(["alpha"], classification="internal")
    assert first.vectors[0] == second.vectors[0]
    norm = sum(v * v for v in first.vectors[0]) ** 0.5
    assert abs(norm - 1.0) < 1e-6
    assert first.dimensions == 384


def test_embed_never_routes_to_external():
    class FakeExternalEmbedder(MockProvider):
        name = "gemini"
        is_external = True

    gateway = build_gateway(
        providers={"mock": MockProvider(), "gemini": FakeExternalEmbedder()},
        embeddings_provider="gemini",
    )
    with pytest.raises(PolicyViolation, match="not allowed for classification"):
        gateway.embed_texts(["x"], classification="confidential")


def test_health_report_includes_all_providers():
    gateway = build_gateway(providers={
        "mock": MockProvider(),
        "ollama": FailingOllama(),
    })
    report = gateway.health_report()
    assert report["mock"].status == "ok"
    assert report["ollama"].status == "unavailable"


def test_provider_unavailable_is_retryable():
    assert ProviderUnavailable("x").retryable is True
    assert PolicyViolation("x").retryable is False
