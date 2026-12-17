"""Comprehensive tests for multi-provider LLM architecture, .env config, adapters, and GUI switching."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests

from app.config.env import (
    load_environment,
    mask_secret,
    redact_secrets,
)
from app.gui.adapters import AdapterMode
from app.gui.controllers.gui_controller import GuiController
from app.gui.shell.main_window import ShellMainWindow
from app.gui.state import AppState, ViewMode
from app.llm.client import LLMClient
from app.llm.gemini_adapter import GEMINI_PROVIDER_INFO, GeminiProviderAdapter
from app.llm.ollama_adapter import OLLAMA_PROVIDER_INFO, OllamaProviderAdapter
from app.llm.providers import LLMProviderError, ProviderErrorCategory, ProviderInfo
from app.llm.registry import LLMProviderRegistry, get_default_provider_registry
from app.planner.llm_planner import LLMPlanner


def test_provider_registry_register_lookup_duplicate_and_unknown() -> None:
    reg = LLMProviderRegistry()
    info = ProviderInfo(provider_id="custom", display_name="Custom", classification="Local")
    reg.register(info, lambda **kw: OllamaProviderAdapter(**kw))

    assert reg.get_info("custom") == info
    assert len(reg.list_providers()) == 1

    with pytest.raises(ValueError, match="already registered"):
        reg.register(info, lambda **kw: OllamaProviderAdapter(**kw))

    with pytest.raises(LLMProviderError) as exc_info:
        reg.create("unknown_provider")
    assert exc_info.value.category == ProviderErrorCategory.UNSUPPORTED_OPERATION

    default_reg = get_default_provider_registry()
    ids = {p.provider_id for p in default_reg.list_providers()}
    assert ids == {"ollama", "gemini"}


def test_env_loading_redaction_and_gitignore(tmp_path: Path, monkeypatch) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "SENTINELAI_LLM_PROVIDER=gemini\n"
        "GEMINI_API_KEY=secret-test-key-98765\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("SENTINELAI_LLM_PROVIDER", raising=False)

    loaded = load_environment(env_file, override=True)
    assert loaded["SENTINELAI_LLM_PROVIDER"] == "gemini"
    assert mask_secret("secret-test-key-98765") == "se***65"
    assert "secret-test-key-98765" not in redact_secrets("Error with secret-test-key-98765 in trace")

    root = Path(__file__).resolve().parents[1]
    assert (root / ".env.example").exists()
    gitignore = (root / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in gitignore
    assert ".env.*" in gitignore
    assert "!.env.example" in gitignore


def test_ollama_adapter_discovery_errors_and_streaming() -> None:
    adapter = OllamaProviderAdapter(model="llama3.2:1b", base_url="http://localhost:11434")

    mock_tags = MagicMock()
    mock_tags.status_code = 200
    mock_tags.json.return_value = {
        "models": [
            {"name": "llama3.2:1b", "details": {"family": "llama"}},
            {"name": "qwen2.5:3b", "details": {"family": "qwen2"}},
        ]
    }
    with patch("app.llm.ollama_adapter.requests.get", return_value=mock_tags):
        models = adapter.list_models()
    assert [m.model_id for m in models] == ["llama3.2:1b", "qwen2.5:3b"]

    # Empty model list
    mock_empty = MagicMock()
    mock_empty.status_code = 200
    mock_empty.json.return_value = {"models": []}
    with patch("app.llm.ollama_adapter.requests.get", return_value=mock_empty):
        assert adapter.list_models() == []

    # Unreachable
    with patch("app.llm.ollama_adapter.requests.get", side_effect=requests.ConnectionError("refused")):
        with pytest.raises(LLMProviderError) as exc_info:
            adapter.list_models()
        assert exc_info.value.category == ProviderErrorCategory.PROVIDER_UNAVAILABLE

    # Missing model (404)
    mock_404_resp = MagicMock()
    mock_404_resp.status_code = 404
    http_err = requests.exceptions.HTTPError(response=mock_404_resp)
    mock_post_resp = MagicMock()
    mock_post_resp.raise_for_status.side_effect = http_err
    with patch("app.llm.ollama_adapter.requests.post", return_value=mock_post_resp):
        with pytest.raises(LLMProviderError) as exc_info:
            adapter.generate("hello")
        assert exc_info.value.category == ProviderErrorCategory.MODEL_UNAVAILABLE

    # Streaming
    stream_resp = MagicMock()
    stream_resp.raise_for_status.return_value = None
    stream_resp.iter_lines.return_value = [
        json.dumps({"response": "Hello ", "done": False}),
        json.dumps({"response": "world", "done": True}),
    ]
    with patch("app.llm.ollama_adapter.requests.post", return_value=stream_resp):
        assert "".join(adapter.generate_stream("hi")) == "Hello world"


def test_gemini_adapter_discovery_errors_generation_and_streaming() -> None:
    # Missing key
    no_key = GeminiProviderAdapter(model="gemini-2.5-flash", api_key="")
    ok, msg = no_key.is_configured()
    assert not ok and "GEMINI_API_KEY" in (msg or "")
    with pytest.raises(LLMProviderError) as exc_info:
        no_key.list_models()
    assert exc_info.value.category == ProviderErrorCategory.MISSING_CREDENTIALS

    adapter = GeminiProviderAdapter(model="gemini-2.5-flash", api_key="fake-secret-key-xyz")

    # Model discovery (filters to generateContent)
    models_resp = MagicMock()
    models_resp.status_code = 200
    models_resp.json.return_value = {
        "models": [
            {
                "name": "models/gemini-2.5-flash",
                "displayName": "Gemini 2.5 Flash",
                "inputTokenLimit": 1048576,
                "supportedGenerationMethods": ["generateContent"],
            },
            {
                "name": "models/embedding-001",
                "displayName": "Embedding",
                "supportedGenerationMethods": ["embedContent"],
            },
        ]
    }
    with patch("app.llm.gemini_adapter.requests.get", return_value=models_resp):
        discovered = adapter.list_models()
    assert [m.model_id for m in discovered] == ["gemini-2.5-flash"]
    assert discovered[0].context_window == 1048576

    # Invalid key (403) — secret redacted
    bad_key_resp = MagicMock()
    bad_key_resp.status_code = 403
    bad_key_resp.json.return_value = {"error": {"message": "Invalid key fake-secret-key-xyz"}}
    with patch("app.llm.gemini_adapter.requests.get", return_value=bad_key_resp):
        with pytest.raises(LLMProviderError) as exc_info:
            adapter.list_models()
        assert exc_info.value.category == ProviderErrorCategory.INVALID_CREDENTIALS
        assert "fake-secret-key-xyz" not in exc_info.value.message

    # Rate limit (429)
    rl_resp = MagicMock()
    rl_resp.status_code = 429
    rl_resp.json.return_value = {"error": {"message": "Quota exceeded"}}
    with patch("app.llm.gemini_adapter.requests.post", return_value=rl_resp):
        with pytest.raises(LLMProviderError) as exc_info:
            adapter.generate("hi")
        assert exc_info.value.category == ProviderErrorCategory.QUOTA_EXCEEDED

    # Timeout
    with patch("app.llm.gemini_adapter.requests.post", side_effect=requests.Timeout("timed out")):
        with pytest.raises(LLMProviderError) as exc_info:
            adapter.generate("hi")
        assert exc_info.value.category == ProviderErrorCategory.NETWORK_TIMEOUT

    # Successful generation
    ok_resp = MagicMock()
    ok_resp.status_code = 200
    ok_resp.json.return_value = {
        "candidates": [{"content": {"parts": [{"text": "Gemini reply"}]}}]
    }
    with patch("app.llm.gemini_adapter.requests.post", return_value=ok_resp):
        assert adapter.generate("hi") == "Gemini reply"

    # Streaming SSE
    sse_resp = MagicMock()
    sse_resp.status_code = 200
    sse_resp.iter_lines.return_value = [
        "data: " + json.dumps({"candidates": [{"content": {"parts": [{"text": "Part 1 "}]}}]}),
        "data: " + json.dumps({"candidates": [{"content": {"parts": [{"text": "Part 2"}]}}]}),
        "data: [DONE]",
    ]
    with patch("app.llm.gemini_adapter.requests.post", return_value=sse_resp):
        assert "".join(adapter.generate_stream("hi")) == "Part 1 Part 2"


def test_runtime_provider_switching_preserves_on_failure_and_works_with_planner() -> None:
    llm = LLMClient()
    assert llm.active_provider_id == "ollama"

    # Switch to mocked Gemini
    gemini_ok = {"connected": True, "model_installed": True, "models": ["gemini-2.5-flash"]}
    with patch.object(GeminiProviderAdapter, "validate_connection", return_value=gemini_ok):
        llm.switch_provider("gemini", "gemini-2.5-flash", api_key="test-key")
    assert llm.active_provider_id == "gemini"
    assert llm.active_model == "gemini-2.5-flash"

    # LLMPlanner delegates seamlessly through LLMClient
    from app.planner.prompt_builder import DefaultPromptBuilder
    from app.planner.response_parser import JSONPlanResponseParser

    planner = LLMPlanner(
        llm=llm,
        prompt_builder=DefaultPromptBuilder(),
        response_parser=JSONPlanResponseParser(),
    )
    with patch.object(GeminiProviderAdapter, "generate", return_value='{"intent":"chat","tool":"llm","parameters":{}}'):
        plan = planner.create_plan("hello")
        assert plan.intent == "chat"

    # Failed switch preserves previous working Gemini adapter
    with pytest.raises(LLMProviderError):
        llm.switch_provider("gemini", "bad-model", api_key="")
    assert llm.active_provider_id == "gemini"
    assert llm.active_model == "gemini-2.5-flash"

    # Switch back to Ollama
    ollama_ok = {"connected": True, "model_installed": True, "models": ["llama3.2:1b"]}
    with patch.object(OllamaProviderAdapter, "validate_connection", return_value=ollama_ok):
        llm.switch_provider("ollama", "llama3.2:1b")
    assert llm.active_provider_id == "ollama"
    assert llm.active_model == "llama3.2:1b"


def test_gui_settings_models_ui_and_active_request_guard(qapp, tmp_path) -> None:
    from PySide6.QtCore import QSettings

    gc = GuiController()
    gc.set_state(AppState.PROCESSING)
    with pytest.raises(RuntimeError, match="while a request is active"):
        gc.switch_llm("ollama", "llama3.2:1b")
    gc.set_state(AppState.IDLE)

    settings = QSettings(str(tmp_path / "ui.ini"), QSettings.IniFormat)
    win = ShellMainWindow(controller=gc, adapter_mode=AdapterMode.MOCK, warm_up_on_start=False, settings=settings)
    try:
        win.show()
        win.switch_view(ViewMode.SETTINGS)
        qapp.processEvents()
        assert win.settings_view.provider_combo.count() >= 2

        win._on_status_updated(
            {
                "ollama_connected": True,
                "provider_name": "Google Gemini",
                "classification": "Cloud",
                "model_name": "gemini-2.5-flash",
            }
        )
        assert "Google Gemini · gemini-2.5-flash · Cloud" in win.top_bar.local_badge.text()
        assert "Google Gemini · gemini-2.5-flash · Cloud" in win.status_bar.model_label.text()
    finally:
        win.close()
