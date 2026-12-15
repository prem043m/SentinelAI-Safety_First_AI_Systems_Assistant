"""Ollama provider adapter with dynamic model discovery and streaming."""

from __future__ import annotations

import json
import threading
import time
from typing import Any, Iterator

import requests

from app.config.env import get_active_model_name, get_ollama_base_url
from app.config.settings import REQUEST_TIMEOUT
from app.core.logger import RequestLogger
from app.core.timing import record_metadata, record_timing
from app.llm.providers import (
    LLMProviderAdapter,
    LLMProviderError,
    ModelCapabilityCategory,
    ModelMetadata,
    ProviderErrorCategory,
    ProviderInfo,
    classify_model_capability,
)

logger = RequestLogger("SentinelAI.OllamaAdapter")

OLLAMA_PROVIDER_INFO = ProviderInfo(
    provider_id="ollama",
    display_name="Ollama",
    classification="Local",
    requires_credentials=False,
    credential_env_var=None,
    connection_env_var="OLLAMA_BASE_URL",
    description="Local inference via Ollama REST API.",
)


class OllamaProviderAdapter(LLMProviderAdapter):
    """Ollama-backed LLMProviderAdapter."""

    def __init__(
        self,
        *,
        model: str | None = None,
        base_url: str | None = None,
        timeout: int = REQUEST_TIMEOUT,
    ) -> None:
        self._model = (model or get_active_model_name()).strip()
        self._base_url = (base_url or get_ollama_base_url()).strip().rstrip("/")
        self._timeout = timeout
        self._lock = threading.Lock()
        self._active_response: requests.Response | None = None

    @property
    def provider_id(self) -> str:
        return "ollama"

    @property
    def active_model(self) -> str:
        return self._model

    @property
    def base_url(self) -> str:
        return self._base_url

    def info(self) -> ProviderInfo:
        return OLLAMA_PROVIDER_INFO

    def is_configured(self) -> tuple[bool, str | None]:
        return True, None

    def abort(self) -> None:
        with self._lock:
            if self._active_response is not None:
                try:
                    self._active_response.close()
                    if hasattr(self._active_response, "raw") and self._active_response.raw:
                        self._active_response.raw.close()
                except Exception as exc:
                    logger.debug("Error closing aborted Ollama response: %s", exc)
                self._active_response = None

    def list_models(self) -> list[ModelMetadata]:
        url = f"{self._base_url}/api/tags"
        try:
            res = requests.get(url, timeout=5)
            res.raise_for_status()
            payload = res.json()
        except requests.exceptions.Timeout as exc:
            raise LLMProviderError(
                ProviderErrorCategory.NETWORK_TIMEOUT,
                f"Timed out querying Ollama models at {self._base_url}.",
                provider_id="ollama",
            ) from exc
        except requests.exceptions.ConnectionError as exc:
            raise LLMProviderError(
                ProviderErrorCategory.PROVIDER_UNAVAILABLE,
                f"Ollama is unreachable at {self._base_url}. Ensure Ollama is running.",
                provider_id="ollama",
            ) from exc
        except (requests.exceptions.RequestException, ValueError) as exc:
            raise LLMProviderError(
                ProviderErrorCategory.INVALID_RESPONSE,
                f"Invalid response from Ollama tags API: {type(exc).__name__}.",
                provider_id="ollama",
            ) from exc

        models: list[ModelMetadata] = []
        for entry in payload.get("models", []) or []:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("name") or "").strip()
            if not name:
                continue
            details = entry.get("details") if isinstance(entry.get("details"), dict) else {}
            family = str(details.get("family") or "").strip() or None
            show_caps = self._fetch_show_capabilities(name)
            cat, text_ok = classify_model_capability(name, family=family, capabilities=show_caps)
            models.append(
                ModelMetadata(
                    model_id=name,
                    display_name=name,
                    provider_id="ollama",
                    family=family,
                    supported_features=("generate", "stream") if text_ok else (cat.value,),
                    supports_streaming=text_ok,
                    available=True,
                    capability_category=cat,
                    supports_text_generation=text_ok,
                )
            )
        return models

    def _fetch_show_capabilities(self, model_name: str) -> tuple[str, ...]:
        """Query Ollama /api/show for authoritative model capabilities when available."""
        try:
            res = requests.post(
                f"{self._base_url}/api/show",
                json={"name": model_name},
                timeout=2,
            )
            if getattr(res, "status_code", 200) >= 400:
                return ()
            data = res.json()
            if isinstance(data, dict):
                caps = data.get("capabilities")
                if isinstance(caps, (list, tuple)):
                    return tuple(str(c) for c in caps if c)
        except Exception:
            return ()
        return ()

    def validate_connection(self) -> dict[str, Any]:
        status: dict[str, Any] = {
            "provider_id": "ollama",
            "connected": False,
            "model_installed": False,
            "models": [],
            "active_model": self._model,
        }
        try:
            models = self.list_models()
        except LLMProviderError as exc:
            status["error"] = exc.message
            return status

        status["connected"] = True
        names = [m.model_id for m in models]
        status["models"] = names
        status["model_metadata"] = {m.model_id: m for m in models}
        base = self._model.split(":")[0]
        status["model_installed"] = self._model in names or any(base in n for n in names)
        return status

    def _map_http_error(self, exc: requests.exceptions.HTTPError) -> LLMProviderError:
        code = exc.response.status_code if exc.response is not None else 0
        if code == 404:
            return LLMProviderError(
                ProviderErrorCategory.MODEL_UNAVAILABLE,
                f"Ollama model '{self._model}' was not found. Pull or select an installed model.",
                provider_id="ollama",
            )
        return LLMProviderError(
            ProviderErrorCategory.GENERATION_FAILURE,
            f"Ollama returned HTTP {code}.",
            provider_id="ollama",
        )

    def generate(self, prompt: str) -> str:
        self.ensure_text_generation_capable(self._model)
        url = f"{self._base_url}/api/generate"
        payload = {"model": self._model, "prompt": prompt, "stream": False}
        start_post = time.perf_counter()

        try:
            response = requests.post(url, json=payload, timeout=self._timeout, stream=True)
        except requests.exceptions.Timeout as exc:
            raise LLMProviderError(
                ProviderErrorCategory.NETWORK_TIMEOUT,
                f"Ollama request timed out after {self._timeout}s.",
                provider_id="ollama",
            ) from exc
        except requests.exceptions.ConnectionError as exc:
            raise LLMProviderError(
                ProviderErrorCategory.PROVIDER_UNAVAILABLE,
                f"Ollama is unreachable at {self._base_url}.",
                provider_id="ollama",
            ) from exc

        with self._lock:
            self._active_response = response
        try:
            headers_received = time.perf_counter()
            response.raise_for_status()
            content = response.content
            stream_completed = time.perf_counter()
        except requests.exceptions.HTTPError as exc:
            raise self._map_http_error(exc) from exc
        finally:
            with self._lock:
                if self._active_response is response:
                    self._active_response = None
            try:
                response.close()
            except Exception:
                pass

        try:
            data = json.loads(content)
        except ValueError as exc:
            raise LLMProviderError(
                ProviderErrorCategory.INVALID_RESPONSE,
                "Ollama returned invalid JSON.",
                provider_id="ollama",
            ) from exc

        if "response" not in data:
            raise LLMProviderError(
                ProviderErrorCategory.INVALID_RESPONSE,
                "Ollama response missing 'response' field.",
                provider_id="ollama",
            )

        record_metadata("model_name", self._model)
        record_metadata("provider_id", "ollama")
        record_timing("LLMPostHeaders", (headers_received - start_post) * 1000.0)
        record_timing("LLMStreamRead", (stream_completed - headers_received) * 1000.0)
        record_timing("LLMRequest", (time.perf_counter() - start_post) * 1000.0)
        return str(data["response"])

    def generate_stream(self, prompt: str) -> Iterator[str]:
        url = f"{self._base_url}/api/generate"
        payload = {"model": self._model, "prompt": prompt, "stream": True}
        try:
            response = requests.post(url, json=payload, timeout=self._timeout, stream=True)
        except requests.exceptions.Timeout as exc:
            raise LLMProviderError(
                ProviderErrorCategory.NETWORK_TIMEOUT,
                f"Ollama stream timed out after {self._timeout}s.",
                provider_id="ollama",
            ) from exc
        except requests.exceptions.ConnectionError as exc:
            raise LLMProviderError(
                ProviderErrorCategory.PROVIDER_UNAVAILABLE,
                f"Ollama is unreachable at {self._base_url}.",
                provider_id="ollama",
            ) from exc

        with self._lock:
            self._active_response = response
        try:
            response.raise_for_status()
            for raw_line in response.iter_lines(decode_unicode=True):
                if not raw_line:
                    continue
                chunk = json.loads(raw_line)
                token = chunk.get("response", "")
                if token:
                    yield token
                if chunk.get("done"):
                    break
        except requests.exceptions.HTTPError as exc:
            raise self._map_http_error(exc) from exc
        finally:
            with self._lock:
                if self._active_response is response:
                    self._active_response = None
            try:
                response.close()
            except Exception:
                pass
