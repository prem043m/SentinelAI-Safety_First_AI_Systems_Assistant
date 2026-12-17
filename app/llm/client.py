"""Ollama LLM client with detailed HTTP and generation latency metrics.

Handles communication with the Ollama REST API, recording connection setup,
waiting/response headers latency, reading content data stream, and JSON parsing.
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any, Iterator
import requests

from app.config.settings import MODEL_NAME, OLLAMA_URL, REQUEST_TIMEOUT
from app.core.logger import RequestLogger
from app.core.timing import record_timing, record_metadata
from app.llm.providers import LLMProviderAdapter, LLMProviderError, ProviderErrorCategory, classify_model_capability
from app.llm.registry import get_default_provider_registry
from app.llm.service import LLMService

logger = RequestLogger("SentinelAI.LLMClient")


class LLMClient(LLMService):
    """Application-facing LLMService supporting runtime multi-provider switching.

    Defaults to local Ollama; can switch at runtime to any registered
    ``LLMProviderAdapter`` (e.g. Ollama or Google Gemini) without modifying
    planners, controllers, or tools.
    """

    def __init__(self, adapter: LLMProviderAdapter | None = None) -> None:
        self._lock = threading.Lock()
        self._active_response: requests.Response | None = None
        self._adapter: LLMProviderAdapter | None = adapter

    @property
    def active_provider_id(self) -> str:
        return self._adapter.provider_id if self._adapter is not None else "ollama"

    @property
    def active_provider_name(self) -> str:
        return self._adapter.info().display_name if self._adapter is not None else "Ollama"

    @property
    def active_classification(self) -> str:
        return self._adapter.info().classification if self._adapter is not None else "Local"

    @property
    def active_model(self) -> str:
        return self._adapter.active_model if self._adapter is not None else MODEL_NAME

    def switch_provider(
        self,
        provider_id: str,
        model_id: str,
        *,
        validate: bool = True,
        **kwargs: Any,
    ) -> LLMProviderAdapter:
        """Validate and atomically switch the active provider adapter.

        If validation fails, the previous working adapter is preserved.
        """
        registry = get_default_provider_registry()
        candidate = registry.create(provider_id, model=model_id, **kwargs)
        configured, setup_msg = candidate.is_configured()
        if not configured:
            raise LLMProviderError(
                ProviderErrorCategory.MISSING_CREDENTIALS,
                setup_msg or f"Provider '{provider_id}' is missing required configuration.",
                provider_id=provider_id,
            )

        candidate.ensure_text_generation_capable(model_id)

        if validate:
            status = candidate.validate_connection()
            if not status.get("connected", False):
                raise LLMProviderError(
                    ProviderErrorCategory.PROVIDER_UNAVAILABLE,
                    str(status.get("error") or f"Provider '{provider_id}' is unavailable."),
                    provider_id=provider_id,
                )
            if model_id and not status.get("model_installed", True):
                raise LLMProviderError(
                    ProviderErrorCategory.MODEL_UNAVAILABLE,
                    f"Model '{model_id}' is not available on provider '{provider_id}'.",
                    provider_id=provider_id,
                )
            if model_id:
                meta_map = status.get("model_metadata") or {}
                meta = meta_map.get(model_id) if isinstance(meta_map, dict) else None
                if meta is not None and not meta.supports_text_generation:
                    raise LLMProviderError(
                        ProviderErrorCategory.UNSUPPORTED_OPERATION,
                        f"Model '{model_id}' ({meta.capability_category.value}) does not support text generation.",
                        provider_id=provider_id,
                    )

        with self._lock:
            self._adapter = candidate
        logger.info("Switched active LLM provider to '%s' (model='%s').", provider_id, model_id)
        return candidate

    def ensure_text_generation_capable(self, model_id: str | None = None) -> None:
        """Fail closed if active/requested model is not verified for text generation."""
        if self._adapter is not None:
            self._adapter.ensure_text_generation_capable(model_id or self._adapter.active_model)
            return
        target = (model_id or MODEL_NAME or "").strip()
        if target:
            cat, ok = classify_model_capability(target)
            if not ok:
                raise LLMProviderError(
                    ProviderErrorCategory.UNSUPPORTED_OPERATION,
                    f"Model '{target}' ({cat.value}) is not compatible with text generation.",
                    provider_id="ollama",
                )

    def abort(self) -> None:
        """Immediately abort any active in-flight HTTP request."""
        if self._adapter is not None:
            self._adapter.abort()
            return
        with self._lock:
            if self._active_response is not None:
                logger.info("Aborting in-flight Ollama HTTP connection immediately...")
                try:
                    self._active_response.close()
                    if hasattr(self._active_response, "raw") and self._active_response.raw:
                        self._active_response.raw.close()
                except Exception as exc:
                    logger.debug("Error while closing aborted response: %s", exc)
                self._active_response = None

    def generate(self, prompt: str) -> str:
        """Send *prompt* to the active LLM provider and return the response text."""
        if self._adapter is not None:
            return self._adapter.generate(prompt)
        url = f"{OLLAMA_URL}/api/generate"

        payload = {
            "model": MODEL_NAME,
            "prompt": prompt,
            "stream": False,
        }

        logger.info("Sending prompt to Ollama model '%s' (%d chars)...", MODEL_NAME, len(prompt))

        start_post = time.perf_counter()

        # Measure headers/waiting vs stream content reading
        response = requests.post(
            url, json=payload, timeout=REQUEST_TIMEOUT, stream=True
        )
        with self._lock:
            self._active_response = response

        try:
            headers_received = time.perf_counter()
            response.raise_for_status()
            content = response.content
            stream_completed = time.perf_counter()
        finally:
            with self._lock:
                if self._active_response is response:
                    self._active_response = None
            try:
                response.close()
            except Exception:
                pass

        data = json.loads(content)
        json_parsed = time.perf_counter()

        # Calculate metrics
        post_time_ms = (headers_received - start_post) * 1000.0
        stream_time_ms = (stream_completed - headers_received) * 1000.0
        json_time_ms = (json_parsed - stream_completed) * 1000.0
        total_time_ms = (json_parsed - start_post) * 1000.0

        # Extract Ollama native metrics
        total_duration_ns = data.get("total_duration")
        load_duration_ns = data.get("load_duration")
        prompt_eval_count = data.get("prompt_eval_count")
        eval_count = data.get("eval_count")
        eval_duration_ns = data.get("eval_duration")

        total_duration_ms = total_duration_ns / 1_000_000.0 if total_duration_ns is not None else None
        load_duration_ms = load_duration_ns / 1_000_000.0 if load_duration_ns is not None else None
        eval_duration_ms = eval_duration_ns / 1_000_000.0 if eval_duration_ns is not None else None

        tokens_sec = None
        if eval_count is not None and eval_duration_ns:
            tokens_sec = eval_count / (eval_duration_ns / 1_000_000_000.0)

        record_metadata("model_name", MODEL_NAME)
        record_metadata("input_tokens", prompt_eval_count if prompt_eval_count is not None else "N/A")
        record_metadata("output_tokens", eval_count if eval_count is not None else "N/A")
        record_metadata("tokens_per_second", tokens_sec if tokens_sec is not None else "N/A")
        record_metadata("load_duration_ms", load_duration_ms if load_duration_ms is not None else "N/A")
        record_metadata("generation_duration_ms", eval_duration_ms if eval_duration_ms is not None else "N/A")
        record_metadata("ollama_total_duration_ms", total_duration_ms if total_duration_ms is not None else "N/A")

        # Record timing metrics
        record_timing("llm_post_waiting", post_time_ms)
        record_timing("llm_stream_reading", stream_time_ms)
        record_timing("llm_json_parsing", json_time_ms)
        record_timing("llm_request", total_time_ms)

        logger.info(
            "Ollama Request Timing: POST/Headers=%.1f ms, Streaming/Read=%.1f ms, JSON=%.1f ms, Total=%.1f ms",
            post_time_ms,
            stream_time_ms,
            json_time_ms,
            total_time_ms,
        )

        return data["response"]

    def generate_stream(self, prompt: str) -> Iterator[str]:
        """Send *prompt* to Ollama and yield response tokens as they arrive.

        Uses Ollama's native streaming API (``"stream": True``).
        Records first-token latency and aggregate token throughput on completion.

        Args:
            prompt: The fully-constructed prompt string.

        Yields:
            Response text chunks (tokens) as they arrive from Ollama.

        Raises:
            requests.exceptions.ConnectionError: Ollama is unreachable.
            requests.exceptions.Timeout: Request exceeded the timeout.
            requests.exceptions.HTTPError: Non-2xx status code.
        """
        if self._adapter is not None:
            yield from self._adapter.generate_stream(prompt)
            return
        url = f"{OLLAMA_URL}/api/generate"
        payload = {
            "model": MODEL_NAME,
            "prompt": prompt,
            "stream": True,
        }

        logger.info(
            "Sending streaming prompt to Ollama model '%s' (%d chars)...",
            MODEL_NAME,
            len(prompt),
        )

        start = time.perf_counter()
        first_token_time: float | None = None
        total_tokens = 0
        total_eval_duration_ns: int | None = None
        load_duration_ns: int | None = None
        # Initialised up-front: a stream that ends without a "done" chunk must not
        # raise UnboundLocalError after tokens were already produced.
        prompt_eval_count: int | None = None
        eval_count: int | None = None

        response = requests.post(url, json=payload, timeout=REQUEST_TIMEOUT, stream=True)
        with self._lock:
            self._active_response = response

        try:
            response.raise_for_status()

            for raw_line in response.iter_lines():
                if not raw_line:
                    continue
                try:
                    chunk = json.loads(raw_line)
                except json.JSONDecodeError:
                    continue

                token = chunk.get("response", "")
                if token:
                    if first_token_time is None:
                        first_token_time = time.perf_counter()
                        first_token_ms = (first_token_time - start) * 1000.0
                        record_timing("llm_first_token", first_token_ms)
                        logger.info("First token received in %.1f ms", first_token_ms)
                    total_tokens += 1
                    yield token

                if chunk.get("done"):
                    total_eval_duration_ns = chunk.get("eval_duration")
                    load_duration_ns = chunk.get("load_duration")
                    prompt_eval_count = chunk.get("prompt_eval_count")
                    eval_count = chunk.get("eval_count")
                    break
        finally:
            with self._lock:
                if self._active_response is response:
                    self._active_response = None
            try:
                response.close()
            except Exception:
                pass

        total_ms = (time.perf_counter() - start) * 1000.0
        record_timing("llm_request", total_ms)

        load_duration_ms = load_duration_ns / 1_000_000.0 if load_duration_ns is not None else None
        eval_duration_ms = total_eval_duration_ns / 1_000_000.0 if total_eval_duration_ns is not None else None

        tokens_sec = None
        if total_eval_duration_ns and eval_count:
            tokens_sec = eval_count / (total_eval_duration_ns / 1_000_000_000.0)

        record_metadata("model_name", MODEL_NAME)
        record_metadata("input_tokens", prompt_eval_count if prompt_eval_count is not None else "N/A")
        record_metadata("output_tokens", eval_count if eval_count is not None else "N/A")
        record_metadata("tokens_per_second", tokens_sec if tokens_sec is not None else "N/A")
        record_metadata("load_duration_ms", load_duration_ms if load_duration_ms is not None else "N/A")
        record_metadata("generation_duration_ms", eval_duration_ms if eval_duration_ms is not None else "N/A")

        logger.info(
            "Streaming complete: tokens=%s, tokens/sec=%.1f, total=%.1f ms",
            eval_count or total_tokens,
            tokens_sec or 0.0,
            total_ms,
        )

    def warm_up(self) -> dict[str, Any]:
        """Check connection to the active LLM provider and trigger model warming."""
        if self._adapter is not None:
            return self._adapter.warm_up()
        url_tags = f"{OLLAMA_URL}/api/tags"
        url_show = f"{OLLAMA_URL}/api/show"
        url_generate = f"{OLLAMA_URL}/api/generate"

        status = {
            "connected": False,
            "model_installed": False,
            "warm": False,
            "details": {}
        }

        # 1. Check connection and list models
        try:
            res_tags = requests.get(url_tags, timeout=5)
            if res_tags.status_code == 200:
                status["connected"] = True
                models = [m["name"] for m in res_tags.json().get("models", [])]
                model_base = MODEL_NAME.split(":")[0]
                if MODEL_NAME in models or any(model_base in m for m in models):
                    status["model_installed"] = True
                else:
                    logger.warning("Ollama model '%s' is not installed.", MODEL_NAME)
            else:
                logger.warning("Ollama tags API returned status code %d.", res_tags.status_code)
        except requests.exceptions.ConnectionError as e:
            logger.error("Ollama server is unreachable (connection refused/failed). Details: %s", e)
            return status
        except requests.exceptions.Timeout as e:
            logger.error("Ollama tags API request timed out. Details: %s", e)
            return status
        except Exception as e:
            logger.error("Error connecting to Ollama: %s", e)
            return status

        # 2. Get model details
        if status["model_installed"]:
            try:
                res_show = requests.post(url_show, json={"name": MODEL_NAME}, timeout=5)
                if res_show.status_code == 200:
                    status["details"] = res_show.json()
                else:
                    logger.warning("Ollama show API returned status code %d for model '%s'.", res_show.status_code, MODEL_NAME)
            except Exception as e:
                logger.warning("Failed to retrieve model details from Ollama: %s", e)

        # 3. Warm/load the model
        if status["model_installed"]:
            logger.info("Warming up Ollama model '%s' (this may take a few seconds)...", MODEL_NAME)
            start_time = time.perf_counter()
            try:
                res_gen = requests.post(
                    url_generate,
                    json={"model": MODEL_NAME, "prompt": "", "keep_alive": "10m"},
                    timeout=REQUEST_TIMEOUT
                )
                elapsed = time.perf_counter() - start_time
                if res_gen.status_code == 200:
                    status["warm"] = True
                    logger.info("Ollama model '%s' warmed successfully in %.2f seconds.", MODEL_NAME, elapsed)
                else:
                    logger.error("Ollama model warming failed with status code %d.", res_gen.status_code)
            except requests.exceptions.Timeout as e:
                logger.error("Ollama model warming request timed out after %d seconds.", REQUEST_TIMEOUT)
            except Exception as e:
                logger.error("Ollama model warming failed with exception: %s", e)

        return status