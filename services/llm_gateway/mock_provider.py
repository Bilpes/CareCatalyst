"""Deterministic mock provider (REQUIRED for CI and safe local development).

Every output is clearly labelled as mock and is a pure function of the input,
so workflow tests are reproducible and never depend on a live model.
"""

from __future__ import annotations

import hashlib
import json
import time

from jsonschema import Draft202012Validator

from services.llm_gateway.base import (
    EmbeddingResult,
    ProviderHealth,
    StructuredResult,
    TextResult,
)

MOCK_LABEL = "MOCK/DETERMINISTIC"


def _digest(*parts: str) -> str:
    return hashlib.sha256("\u241f".join(parts).encode("utf-8")).hexdigest()


def _schema_stub(schema: dict, salt: str) -> object:
    """Deterministic, schema-conforming value generator (shallow walk)."""
    if not isinstance(schema, dict):
        return None
    if "const" in schema:
        return schema["const"]
    if "enum" in schema and schema["enum"]:
        return schema["enum"][0]
    if "default" in schema:
        return schema["default"]
    stype = schema.get("type")
    if stype == "object":
        props = schema.get("properties", {})
        required = schema.get("required", list(props.keys()))
        return {k: _schema_stub(props[k], f"{salt}:{k}") for k in required if k in props}
    if stype == "array":
        item = _schema_stub(schema.get("items", {}), f"{salt}:0")
        return [item] if item is not None else []
    if stype == "integer":
        return int(_digest(salt)[:8], 16)
    if stype == "number":
        return int(_digest(salt)[:8], 16) / 1000.0
    if stype == "boolean":
        return _digest(salt)[0] in "01234567"
    return f"mock_{_digest(salt)[:10]}"


class MockProvider:
    name = "mock"
    is_external = False

    def __init__(self, *, embedding_dimensions: int = 384) -> None:
        self._dims = embedding_dimensions
        self._model = "mock-deterministic-v1"

    def generate_text(self, prompt: str, *, model: str | None = None,
                      timeout_s: float | None = None,
                      correlation_id: str | None = None) -> TextResult:
        started = time.perf_counter()
        text = f"[{MOCK_LABEL}] deterministic response for input {_digest(prompt)[:12]}."
        return TextResult(
            provider=self.name,
            model=model or self._model,
            text=text,
            latency_ms=int((time.perf_counter() - started) * 1000),
            usage={"prompt_tokens": None, "completion_tokens": None, "mock": True},
            note="deterministic mock output; no live model was called",
        )

    def generate_structured(self, prompt: str, schema: dict, *,
                            model: str | None = None,
                            timeout_s: float | None = None,
                            correlation_id: str | None = None) -> StructuredResult:
        started = time.perf_counter()
        data = _schema_stub(schema, prompt)
        try:
            Draft202012Validator(schema).validate(data)
            validation = "passed"
        except Exception:
            validation = "failed"
        return StructuredResult(
            provider=self.name,
            model=model or self._model,
            data=data,
            validation=validation,
            latency_ms=int((time.perf_counter() - started) * 1000),
            usage={"mock": True},
            note="deterministic mock output; no live model was called",
        )

    def _vector(self, text: str) -> list[float]:
        values: list[float] = []
        seed = _digest(text)
        while len(values) < self._dims:
            seed = _digest(seed)
            values.extend((b - 128) / 128.0 for b in bytes.fromhex(seed[:64]))
        vector = values[: self._dims]
        norm = sum(v * v for v in vector) ** 0.5 or 1.0
        return [v / norm for v in vector]

    def embed_texts(self, texts: list[str], *, model: str | None = None,
                    timeout_s: float | None = None,
                    correlation_id: str | None = None) -> EmbeddingResult:
        return EmbeddingResult(
            provider=self.name,
            model=model or f"{self._model}-embeddings",
            vectors=[self._vector(t) for t in texts],
            dimensions=self._dims,
        )

    def health_check(self, timeout_s: float = 3.0) -> ProviderHealth:
        return ProviderHealth(
            provider=self.name,
            status="ok",
            detail="deterministic mock provider (outputs labelled, no live model)",
            is_external=False,
        )

    def as_dict(self) -> str:  # pragma: no cover - trivial helper
        return json.dumps({"provider": self.name, "model": self._model})
