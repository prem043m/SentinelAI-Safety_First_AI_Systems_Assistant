"""Safe exception and error message sanitization.

Separates internal diagnostics from user-facing messages:
1. Prevents internal filesystem paths, credentials, and stack traces from
   reaching user interfaces or LLM conversation history.
2. Formats actionable, safe user-facing error descriptions.
3. Preserves full diagnostic details for protected server/application logs.
4. Includes request correlation reference IDs (e.g. Ref: REQ-12345) for auditability.
"""

from __future__ import annotations

import re
from typing import Any

# Regex patterns for identifying sensitive details
_PATH_PATTERNS = [
    # Windows absolute paths (e.g. C:\Users\... or D:/projects/...)
    re.compile(r"\b[A-Za-z]:[\\/][\w\s\-.~\\/]+", re.IGNORECASE),
    # Windows UNC network paths (e.g. \\server\share\...)
    re.compile(r"\\\\[\w\s\-.~\\/]+", re.IGNORECASE),
    # Unix-like absolute paths (e.g. /home/user/... or /etc/...)
    re.compile(r"(?:^|[\s\"'])(/(?:home|Users|etc|var|usr|opt|tmp|root)[/\w\s\-.~]*)", re.IGNORECASE),
]

_SECRET_PATTERNS = [
    # Authorization / Bearer tokens
    re.compile(r"(?i)\b(bearer\s+)(?=[A-Za-z0-9_\-\.]*\d|[A-Za-z0-9_\-\.]{8,})[A-Za-z0-9_\-\.]{5,}", re.IGNORECASE),
    # Key-value secret patterns (e.g. api_key=xyz, password="xyz")
    re.compile(r"(?i)\b(password|passwd|secret|api[_\-]?key|access[_\-]?token|auth[_\-]?token)\s*[:=]\s*['\"]?[^\s,'\"]+['\"]?", re.IGNORECASE),
    # High-entropy token-like strings (e.g. sk-..., eyJ...)
    re.compile(r"\b(sk-[A-Za-z0-9]{20,}|eyJ[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{20,})\b"),
]


def sanitize_text(text: str) -> str:
    """Scrub internal paths, credentials, and secrets from a text string.

    Args:
        text: Input string potentially containing sensitive diagnostic data.

    Returns:
        Sanitized string safe for user display and LLM context.
    """
    if not text:
        return ""

    sanitized = str(text)

    # Redact secrets first
    for pattern in _SECRET_PATTERNS:
        sanitized = pattern.sub("[REDACTED_SECRET]", sanitized)

    # Redact internal paths
    for pattern in _PATH_PATTERNS:
        sanitized = pattern.sub("[REDACTED_PATH]", sanitized)

    return sanitized


def format_user_error(exc: Exception | None, request_id: str | None = None) -> str:
    """Format a safe, actionable error message for display to the user.

    Internal technical details, stack traces, and system paths are stripped,
    while a correlation reference ID is included for debugging.

    Args:
        exc: The exception instance caught during execution.
        request_id: Optional correlation ID for log cross-referencing.

    Returns:
        Safe, understandable error message.
    """
    ref_suffix = f" (Ref: {request_id})" if request_id else ""

    if exc is None:
        return f"An unknown internal error occurred.{ref_suffix}"

    if isinstance(exc, FileNotFoundError):
        return f"The requested file or resource could not be found.{ref_suffix}"
    elif isinstance(exc, PermissionError):
        return f"Access was denied due to operating system permission restrictions.{ref_suffix}"
    elif isinstance(exc, IsADirectoryError):
        return f"The specified path refers to a directory, not a file.{ref_suffix}"
    elif isinstance(exc, TimeoutError):
        return f"The operation timed out before completion.{ref_suffix}"
    elif isinstance(exc, ConnectionError):
        return f"Unable to establish a connection to the required service.{ref_suffix}"

    # For other exceptions, return a safe generic message
    return f"An internal error occurred while processing your request.{ref_suffix}"
