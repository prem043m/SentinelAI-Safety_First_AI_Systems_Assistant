"""Centralized API connection configuration for SentinelAI frontend services."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import os
from urllib.parse import urlparse


class ApiConnectionMode(str, Enum):
    """Explicit backend connection mode (never silently falls back to DEMO)."""

    LOCAL = "LOCAL"
    HTTP = "HTTP"
    DEMO = "DEMO"


@dataclass(frozen=True, slots=True)
class ApiConfig:
    """Typed configuration for local, HTTP REST, and streaming backend connections."""

    mode: ApiConnectionMode = ApiConnectionMode.LOCAL
    base_url: str = "http://127.0.0.1:8000"
    api_prefix: str = "/api/v1"
    timeout_seconds: float = 30.0
    max_safe_retries: int = 2
    retry_backoff_seconds: float = 0.4
    stream_reconnect_attempts: int = 3

    def __post_init__(self) -> None:
        parsed = urlparse(self.base_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError(f"Invalid API base_url: {self.base_url!r}")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be > 0")
        if self.max_safe_retries < 0:
            raise ValueError("max_safe_retries must be >= 0")

    def endpoint(self, path: str) -> str:
        """Build full versioned endpoint URL (e.g. '/health' -> 'http://127.0.0.1:8000/api/v1/health')."""
        base = self.base_url.rstrip("/")
        prefix = "/" + self.api_prefix.strip("/")
        rel = "/" + path.lstrip("/")
        if rel.startswith(prefix + "/") or rel == prefix:
            return f"{base}{rel}"
        return f"{base}{prefix}{rel}"

    @classmethod
    def from_env(cls, *, mode: ApiConnectionMode | None = None) -> "ApiConfig":
        """Load configuration from environment variables with safe defaults."""
        env_mode = os.environ.get("SENTINELAI_CONNECTION_MODE", "").strip().upper()
        resolved_mode = mode
        if resolved_mode is None:
            resolved_mode = (
                ApiConnectionMode(env_mode)
                if env_mode in ApiConnectionMode.__members__
                else ApiConnectionMode.LOCAL
            )
        base_url = os.environ.get("SENTINELAI_API_BASE_URL", "http://127.0.0.1:8000").strip()
        timeout = float(os.environ.get("SENTINELAI_API_TIMEOUT", "30.0"))
        return cls(mode=resolved_mode, base_url=base_url, timeout_seconds=timeout)
