"""Provider-independent LLM abstraction, metadata, and normalized error contracts."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Any, Iterator


class ProviderErrorCategory(str, Enum):
    """Normalized application-level LLM provider error categories."""

    MISSING_CREDENTIALS = "missing_credentials"
    INVALID_CREDENTIALS = "invalid_credentials"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    NETWORK_TIMEOUT = "network_timeout"
    RATE_LIMIT = "rate_limit"
    QUOTA_EXCEEDED = "quota_exceeded"
    MODEL_UNAVAILABLE = "model_unavailable"
    UNSUPPORTED_OPERATION = "unsupported_operation"
    INVALID_RESPONSE = "invalid_response"
    GENERATION_FAILURE = "generation_failure"


class LLMProviderError(RuntimeError):
    """Normalized provider exception (never contains raw credentials)."""

    def __init__(
        self,
        category: ProviderErrorCategory,
        message: str,
        *,
        provider_id: str = "",
        recoverable: bool = True,
    ) -> None:
        super().__init__(message)
        self.category = category
        self.provider_id = provider_id
        self.message = message
        self.recoverable = recoverable


@dataclass(frozen=True, slots=True)
class ProviderInfo:
    """Static metadata describing a registered LLM provider."""

    provider_id: str
    display_name: str
    classification: str  # "Local" | "Cloud"
    requires_credentials: bool = False
    credential_env_var: str | None = None
    connection_env_var: str | None = None
    description: str = ""


@dataclass(frozen=True, slots=True)
class ModelMetadata:
    """Normalized metadata for a discovered provider model (no fabricated fields)."""

    model_id: str
    display_name: str
    provider_id: str
    family: str | None = None
    context_window: int | None = None
    supported_features: tuple[str, ...] = ()
    supports_streaming: bool = True
    available: bool = True


class LLMProviderAdapter(ABC):
    """Common provider adapter interface (zero provider-specific assumptions)."""

    @property
    @abstractmethod
    def provider_id(self) -> str:
        """Unique provider identifier (e.g. 'ollama', 'gemini')."""
        raise NotImplementedError

    @property
    @abstractmethod
    def active_model(self) -> str:
        """Currently configured model identifier for this adapter."""
        raise NotImplementedError

    @abstractmethod
    def info(self) -> ProviderInfo:
        """Return static ProviderInfo for this adapter."""
        raise NotImplementedError

    @abstractmethod
    def is_configured(self) -> tuple[bool, str | None]:
        """Return (configured, setup_message_if_missing)."""
        raise NotImplementedError

    @abstractmethod
    def list_models(self) -> list[ModelMetadata]:
        """Dynamically discover available models from the provider."""
        raise NotImplementedError

    def get_model_metadata(self, model_id: str) -> ModelMetadata | None:
        """Retrieve metadata for *model_id* if available."""
        for m in self.list_models():
            if m.model_id == model_id:
                return m
        return None

    @abstractmethod
    def validate_connection(self) -> dict[str, Any]:
        """Validate provider connectivity/credentials and return status dict."""
        raise NotImplementedError

    @abstractmethod
    def generate(self, prompt: str) -> str:
        """Generate a complete response for *prompt*."""
        raise NotImplementedError

    def generate_stream(self, prompt: str) -> Iterator[str]:
        """Yield response chunks for *prompt*."""
        yield self.generate(prompt)

    def warm_up(self) -> dict[str, Any]:
        """Verify health and optionally warm the active model."""
        return self.validate_connection()

    def abort(self) -> None:
        """Abort any in-flight generation request if supported."""
        return None
