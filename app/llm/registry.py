"""Central extensible registry for SentinelAI LLM provider adapters."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from app.llm.providers import (
    LLMProviderAdapter,
    LLMProviderError,
    ProviderErrorCategory,
    ProviderInfo,
)

ProviderFactory = Callable[..., LLMProviderAdapter]


@dataclass(frozen=True, slots=True)
class _RegisteredProvider:
    info: ProviderInfo
    factory: ProviderFactory


class LLMProviderRegistry:
    """Registers, discovers, and instantiates LLMProviderAdapter implementations."""

    def __init__(self) -> None:
        self._providers: dict[str, _RegisteredProvider] = {}

    def register(
        self,
        info: ProviderInfo,
        factory: ProviderFactory,
    ) -> None:
        pid = info.provider_id.strip().lower()
        if not pid:
            raise ValueError("provider_id must be non-empty.")
        if pid in self._providers:
            raise ValueError(f"Provider '{pid}' is already registered.")
        self._providers[pid] = _RegisteredProvider(info=info, factory=factory)

    def list_providers(self) -> list[ProviderInfo]:
        return [entry.info for entry in self._providers.values()]

    def get_info(self, provider_id: str) -> ProviderInfo | None:
        entry = self._providers.get((provider_id or "").strip().lower())
        return entry.info if entry is not None else None

    def create(self, provider_id: str, **kwargs: Any) -> LLMProviderAdapter:
        pid = (provider_id or "").strip().lower()
        entry = self._providers.get(pid)
        if entry is None:
            raise LLMProviderError(
                ProviderErrorCategory.UNSUPPORTED_OPERATION,
                f"Unknown LLM provider '{provider_id}'.",
                provider_id=pid,
                recoverable=False,
            )
        return entry.factory(**kwargs)


_DEFAULT_REGISTRY: LLMProviderRegistry | None = None


def get_default_provider_registry() -> LLMProviderRegistry:
    """Return the singleton registry pre-populated with Ollama and Gemini."""
    global _DEFAULT_REGISTRY
    if _DEFAULT_REGISTRY is None:
        from app.llm.gemini_adapter import GEMINI_PROVIDER_INFO, GeminiProviderAdapter
        from app.llm.ollama_adapter import OLLAMA_PROVIDER_INFO, OllamaProviderAdapter

        reg = LLMProviderRegistry()
        reg.register(OLLAMA_PROVIDER_INFO, lambda **kw: OllamaProviderAdapter(**kw))
        reg.register(GEMINI_PROVIDER_INFO, lambda **kw: GeminiProviderAdapter(**kw))
        _DEFAULT_REGISTRY = reg
    return _DEFAULT_REGISTRY
