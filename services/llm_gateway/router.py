"""LLM gateway routing with a fail-closed data-classification policy.

Rules (blueprint v1.1 section 4, "Provider routing policy"):
1. The classification policy is evaluated BEFORE provider selection; an
   unknown classification is refused outright.
2. A disallowed external provider is rejected BEFORE prompt construction or
   any network transmission.
3. Fallback on provider error may only land on a provider that is ALSO
   allowed for the classification — confidential content can never drift from
   a local model to an external API.
"""

from __future__ import annotations

from jsonschema import Draft202012Validator

from services.llm_gateway.base import (
    EmbeddingResult,
    LLMError,
    PolicyViolation,
    ProviderHealth,
    ProviderNotConfigured,
    StructuredResult,
    TextResult,
)

KNOWN_CLASSIFICATIONS = frozenset(
    {"public", "synthetic", "internal", "confidential", "restricted"}
)


class LLMGateway:
    def __init__(
        self,
        *,
        providers: dict,
        default_provider: str,
        external_allowed_for: set[str],
        confidential_default: str,
        fallback: str,
        embeddings_provider: str = "mock",
    ) -> None:
        if default_provider not in providers:
            raise ValueError(f"default provider '{default_provider}' is not registered")
        self._providers = providers
        self._default = default_provider
        self._external_allowed_for = set(external_allowed_for)
        self._confidential_default = confidential_default
        self._fallback = fallback
        self._embeddings_provider = embeddings_provider

    # ------------------------------------------------------------------ policy
    def _is_external(self, provider_name: str) -> bool:
        provider = self._providers[provider_name]
        return getattr(provider, "is_external", False)

    def _check_classification(self, classification: str) -> None:
        if classification not in KNOWN_CLASSIFICATIONS:
            raise PolicyViolation(
                f"Unknown data classification '{classification}'. Known: "
                f"{sorted(KNOWN_CLASSIFICATIONS)}. Refusing to route (fail closed)."
            )

    def _select(self, *, classification: str,
                requested: str | None) -> str:
        """Return the provider name to use. Raises PolicyViolation when the
        request would send disallowed data externally (checked FIRST, before
        provider existence, prompt construction or network transmission)."""
        if requested:
            if requested not in self._providers:
                if classification not in self._external_allowed_for:
                    raise PolicyViolation(
                        f"Classification '{classification}' may not be routed to "
                        f"provider '{requested}' (external or unregistered). "
                        "Blocked before prompt construction or network "
                        "transmission."
                    )
                raise LLMError(f"Unknown provider '{requested}'.")
            if (self._is_external(requested)
                    and classification not in self._external_allowed_for):
                raise PolicyViolation(
                    f"Classification '{classification}' may not be sent to the "
                    f"external provider '{requested}'. Blocked before prompt "
                    "construction or network transmission."
                )
            return requested
        target = self._default
        if (self._is_external(target)
                and classification not in self._external_allowed_for):
            # Default was external but this classification is not allowed:
            # switch to the configured confidential default (local provider).
            target = self._confidential_default
            if target not in self._providers:
                raise LLMError(
                    f"confidential_default provider '{target}' is not registered."
                )
        return target

    def _fallback_provider(self, classification: str) -> str:
        """Fallback target that respects the classification policy."""
        candidate = self._fallback
        if self._is_external(candidate) and classification not in self._external_allowed_for:
            # Never drift confidential content to an external fallback.
            raise LLMError(
                "Configured fallback is external and not allowed for this "
                "classification; failing closed instead of switching provider."
            )
        return candidate

    # ---------------------------------------------------------------- operations
    def generate_text(self, prompt: str, *, classification: str, task: str = "generic",
                      requested_provider: str | None = None, model: str | None = None,
                      timeout_s: float | None = None,
                      correlation_id: str | None = None) -> TextResult:
        self._check_classification(classification)
        provider_name = self._select(classification=classification, requested=requested_provider)
        try:
            return self._providers[provider_name].generate_text(
                prompt, model=model, timeout_s=timeout_s, correlation_id=correlation_id
            )
        except ProviderNotConfigured:
            raise
        except LLMError as exc:
            if not exc.retryable:
                raise
            fallback = self._fallback_provider(classification)
            result = self._providers[fallback].generate_text(
                prompt, model=model, timeout_s=timeout_s, correlation_id=correlation_id
            )
            return TextResult(
                provider=result.provider,
                model=result.model,
                text=result.text,
                latency_ms=result.latency_ms,
                usage=result.usage,
                note=f"primary provider '{provider_name}' failed ({exc}); "
                     f"policy-compliant fallback '{fallback}' used",
            )

    def generate_structured(self, prompt: str, schema: dict, *,
                            classification: str, task: str = "generic",
                            requested_provider: str | None = None,
                            model: str | None = None,
                            timeout_s: float | None = None,
                            correlation_id: str | None = None) -> StructuredResult:
        self._check_classification(classification)
        provider_name = self._select(classification=classification, requested=requested_provider)
        try:
            result = self._providers[provider_name].generate_structured(
                prompt, schema, model=model, timeout_s=timeout_s,
                correlation_id=correlation_id,
            )
        except ProviderNotConfigured:
            raise
        except LLMError as exc:
            if not exc.retryable:
                raise
            fallback = self._fallback_provider(classification)
            result = self._providers[fallback].generate_structured(
                prompt, schema, model=model, timeout_s=timeout_s,
                correlation_id=correlation_id,
            )
            result = StructuredResult(
                provider=result.provider, model=result.model, data=result.data,
                validation=result.validation, latency_ms=result.latency_ms,
                usage=result.usage,
                note=f"primary provider '{provider_name}' failed ({exc}); "
                     f"policy-compliant fallback '{fallback}' used",
            )
        # Schema validation at the gateway boundary for real providers.
        if result.validation != "failed":
            try:
                Draft202012Validator(schema).validate(result.data)
                validation = "passed"
            except Exception:
                validation = "failed"
            result = StructuredResult(
                provider=result.provider, model=result.model, data=result.data,
                validation=validation, latency_ms=result.latency_ms,
                usage=result.usage, note=result.note,
            )
        return result

    def embed_texts(self, texts: list[str], *, classification: str,
                    model: str | None = None, timeout_s: float | None = None,
                    correlation_id: str | None = None) -> EmbeddingResult:
        self._check_classification(classification)
        provider_name = self._embeddings_provider
        if provider_name not in self._providers:
            raise LLMError(f"Embeddings provider '{provider_name}' is not registered.")
        if self._is_external(provider_name) and classification not in self._external_allowed_for:
            raise PolicyViolation(
                f"Embeddings provider '{provider_name}' is external and not "
                f"allowed for classification '{classification}'."
            )
        try:
            return self._providers[provider_name].embed_texts(
                texts, model=model, timeout_s=timeout_s, correlation_id=correlation_id
            )
        except LLMError as exc:
            if not exc.retryable or provider_name == "mock":
                raise
            # Deterministic mock is always allowed as an embeddings fallback.
            return self._providers["mock"].embed_texts(
                texts, model=model, timeout_s=timeout_s, correlation_id=correlation_id
            )

    def health_report(self) -> dict[str, ProviderHealth]:
        return {
            name: provider.health_check()
            for name, provider in self._providers.items()
        }
