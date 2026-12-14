"""Centralized environment configuration, provider credential mapping, and secret redaction."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Iterable


@dataclass(frozen=True, slots=True)
class ProviderEnvSpec:
    """Declares environment variable names for a provider."""

    provider_id: str
    credential_env: str | None = None
    connection_env: str | None = None


PROVIDER_ENV_SPECS: dict[str, ProviderEnvSpec] = {
    "ollama": ProviderEnvSpec(provider_id="ollama", credential_env=None, connection_env="OLLAMA_BASE_URL"),
    "gemini": ProviderEnvSpec(provider_id="gemini", credential_env="GEMINI_API_KEY", connection_env=None),
}

DEFAULT_PROVIDER_ID = "ollama"
DEFAULT_OLLAMA_URL = "http://localhost:11434"
DEFAULT_OLLAMA_MODEL = "llama3.2:1b"


def default_env_path() -> Path:
    """Return repository root .env path."""
    return Path(__file__).resolve().parents[2] / ".env"


def load_environment(env_path: Path | None = None, *, override: bool = False) -> dict[str, str]:
    """Load key=value pairs from .env into os.environ safely without external dependencies."""
    target = env_path or default_env_path()
    loaded: dict[str, str] = {}
    if not target.exists() or not target.is_file():
        return loaded

    for raw_line in target.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and ((value[0] == value[-1] == '"') or (value[0] == value[-1] == "'")):
            value = value[1:-1]
        if not key:
            continue
        loaded[key] = value
        if override or key not in os.environ:
            os.environ[key] = value
    return loaded


def get_active_provider_id() -> str:
    return os.environ.get("SENTINELAI_LLM_PROVIDER", DEFAULT_PROVIDER_ID).strip().lower() or DEFAULT_PROVIDER_ID


def get_active_model_name() -> str:
    return os.environ.get("SENTINELAI_LLM_MODEL", DEFAULT_OLLAMA_MODEL).strip() or DEFAULT_OLLAMA_MODEL


def get_ollama_base_url() -> str:
    return os.environ.get("OLLAMA_BASE_URL", DEFAULT_OLLAMA_URL).strip().rstrip("/") or DEFAULT_OLLAMA_URL


def get_provider_credential(provider_id: str) -> str:
    spec = PROVIDER_ENV_SPECS.get((provider_id or "").strip().lower())
    if spec is None or not spec.credential_env:
        return ""
    return os.environ.get(spec.credential_env, "").strip()


def is_provider_credential_configured(provider_id: str) -> bool:
    spec = PROVIDER_ENV_SPECS.get((provider_id or "").strip().lower())
    if spec is None or not spec.credential_env:
        return True
    return bool(get_provider_credential(provider_id))


def mask_secret(secret: str) -> str:
    """Return a masked representation that never reveals the secret."""
    clean = (secret or "").strip()
    if not clean:
        return "<not set>"
    if len(clean) <= 6:
        return "***"
    return f"{clean[:2]}***{clean[-2:]}"


def redact_secrets(text: str, extra_secrets: Iterable[str] = ()) -> str:
    """Remove any configured provider credentials from *text* before logging or UI display."""
    result = text or ""
    candidates: list[str] = []
    for spec in PROVIDER_ENV_SPECS.values():
        if spec.credential_env:
            val = os.environ.get(spec.credential_env, "").strip()
            if val:
                candidates.append(val)
    for sec in extra_secrets:
        if sec and sec.strip():
            candidates.append(sec.strip())
    for secret in candidates:
        if secret in result:
            result = result.replace(secret, "[REDACTED]")
    return result
