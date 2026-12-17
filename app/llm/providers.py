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


class ModelCapabilityCategory(str, Enum):
    """Normalized model capability classification."""

    TEXT_GENERATION = "text_generation"
    EMBEDDING = "embedding"
    TTS = "tts"
    ASR = "asr"
    IMAGE_GENERATION = "image_generation"
    MULTIMODAL = "multimodal"
    UNKNOWN = "unknown"


_TTS_MARKERS = ("tts", "kokoro", "piper", "bark", "xtts", "orpheus", "parler")
_EMBED_MARKERS = ("embed", "embedding", "nomic-bert", "bge-", "bge:", "e5-", "text-embedding")
_ASR_MARKERS = ("whisper", "asr", "wav2vec", "parakeet", "faster-whisper")
_IMAGE_MARKERS = ("imagen", "veo", "flux", "sdxl", "stable-diffusion", "dall-e")
_KNOWN_TEXT_FAMILIES = (
    "llama",
    "qwen",
    "mistral",
    "gemma",
    "phi",
    "deepseek",
    "gemini",
    "codellama",
    "starcoder",
    "command-r",
    "granite",
    "smollm",
    "vicuna",
    "orca",
    "yi",
    "tinyllama",
    "olmo",
)


def classify_model_capability(
    model_id: str,
    *,
    family: str | None = None,
    capabilities: tuple[str, ...] | list[str] = (),
    supported_features: tuple[str, ...] | list[str] = (),
) -> tuple[ModelCapabilityCategory, bool]:
    """Classify a model from provider metadata and fail closed on non-text or unknown models."""
    mid = (model_id or "").strip().lower()
    fam = (family or "").strip().lower()
    combined = f"{mid} {fam}".strip()
    caps = {str(c).strip().lower() for c in (capabilities or ())}
    feats = {str(f).strip().lower() for f in (supported_features or ())}

    # Explicit non-text modality markers always disqualify ordinary text chat/planning
    if any(m in combined for m in _TTS_MARKERS):
        return ModelCapabilityCategory.TTS, False
    if any(m in combined for m in _ASR_MARKERS):
        return ModelCapabilityCategory.ASR, False
    if any(m in combined for m in _IMAGE_MARKERS):
        return ModelCapabilityCategory.IMAGE_GENERATION, False
    if any(m in combined for m in _EMBED_MARKERS) or ("embedding" in caps and "completion" not in caps):
        return ModelCapabilityCategory.EMBEDDING, False
    if feats and "generatecontent" not in feats and "generate" not in feats and "stream" not in feats:
        if any("embed" in f for f in feats):
            return ModelCapabilityCategory.EMBEDDING, False
        return ModelCapabilityCategory.UNKNOWN, False

    # Authoritative provider capabilities
    if "completion" in caps:
        if "vision" in caps:
            return ModelCapabilityCategory.MULTIMODAL, True
        return ModelCapabilityCategory.TEXT_GENERATION, True
    if "generatecontent" in feats:
        return ModelCapabilityCategory.TEXT_GENERATION, True

    # Known text-generation model families when provider did not return capabilities array
    if any(k in combined for k in _KNOWN_TEXT_FAMILIES):
        return ModelCapabilityCategory.TEXT_GENERATION, True

    return ModelCapabilityCategory.UNKNOWN, False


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
    capability_category: ModelCapabilityCategory = ModelCapabilityCategory.TEXT_GENERATION
    supports_text_generation: bool = True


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

    def ensure_text_generation_capable(self, model_id: str | None = None) -> None:
        """Fail closed if *model_id* (or active_model) is not text-generation compatible."""
        target = (model_id or self.active_model or "").strip()
        if not target:
            return
        cat, ok = classify_model_capability(target)
        if not ok:
            raise LLMProviderError(
                ProviderErrorCategory.UNSUPPORTED_OPERATION,
                f"Model '{target}' ({cat.value}) is not compatible with text generation.",
                provider_id=self.provider_id,
                recoverable=True,
            )
