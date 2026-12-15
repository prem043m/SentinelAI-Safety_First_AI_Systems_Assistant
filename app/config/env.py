"""Centralized environment configuration, provider credential mapping, and secret redaction."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Any, Iterable

from app.config.credentials import (
    CredentialStorageError,
    build_target_name,
    get_credential_backend,
)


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
    """Resolve provider credential: Windows Credential Manager -> env / .env."""
    pid = (provider_id or "").strip().lower()
    spec = PROVIDER_ENV_SPECS.get(pid)
    if spec is None or not spec.credential_env:
        return ""
    backend = get_credential_backend()
    if backend.is_supported():
        try:
            stored = backend.read(build_target_name(pid, spec.credential_env))
            if stored:
                return stored.strip()
        except CredentialStorageError:
            pass
    return os.environ.get(spec.credential_env, "").strip()


def get_credential_status(provider_id: str) -> dict[str, Any]:
    """Return non-secret credential status & source metadata for *provider_id*."""
    pid = (provider_id or "").strip().lower()
    spec = PROVIDER_ENV_SPECS.get(pid)
    if spec is None or not spec.credential_env:
        return {
            "provider_id": pid,
            "requires_credential": False,
            "configured": True,
            "source": "none_required",
            "in_credential_manager": False,
            "in_env": False,
            "conflict": False,
            "credential_manager_supported": get_credential_backend().is_supported(),
            "env_var": None,
        }

    env_val = os.environ.get(spec.credential_env, "").strip()
    in_env = bool(env_val)
    backend = get_credential_backend()
    supported = backend.is_supported()
    in_wcm = False
    wcm_error: str | None = None
    if supported:
        try:
            wcm_val = backend.read(build_target_name(pid, spec.credential_env))
            in_wcm = bool(wcm_val and wcm_val.strip())
        except CredentialStorageError as exc:
            wcm_error = str(exc)

    source = "credential_manager" if in_wcm else ("env" if in_env else "none")
    return {
        "provider_id": pid,
        "requires_credential": True,
        "configured": in_wcm or in_env,
        "source": source,
        "in_credential_manager": in_wcm,
        "in_env": in_env,
        "conflict": in_wcm and in_env,
        "credential_manager_supported": supported,
        "env_var": spec.credential_env,
        "error": wcm_error,
    }


def set_provider_credential(provider_id: str, secret: str) -> None:
    """Store *secret* in Windows Credential Manager without modifying .env."""
    pid = (provider_id or "").strip().lower()
    spec = PROVIDER_ENV_SPECS.get(pid)
    if spec is None or not spec.credential_env:
        raise ValueError(f"Provider '{provider_id}' does not use an API credential.")
    clean = (secret or "").strip()
    if not clean:
        raise ValueError("Credential value cannot be empty.")
    backend = get_credential_backend()
    backend.write(build_target_name(pid, spec.credential_env), pid, clean)


def delete_provider_credential(provider_id: str) -> bool:
    """Delete *provider_id* credential from Windows Credential Manager (preserves .env)."""
    pid = (provider_id or "").strip().lower()
    spec = PROVIDER_ENV_SPECS.get(pid)
    if spec is None or not spec.credential_env:
        return False
    backend = get_credential_backend()
    return backend.delete(build_target_name(pid, spec.credential_env))


def migrate_env_credential_to_store(provider_id: str) -> bool:
    """Explicitly copy .env/environment credential to Windows Credential Manager without deleting .env."""
    pid = (provider_id or "").strip().lower()
    spec = PROVIDER_ENV_SPECS.get(pid)
    if spec is None or not spec.credential_env:
        return False
    env_val = os.environ.get(spec.credential_env, "").strip()
    if not env_val:
        raise ValueError(f"{spec.credential_env} is not set in .env or environment.")
    set_provider_credential(pid, env_val)
    return True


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
    backend = get_credential_backend()
    for pid, spec in PROVIDER_ENV_SPECS.items():
        if spec.credential_env:
            val = os.environ.get(spec.credential_env, "").strip()
            if val:
                candidates.append(val)
            if backend.is_supported():
                try:
                    wcm_val = backend.read(build_target_name(pid, spec.credential_env))
                    if wcm_val and wcm_val.strip():
                        candidates.append(wcm_val.strip())
                except CredentialStorageError:
                    pass
    for sec in extra_secrets:
        if sec and sec.strip():
            candidates.append(sec.strip())
    for secret in candidates:
        if secret in result:
            result = result.replace(secret, "[REDACTED]")
    return result
