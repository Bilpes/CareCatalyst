"""Ollama adapter (preferred local inference runtime, blueprint v1.1).

Plain HTTP calls only — no provider SDK. Model names and base URL come from
configuration; the Ollama API is bound to the Docker network/localhost and is
never exposed publicly.
"""

from __future__ import annotations

import json
import time

import httpx

from services.llm_gateway.base import (
    EmbeddingResult,
    ProviderHealth,
    ProviderUnavailable,
    StructuredResult,
    TextResult,
)

DEFAULT_TIMEOUT_S = 120.0  # CPU-only inference can be slow on 16 GB laptops


class OllamaProvider:
    name = "ollama"
    is_external = False

    def __init__(self, *, base_url: str, model: str, timeout_s: float = DEFAULT_TIMEOUT_S):
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout_s

    @property
    def model(self) -> str:
        return self._model

    def _client(self, timeout_s: float | None) -> httpx.Client:
        return httpx.Client(base_url=self._base_url, timeout=timeout_s or self._timeout)

    def _post(self, path: str, payload: dict, timeout_s: float | None) -> dict:
        try:
            with self._client(timeout_s) as client:
                response = client.post(path, json=payload)
                response.raise_for_status()
                return response.json()
        except httpx.TimeoutException as exc:
            raise ProviderUnavailable(f"Ollama timed out on {path}: {exc}") from exc
        except httpx.ConnectError as exc:
            raise ProviderUnavailable(
                "Ollama is not reachable. Start it with "
                "`docker compose --profile llm up -d ollama` (see README)."
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailable(f"Ollama HTTP error on {path}: {exc}") from exc

    def generate_text(self, prompt: str, *, model: str | None = None,
                      timeout_s: float | None = None,
                      correlation_id: str | None = None) -> TextResult:
        started = time.perf_counter()
        used_model = model or self._model
        if not used_model:
            raise ProviderUnavailable(
                "OLLAMA_MODEL is not configured. Pull a small model and set "
                "OLLAMA_MODEL in .env (see README 'Enable Ollama')."
            )
        body = self._post(
            "/api/generate",
            {"model": used_model, "prompt": prompt, "stream": False},
            timeout_s,
        )
        return TextResult(
            provider=self.name,
            model=used_model,
            text=str(body.get("response", "")),
            latency_ms=int((time.perf_counter() - started) * 1000),
            usage={
                "prompt_eval_count": body.get("prompt_eval_count"),
                "eval_count": body.get("eval_count"),
            },
        )

    def generate_structured(self, prompt: str, schema: dict, *,
                            model: str | None = None,
                            timeout_s: float | None = None,
                            correlation_id: str | None = None) -> StructuredResult:
        started = time.perf_counter()
        used_model = model or self._model
        if not used_model:
            raise ProviderUnavailable("OLLAMA_MODEL is not configured (see README).")
        body = self._post(
            "/api/chat",
            {
                "model": used_model,
                "messages": [{"role": "user", "content": prompt}],
                "stream": False,
                "format": "json",
            },
            timeout_s,
        )
        raw = (body.get("message") or {}).get("content", "")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return StructuredResult(
                provider=self.name, model=used_model, data={}, validation="failed",
                latency_ms=int((time.perf_counter() - started) * 1000),
                note="model returned invalid JSON",
            )
        return StructuredResult(
            provider=self.name,
            model=used_model,
            data=data,
            validation="unvalidated",  # schema validation happens at the gateway
            latency_ms=int((time.perf_counter() - started) * 1000),
        )

    def embed_texts(self, texts: list[str], *, model: str | None = None,
                    timeout_s: float | None = None,
                    correlation_id: str | None = None) -> EmbeddingResult:
        used_model = model or self._model
        if not used_model:
            raise ProviderUnavailable("OLLAMA_MODEL is not configured (see README).")
        vectors = []
        for text in texts:
            body = self._post(
                "/api/embeddings", {"model": used_model, "prompt": text}, timeout_s
            )
            vectors.append(list(body["embedding"]))
        return EmbeddingResult(
            provider=self.name,
            model=used_model,
            vectors=vectors,
            dimensions=len(vectors[0]) if vectors else 0,
        )

    def health_check(self, timeout_s: float = 3.0) -> ProviderHealth:
        try:
            with self._client(timeout_s) as client:
                response = client.get("/api/tags")
                response.raise_for_status()
                models = [m.get("name", "?") for m in response.json().get("models", [])]
            return ProviderHealth(
                provider=self.name,
                status="ok",
                detail=f"local runtime up; {len(models)} model(s) pulled",
                is_external=False,
            )
        except httpx.HTTPError:
            return ProviderHealth(
                provider=self.name,
                status="unavailable",
                detail="not reachable (optional service; start with "
                       "`docker compose --profile llm up -d ollama`)",
                is_external=False,
            )
