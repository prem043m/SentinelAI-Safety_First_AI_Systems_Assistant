"""Google Gemini cloud provider adapter using the official Gemini REST v1beta API."""

from __future__ import annotations

import json
import threading
from typing import Any, Iterator

import requests

from app.config.env import get_provider_credential, redact_secrets
from app.config.settings import REQUEST_TIMEOUT
from app.core.logger import RequestLogger
from app.core.timing import record_metadata
from app.llm.providers import (
    LLMProviderAdapter,
    LLMProviderError,
    ModelCapabilityCategory,
    ModelMetadata,
    ProviderErrorCategory,
    ProviderInfo,
    classify_model_capability,
)

logger = RequestLogger("SentinelAI.GeminiAdapter")

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"

GEMINI_PROVIDER_INFO = ProviderInfo(
    provider_id="gemini",
    display_name="Google Gemini",
    classification="Cloud",
    requires_credentials=True,
    credential_env_var="GEMINI_API_KEY",
    connection_env_var=None,
    description="Cloud inference via Google Gemini API (requires GEMINI_API_KEY).",
)


class GeminiProviderAdapter(LLMProviderAdapter):
    """Google Gemini-backed LLMProviderAdapter."""

    def __init__(
        self,
        *,
        model: str | None = None,
        api_key: str | None = None,
        base_url: str = GEMINI_API_BASE,
        timeout: int = REQUEST_TIMEOUT,
    ) -> None:
        self._model = (model or "").strip()
        self._api_key = api_key if api_key is not None else get_provider_credential("gemini")
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._lock = threading.Lock()
        self._active_response: requests.Response | None = None

    @property
    def provider_id(self) -> str:
        return "gemini"

    @property
    def active_model(self) -> str:
        return self._model

    def info(self) -> ProviderInfo:
        return GEMINI_PROVIDER_INFO

    def is_configured(self) -> tuple[bool, str | None]:
        key = (self._api_key or "").strip()
        if not key:
            return (
                False,
                "GEMINI_API_KEY is not configured. Set GEMINI_API_KEY in .env or your environment and reload.",
            )
        return True, None

    def _require_key(self) -> str:
        ok, msg = self.is_configured()
        if not ok:
            raise LLMProviderError(
                ProviderErrorCategory.MISSING_CREDENTIALS,
                msg or "GEMINI_API_KEY is missing.",
                provider_id="gemini",
                recoverable=True,
            )
        return self._api_key.strip()

    def _headers(self) -> dict[str, str]:
        return {
            "x-goog-api-key": self._require_key(),
            "Content-Type": "application/json",
        }

    def abort(self) -> None:
        with self._lock:
            if self._active_response is not None:
                try:
                    self._active_response.close()
                except Exception:
                    pass
                self._active_response = None

    def _normalize_http_error(self, resp: requests.Response) -> LLMProviderError:
        status = resp.status_code
        raw_msg = ""
        try:
            err_obj = resp.json().get("error", {})
            raw_msg = str(err_obj.get("message") or "")
        except Exception:
            raw_msg = ""
        safe_msg = redact_secrets(raw_msg, extra_secrets=(self._api_key,))

        if status in (401, 403) or (status == 400 and "api key" in safe_msg.lower()):
            return LLMProviderError(
                ProviderErrorCategory.INVALID_CREDENTIALS,
                "Gemini API key was rejected. Verify GEMINI_API_KEY in .env.",
                provider_id="gemini",
            )
        if status == 404:
            return LLMProviderError(
                ProviderErrorCategory.MODEL_UNAVAILABLE,
                f"Gemini model '{self._model}' is unavailable or unsupported.",
                provider_id="gemini",
            )
        if status == 429:
            cat = (
                ProviderErrorCategory.QUOTA_EXCEEDED
                if "quota" in safe_msg.lower()
                else ProviderErrorCategory.RATE_LIMIT
            )
            return LLMProviderError(
                cat,
                "Gemini API rate limit or quota exceeded. Wait and retry or check your billing quota.",
                provider_id="gemini",
            )
        return LLMProviderError(
            ProviderErrorCategory.GENERATION_FAILURE,
            f"Gemini API request failed (HTTP {status}).",
            provider_id="gemini",
        )

    def list_models(self) -> list[ModelMetadata]:
        headers = self._headers()
        url = f"{self._base_url}/models"
        try:
            res = requests.get(url, headers=headers, timeout=10)
            if res.status_code >= 400:
                raise self._normalize_http_error(res)
            payload = res.json()
        except LLMProviderError:
            raise
        except requests.exceptions.Timeout as exc:
            raise LLMProviderError(
                ProviderErrorCategory.NETWORK_TIMEOUT,
                "Timed out querying Google Gemini models.",
                provider_id="gemini",
            ) from exc
        except requests.exceptions.ConnectionError as exc:
            raise LLMProviderError(
                ProviderErrorCategory.PROVIDER_UNAVAILABLE,
                "Unable to reach Google Gemini API. Check network connectivity.",
                provider_id="gemini",
            ) from exc
        except (requests.exceptions.RequestException, ValueError) as exc:
            raise LLMProviderError(
                ProviderErrorCategory.INVALID_RESPONSE,
                f"Invalid response from Gemini models API: {type(exc).__name__}.",
                provider_id="gemini",
            ) from exc

        models: list[ModelMetadata] = []
        for entry in payload.get("models", []) or []:
            if not isinstance(entry, dict):
                continue
            methods = tuple(str(m) for m in (entry.get("supportedGenerationMethods") or []))
            if "generateContent" not in methods:
                continue
            raw_name = str(entry.get("name") or "").strip()
            model_id = raw_name.removeprefix("models/")
            if not model_id:
                continue
            display = str(entry.get("displayName") or model_id).strip()
            ctx_limit = entry.get("inputTokenLimit")
            cat, text_ok = classify_model_capability(
                model_id,
                family="gemini",
                supported_features=methods,
            )
            models.append(
                ModelMetadata(
                    model_id=model_id,
                    display_name=display,
                    provider_id="gemini",
                    family="gemini",
                    context_window=int(ctx_limit) if isinstance(ctx_limit, int) else None,
                    supported_features=methods,
                    supports_streaming=text_ok,
                    available=True,
                    capability_category=cat,
                    supports_text_generation=text_ok,
                )
            )
        return models

    def validate_connection(self) -> dict[str, Any]:
        ok, msg = self.is_configured()
        status: dict[str, Any] = {
            "provider_id": "gemini",
            "connected": False,
            "configured": ok,
            "models": [],
            "active_model": self._model,
        }
        if not ok:
            status["error"] = msg
            return status
        try:
            models = self.list_models()
        except LLMProviderError as exc:
            status["error"] = exc.message
            return status

        status["connected"] = True
        status["models"] = [m.model_id for m in models]
        status["model_metadata"] = {m.model_id: m for m in models}
        status["model_installed"] = (self._model in status["models"]) if self._model else bool(models)
        return status

    @staticmethod
    def _extract_text(data: dict[str, Any]) -> str:
        candidates = data.get("candidates") or []
        if not candidates:
            return ""
        content = candidates[0].get("content") or {}
        parts = content.get("parts") or []
        return "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict))

    def generate(self, prompt: str) -> str:
        if not self._model:
            raise LLMProviderError(
                ProviderErrorCategory.MODEL_UNAVAILABLE,
                "No Gemini model selected. Choose a model in Settings.",
                provider_id="gemini",
            )
        self.ensure_text_generation_capable(self._model)
        headers = self._headers()
        url = f"{self._base_url}/models/{self._model}:generateContent"
        body = {"contents": [{"parts": [{"text": prompt}]}]}

        try:
            resp = requests.post(url, headers=headers, json=body, timeout=self._timeout)
        except requests.exceptions.Timeout as exc:
            raise LLMProviderError(
                ProviderErrorCategory.NETWORK_TIMEOUT,
                f"Gemini request timed out after {self._timeout}s.",
                provider_id="gemini",
            ) from exc
        except requests.exceptions.ConnectionError as exc:
            raise LLMProviderError(
                ProviderErrorCategory.PROVIDER_UNAVAILABLE,
                "Unable to reach Google Gemini API.",
                provider_id="gemini",
            ) from exc

        if resp.status_code >= 400:
            raise self._normalize_http_error(resp)

        try:
            data = resp.json()
        except ValueError as exc:
            raise LLMProviderError(
                ProviderErrorCategory.INVALID_RESPONSE,
                "Gemini returned invalid JSON.",
                provider_id="gemini",
            ) from exc

        record_metadata("model_name", self._model)
        record_metadata("provider_id", "gemini")
        return self._extract_text(data)

    def generate_stream(self, prompt: str) -> Iterator[str]:
        if not self._model:
            raise LLMProviderError(
                ProviderErrorCategory.MODEL_UNAVAILABLE,
                "No Gemini model selected. Choose a model in Settings.",
                provider_id="gemini",
            )
        self.ensure_text_generation_capable(self._model)
        headers = self._headers()
        url = f"{self._base_url}/models/{self._model}:streamGenerateContent?alt=sse"
        body = {"contents": [{"parts": [{"text": prompt}]}]}

        try:
            resp = requests.post(url, headers=headers, json=body, timeout=self._timeout, stream=True)
        except requests.exceptions.Timeout as exc:
            raise LLMProviderError(
                ProviderErrorCategory.NETWORK_TIMEOUT,
                f"Gemini stream timed out after {self._timeout}s.",
                provider_id="gemini",
            ) from exc
        except requests.exceptions.ConnectionError as exc:
            raise LLMProviderError(
                ProviderErrorCategory.PROVIDER_UNAVAILABLE,
                "Unable to reach Google Gemini API.",
                provider_id="gemini",
            ) from exc

        with self._lock:
            self._active_response = resp
        try:
            if resp.status_code >= 400:
                raise self._normalize_http_error(resp)
            for raw_line in resp.iter_lines(decode_unicode=True):
                if not raw_line:
                    continue
                line = raw_line.strip()
                if not line.startswith("data:"):
                    continue
                payload_str = line[5:].strip()
                if payload_str == "[DONE]":
                    break
                chunk = json.loads(payload_str)
                text = self._extract_text(chunk)
                if text:
                    yield text
        finally:
            with self._lock:
                if self._active_response is resp:
                    self._active_response = None
            try:
                resp.close()
            except Exception:
                pass
