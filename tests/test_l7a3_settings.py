"""Milestone L7a.3 tests: Settings 6-section UI, Backend Model Classification, and Windows Credential Manager."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QLabel

from app.config.credentials import (
    CredentialStorageError,
    get_credential_backend,
    set_credential_backend,
)
from app.config.env import (
    delete_provider_credential,
    get_credential_status,
    get_provider_credential,
    mask_secret,
    migrate_env_credential_to_store,
    redact_secrets,
    set_provider_credential,
)
from app.context.manager import ContextManager
from app.gui.adapters import AdapterMode
from app.gui.controllers.gui_controller import GuiController
from app.gui.shell.main_window import ShellMainWindow
from app.gui.state import ViewMode
from app.gui.widgets.settings_view import SettingsView
from app.llm.client import LLMClient
from app.llm.providers import (
    LLMProviderError,
    ModelCapabilityCategory,
    ModelMetadata,
    ProviderErrorCategory,
    classify_model_capability,
)
from app.models.plan import Plan
from app.planner.llm_planner import LLMPlanner
from app.tools.chat.tool import ChatTool


def _ensure_qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


class _InMemoryCredBackend:
    def __init__(self, *, supported: bool = True, fail_write: bool = False) -> None:
        self.supported = supported
        self.fail_write = fail_write
        self.store: dict[str, str] = {}

    def is_supported(self) -> bool:
        return self.supported

    def read(self, target_name: str) -> str | None:
        if not self.supported:
            return None
        return self.store.get(target_name)

    def write(self, target_name: str, username: str, secret: str) -> None:
        if not self.supported:
            raise CredentialStorageError("Unsupported platform")
        if self.fail_write:
            raise CredentialStorageError("CredWriteW failed (simulated Win32 error 5)")
        self.store[target_name] = secret

    def delete(self, target_name: str) -> bool:
        if not self.supported:
            raise CredentialStorageError("Unsupported platform")
        return self.store.pop(target_name, None) is not None


# ---------------------------------------------------------------------------
# 1. Model capability classification & backend enforcement
# ---------------------------------------------------------------------------


def test_model_capability_classification_excludes_non_text_models() -> None:
    assert classify_model_capability("llama3.2:1b") == (ModelCapabilityCategory.TEXT_GENERATION, True)
    assert classify_model_capability("qwen2.5:3b", capabilities=["completion"]) == (
        ModelCapabilityCategory.TEXT_GENERATION,
        True,
    )
    assert classify_model_capability("nomic-embed-text:latest", capabilities=["embedding"]) == (
        ModelCapabilityCategory.EMBEDDING,
        False,
    )
    assert classify_model_capability("kokoro-tts:latest") == (ModelCapabilityCategory.TTS, False)
    assert classify_model_capability("piper-en-us") == (ModelCapabilityCategory.TTS, False)
    assert classify_model_capability("whisper-large-v3") == (ModelCapabilityCategory.ASR, False)
    assert classify_model_capability("flux-dev") == (ModelCapabilityCategory.IMAGE_GENERATION, False)
    assert classify_model_capability("mystery-binary-v1") == (ModelCapabilityCategory.UNKNOWN, False)

    # Gemini exclusions
    assert classify_model_capability(
        "gemini-2.5-flash", family="gemini", supported_features=("generateContent",)
    ) == (ModelCapabilityCategory.TEXT_GENERATION, True)
    assert classify_model_capability(
        "gemini-2.5-flash-preview-tts", family="gemini", supported_features=("generateContent",)
    ) == (ModelCapabilityCategory.TTS, False)
    assert classify_model_capability(
        "imagen-3.0-generate-002", family="gemini", supported_features=("generateContent",)
    ) == (ModelCapabilityCategory.IMAGE_GENERATION, False)


def test_llm_client_chat_tool_and_planner_enforce_text_capability() -> None:
    llm = LLMClient()
    initial_model = llm.active_model

    # Direct LLMClient.switch_provider rejects TTS, embedding, and unknown models without substitution
    for bad_model in ("kokoro-tts:latest", "nomic-embed-text", "unknown-custom-model"):
        with pytest.raises(LLMProviderError) as exc_info:
            llm.switch_provider("ollama", bad_model, validate=False)
        assert exc_info.value.category == ProviderErrorCategory.UNSUPPORTED_OPERATION
        assert llm.active_model == initial_model

    # ChatTool fails closed when configured with an incompatible model
    bad_llm = MagicMock()
    bad_llm.ensure_text_generation_capable.side_effect = LLMProviderError(
        ProviderErrorCategory.UNSUPPORTED_OPERATION,
        "Model 'kokoro-tts' (tts) is not compatible with text generation.",
    )
    chat_tool = ChatTool(llm=bad_llm, context_manager=ContextManager())
    res = chat_tool.execute(Plan(intent="chat", tool="llm", parameters={"query": "hello"}))
    assert res.success is False
    assert "not compatible" in res.message.lower()

    # LLMPlanner fails closed when configured with an incompatible model
    mock_prompt_builder = MagicMock()
    mock_prompt_builder.build.return_value = "prompt"
    planner = LLMPlanner(
        llm=bad_llm,
        prompt_builder=mock_prompt_builder,
        response_parser=MagicMock(),
    )
    with pytest.raises(LLMProviderError):
        planner.create_plan("hello")


# ---------------------------------------------------------------------------
# 2. Windows Credential Manager & safe migration policy
# ---------------------------------------------------------------------------


def test_credential_manager_precedence_migration_rollback_and_masking(monkeypatch) -> None:
    prev_backend = get_credential_backend()
    mem = _InMemoryCredBackend(supported=True)
    set_credential_backend(mem)
    try:
        monkeypatch.setenv("GEMINI_API_KEY", "env-secret-123456")
        st_env = get_credential_status("gemini")
        assert st_env["configured"] is True
        assert st_env["source"] == "env"
        assert st_env["in_env"] is True
        assert st_env["in_credential_manager"] is False

        # Explicit migration copies .env value to Credential Manager WITHOUT deleting .env
        assert migrate_env_credential_to_store("gemini") is True
        assert os.environ.get("GEMINI_API_KEY") == "env-secret-123456"

        # Replacement in Credential Manager takes precedence over .env (conflict flagged)
        set_provider_credential("gemini", "vault-secret-999999")
        st_both = get_credential_status("gemini")
        assert st_both["source"] == "credential_manager"
        assert st_both["conflict"] is True
        assert get_provider_credential("gemini") == "vault-secret-999999"

        # Redaction strips both Credential Manager & .env secrets
        redacted = redact_secrets("Error with vault-secret-999999 and env-secret-123456")
        assert "vault-secret-999999" not in redacted
        assert "env-secret-123456" not in redacted
        assert "[REDACTED]" in redacted
        assert "999999" not in mask_secret("vault-secret-999999")

        # Rollback: deleting from Credential Manager falls back cleanly to .env
        assert delete_provider_credential("gemini") is True
        assert get_provider_credential("gemini") == "env-secret-123456"

        # Simulated Windows API failure
        mem.fail_write = True
        with pytest.raises(CredentialStorageError):
            set_provider_credential("gemini", "new-secret")

        # Unsupported / non-Windows fallback
        set_credential_backend(_InMemoryCredBackend(supported=False))
        st_unsup = get_credential_status("gemini")
        assert st_unsup["credential_manager_supported"] is False
    finally:
        set_credential_backend(prev_backend)


# ---------------------------------------------------------------------------
# 3. Settings 6-section UI, filtering, appearance, performance & diagnostics
# ---------------------------------------------------------------------------


def test_settings_six_sections_filtering_credentials_and_persistence(qapp, tmp_path: Path) -> None:
    _ensure_qapp()
    prev_backend = get_credential_backend()
    mem = _InMemoryCredBackend(supported=True)
    set_credential_backend(mem)
    try:
        qs = QSettings(str(tmp_path / "settings.ini"), QSettings.IniFormat)
        ctrl = MagicMock()
        ctrl.get_sandbox_roots.return_value = []
        ctrl.get_llm_providers.return_value = []
        ctrl.get_active_llm_info.return_value = {
            "provider_id": "ollama",
            "provider_name": "Ollama",
            "classification": "Local",
            "model_name": "llama3.2:1b",
            "credential_configured": True,
        }
        ctrl.discover_models.return_value = [
            ModelMetadata(
                model_id="llama3.2:1b",
                display_name="llama3.2:1b",
                provider_id="ollama",
                capability_category=ModelCapabilityCategory.TEXT_GENERATION,
                supports_text_generation=True,
            ),
            ModelMetadata(
                model_id="kokoro-tts:latest",
                display_name="kokoro-tts:latest",
                provider_id="ollama",
                capability_category=ModelCapabilityCategory.TTS,
                supports_text_generation=False,
            ),
            ModelMetadata(
                model_id="nomic-embed-text",
                display_name="nomic-embed-text",
                provider_id="ollama",
                capability_category=ModelCapabilityCategory.EMBEDDING,
                supports_text_generation=False,
            ),
        ]
        ctrl.get_credential_status.side_effect = lambda pid: get_credential_status(pid)
        ctrl.save_provider_credential.side_effect = lambda pid, s: set_provider_credential(pid, s)
        ctrl.get_performance_snapshot.return_value = {
            "provider_name": "Ollama",
            "model_name": "llama3.2:1b",
            "ram_usage": "7.0 / 8.0 GB (87%)",
            "cpu_cores": "8 logical cores",
            "gpu_usage": "Unavailable",
            "token_throughput": "Unavailable",
        }
        ctrl.get_diagnostics_snapshot.return_value = {
            "app_version": "0.2.0",
            "python_version": "3.13.3",
            "os_platform": "Windows 11",
            "provider": "Ollama (ollama)",
            "model": "llama3.2:1b",
            "provider_ready": True,
            "sandbox_roots_count": 0,
            "data_dir": str(tmp_path),
            "last_error": "None",
        }

        sv = SettingsView(controller=ctrl, settings=qs)
        assert sv.section_stack.count() == 6

        # General & Appearance persistence
        sv.landing_page_combo.setCurrentText("Home")
        sv.density_combo.setCurrentText("Compact")
        assert qs.value("app/default_landing_page") == "Home"
        assert qs.value("appearance/density") == "Compact"

        # Planned Light/System themes are disabled (not fake toggles)
        assert sv.theme_combo.model().item(1).isEnabled() is False
        assert sv.theme_combo.model().item(2).isEnabled() is False

        # Models & Providers excludes TTS & embedding models from model_combo
        sv.switch_section("Models & Providers")
        model_ids = [sv.model_combo.itemData(i) for i in range(sv.model_combo.count())]
        assert model_ids == ["llama3.2:1b"]
        assert "Excluded 2 non-text model(s)" in sv.excluded_models_lbl.text()

        # Privacy & Security: save masked credential (input cleared, secret never shown)
        sv.switch_section("Privacy & Security")
        sv.cred_input.setText("secret-vault-key-abc")
        sv.save_cred_btn.click()
        assert sv.cred_input.text() == ""
        assert "secret-vault-key-abc" not in sv.cred_status_lbl.text()
        assert "Windows Credential Manager" in sv.cred_status_lbl.text()

        # Performance & Diagnostics
        sv.switch_section("Performance")
        assert "7.0 / 8.0 GB" in sv._perf_labels["ram_usage"].text()
        sv.switch_section("Diagnostics")
        assert "0.2.0" in sv._diag_labels["app_version"].text()

        # Restart restoration in a new SettingsView instance
        sv2 = SettingsView(controller=ctrl, settings=qs)
        assert sv2.landing_page_combo.currentText() == "Home"
        assert sv2.density_combo.currentText() == "Compact"
    finally:
        set_credential_backend(prev_backend)
