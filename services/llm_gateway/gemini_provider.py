"""Gemini adapter (OPTIONAL external provider).

Disabled unless GEMINI_API_KEY is set, and even then the routing policy only
allows "public" and "synthetic" classified data to reach it. Confidential or
client content never leaves local providers (blueprint v1.1 section 4).
"""

from __future__ import annotations

import json
import time

import httpx

from services.llm_gateway.base import (
    LLMError,
    ProviderHealth,
    ProviderNotConfigured,
    ProviderUnavailable,
    StructuredResult,
    TextResult,
)

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"

# JSON Schema type -> Gemini OpenAPI-subset type
_TYPE_MAP = {
    "object": "OBJECT",
    "string": "STRING",
    "integer": "INTEGER",
    "number": "NUMBER",
    "boolean": "BOOLEAN",
    "array": "ARRAY",
}


def to_gemini_schema(schema: dict) -> dict:
    """Convert a (subset of) JSON Schema to Gemini's responseSchema format."""
    out: dict = {}
    stype = schema.get("type")
    if stype in _TYPE_MAP:
        out["type"] = _TYPE_MAP[stype]
    if "enum" in schema:
        out["enum"] = schema["enum"]
    if "description" in schema:
        out["description"] = schema["description"]
    if stype == "object":
        props = schema.get("properties", {})
        out["properties"] = {
            k: to_gemini_schema(v) if isinstance(v, dict) else {"type": "STRING"}
            for k, v in props.items()
        }
        if schema.get("required"):
            out["required"] = list(schema["required"])
    if stype == "array" and isinstance(schema.get("items"), dict):
        out["items"] = to_gemini_schema(schema["items"])
    return out


class GeminiProvider:
    name = "gemini"
    is_external = True

    def __init__(self, *, model: str, api_key: str | None):
        self._model = model
        self._api_key = api_key

    @property
    def configured(self) -> bool:
        return bool(self._api_key and self._model)

    def _client(self) -> httpx.Client:
        if not self.configured:
            raise ProviderNotConfigured(
                "Gemini is not configured: GEMINI_API_KEY / GEMINI_MODEL are absent. "
                "External provider stays disabled by default (fail closed)."
            )
        return httpx.Client(
            base_url=GEMINI_BASE,
            headers={"x-goog-api-key": self._api_key or ""},
            timeout=60.0,
        )

    def generate_text(self, prompt: str, *, model: str | None = None,
                      timeout_s: float | None = None,
                      correlation_id: str | None = None) -> TextResult:
        started = time.perf_counter()
        used_model = model or self._model
        try:
            with self._client() as client:
                response = client.post(
                    f"models/{used_model}:generateContent",
                    json={"contents": [{"parts": [{"text": prompt}]}]},
                )
                response.raise_for_status()
                candidates = response.json().get("candidates", [])
                text = ""
                if candidates:
                    text = "".join(
                        p.get("text", "")
                        for p in candidates[0].get("content", {}).get("parts", [])
                    )
        except ProviderNotConfigured:
            raise
        except httpx.HTTPError as exc:
            raise ProviderUnavailable(f"Gemini HTTP error: {exc}") from exc
        return TextResult(
            provider=self.name,
            model=used_model,
            text=text,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )

    def generate_structured(self, prompt: str, schema: dict, *,
                            model: str | None = None,
                            timeout_s: float | None = None,
                            correlation_id: str | None = None) -> StructuredResult:
        started = time.perf_counter()
        used_model = model or self._model
        try:
            with self._client() as client:
                response = client.post(
                    f"models/{used_model}:generateContent",
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {
                            "responseMimeType": "application/json",
                            "responseSchema": to_gemini_schema(schema),
                        },
                    },
                )
                response.raise_for_status()
                candidates = response.json().get("candidates", [])
                raw = ""
                if candidates:
                    raw = "".join(
                        p.get("text", "")
                        for p in candidates[0].get("content", {}).get("parts", [])
                    )
                data = json.loads(raw) if raw else {}
        except ProviderNotConfigured:
            raise
        except json.JSONDecodeError as exc:
            raise LLMError(f"Gemini returned invalid JSON: {exc}") from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailable(f"Gemini HTTP error: {exc}") from exc
        return StructuredResult(
            provider=self.name,
            model=used_model,
            data=data,
            validation="unvalidated",  # schema validation happens at the gateway
            latency_ms=int((time.perf_counter() - started) * 1000),
        )

    def embed_texts(self, texts: list[str], *, model: str | None = None,
                    timeout_s: float | None = None,
                    correlation_id: str | None = None):
        raise LLMError(
            "Gemini embeddings are not enabled in V1; embeddings route to the "
            "mock or Ollama provider (see config/models.yaml)."
        )

    def health_check(self, timeout_s: float = 3.0) -> ProviderHealth:
        if not self.configured:
            return ProviderHealth(
                provider=self.name,
                status="disabled",
                detail="no API key configured; external provider disabled by default",
                is_external=True,
            )
        try:
            with self._client() as client:
                response = client.get("models")
                response.raise_for_status()
            return ProviderHealth(
                provider=self.name,
                status="ok",
                detail="external provider reachable (public/synthetic data only)",
                is_external=True,
            )
        except httpx.HTTPError as exc:
            return ProviderHealth(
                provider=self.name,
                status="unavailable",
                detail=f"error reaching Gemini: {exc}",
                is_external=True,
            )
