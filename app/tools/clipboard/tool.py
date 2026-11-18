"""Windows-native clipboard tool using ctypes.

Supports reading and writing plain text to the Windows clipboard.
Uses ctypes directly — no external dependencies required.

Security:
- Text-only: binary clipboard content is never returned.
- Write requires policy confirmation (enforced by PolicyEngine, not here).
- Clipboard contents are NEVER executed, interpreted as commands, or forwarded to Ollama directly.
- The tool only reads/writes — no shell invocations, no subprocess.
"""

from __future__ import annotations

import ctypes
import logging
import sys
from typing import TYPE_CHECKING, Any

from app.core.logger import RequestLogger
from app.models.plan import Plan
from app.tools.base import Tool
from app.tools.result import ExecutionResult

if TYPE_CHECKING:
    pass

logger = RequestLogger("SentinelAI.ClipboardTool")

# Windows API constants
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

_WIN32 = sys.platform == "win32"
_INITIALIZED = False
user32: Any = None
kernel32: Any = None


def _ensure_windows_clipboard() -> tuple[Any, Any]:
    """Lazily initialize Windows ctypes API bindings.

    Raises:
        OSError: If running on a non-Windows platform.
    """
    global _INITIALIZED, user32, kernel32
    if not _WIN32:
        raise OSError(f"Clipboard operations are only supported on Windows (detected: '{sys.platform}').")

    if not _INITIALIZED:
        import ctypes.wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        user32.OpenClipboard.argtypes = [ctypes.wintypes.HWND]
        user32.OpenClipboard.restype = ctypes.wintypes.BOOL

        user32.GetClipboardData.argtypes = [ctypes.wintypes.UINT]
        user32.GetClipboardData.restype = ctypes.wintypes.HANDLE

        user32.SetClipboardData.argtypes = [ctypes.wintypes.UINT, ctypes.wintypes.HANDLE]
        user32.SetClipboardData.restype = ctypes.wintypes.HANDLE

        user32.EmptyClipboard.argtypes = []
        user32.EmptyClipboard.restype = ctypes.wintypes.BOOL

        user32.CloseClipboard.argtypes = []
        user32.CloseClipboard.restype = ctypes.wintypes.BOOL

        kernel32.GlobalAlloc.argtypes = [ctypes.wintypes.UINT, ctypes.c_size_t]
        kernel32.GlobalAlloc.restype = ctypes.wintypes.HGLOBAL

        kernel32.GlobalFree.argtypes = [ctypes.wintypes.HGLOBAL]
        kernel32.GlobalFree.restype = ctypes.wintypes.HGLOBAL

        kernel32.GlobalLock.argtypes = [ctypes.wintypes.HGLOBAL]
        kernel32.GlobalLock.restype = ctypes.c_void_p

        kernel32.GlobalUnlock.argtypes = [ctypes.wintypes.HGLOBAL]
        kernel32.GlobalUnlock.restype = ctypes.wintypes.BOOL

        _INITIALIZED = True

    return user32, kernel32



def _read_clipboard_text() -> str | None:
    """Read Unicode text from the Windows clipboard using ctypes.

    Returns:
        The clipboard text content, or None if the clipboard is empty or
        does not contain text.
    """
    u32, k32 = _ensure_windows_clipboard()
    if not u32.OpenClipboard(None):
        raise OSError("Failed to open clipboard.")
    try:
        handle = u32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        ptr = k32.GlobalLock(handle)
        if not ptr:
            return None
        try:
            text = ctypes.wstring_at(ptr)
            return text
        finally:
            k32.GlobalUnlock(handle)
    finally:
        u32.CloseClipboard()


def _write_clipboard_text(text: str) -> bool:
    """Write Unicode text to the Windows clipboard using ctypes.

    Args:
        text: Plain text string to write.

    Returns:
        True if the write succeeded.

    Raises:
        OSError: If any clipboard API call fails.
    """
    u32, k32 = _ensure_windows_clipboard()
    # Build the global buffer BEFORE touching the clipboard: if allocation fails,
    # the user's existing clipboard contents must survive untouched.
    encoded = text.encode("utf-16-le") + b"\x00\x00"
    h_mem = k32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
    if not h_mem:
        raise OSError("GlobalAlloc failed.")
    ptr = k32.GlobalLock(h_mem)
    if not ptr:
        k32.GlobalFree(h_mem)
        raise OSError("GlobalLock failed.")
    try:
        ctypes.memmove(ptr, encoded, len(encoded))
    finally:
        k32.GlobalUnlock(h_mem)

    if not u32.OpenClipboard(None):
        k32.GlobalFree(h_mem)
        raise OSError("Failed to open clipboard.")
    try:
        u32.EmptyClipboard()
        if not u32.SetClipboardData(CF_UNICODETEXT, h_mem):
            k32.GlobalFree(h_mem)
            raise OSError("SetClipboardData failed.")
    finally:
        u32.CloseClipboard()
    return True



class ClipboardTool(Tool):
    """Reads and writes plain text from/to the Windows clipboard.

    Supported intents:
        - ``read_clipboard``: Returns current clipboard text content.
        - ``write_clipboard``: Writes text to clipboard (policy-gated).

    Security contract:
        - Text-only. Binary data is not returned.
        - Clipboard content is NEVER executed, interpreted, or forwarded to Ollama.
        - Write operations must pass PolicyEngine confirmation before reaching this tool.
    """

    _MAX_CONTENT_LENGTH = 50_000  # characters — truncate very large clipboard content

    def execute(self, plan: Plan) -> ExecutionResult:
        """Dispatch the clipboard operation specified in the plan.

        Args:
            plan: Execution plan with intent ``read_clipboard`` or ``write_clipboard``.

        Returns:
            ExecutionResult with clipboard content or write confirmation.
        """
        intent = plan.intent

        if intent == "read_clipboard":
            return self._read(plan)
        elif intent == "write_clipboard":
            return self._write(plan)
        else:
            logger.warning("ClipboardTool received unknown intent: '%s'", intent)
            return ExecutionResult(
                success=False,
                message=f"Unknown clipboard operation: '{intent}'.",
                data={"intent": intent},
            )

    def _read(self, plan: Plan) -> ExecutionResult:
        """Read text from the clipboard."""
        logger.info("Reading text from clipboard...")
        try:
            text = _read_clipboard_text()
        except OSError as exc:
            logger.error("Clipboard read failed: %s", exc)
            return ExecutionResult(
                success=False,
                message=f"Failed to read clipboard: {exc}",
                data={"error": str(exc)},
            )

        if text is None or text.strip() == "":
            logger.info("Clipboard is empty.")
            return ExecutionResult(
                success=True,
                message="The clipboard is currently empty.",
                data={"content": "", "length": 0, "type": "clipboard"},
            )

        # Truncate very large clipboard content before injecting into context
        if len(text) > self._MAX_CONTENT_LENGTH:
            logger.warning(
                "Clipboard content truncated from %d to %d characters.",
                len(text),
                self._MAX_CONTENT_LENGTH,
            )
            text = text[: self._MAX_CONTENT_LENGTH] + "\n[... content truncated ...]"

        logger.info("Clipboard read: %d characters.", len(text))
        return ExecutionResult(
            success=True,
            message=f"Clipboard contents:\n\n{text}",
            data={
                "content": text,
                "length": len(text),
                "source": "clipboard",
                "type": "clipboard",
            },
        )

    def _write(self, plan: Plan) -> ExecutionResult:
        """Write text to the clipboard."""
        text: str = plan.parameters.get("text", "")
        if not text:
            return ExecutionResult(
                success=False,
                message="No text provided for clipboard write.",
                data={},
            )

        logger.info("Writing %d characters to clipboard...", len(text))
        try:
            _write_clipboard_text(text)
        except OSError as exc:
            logger.error("Clipboard write failed: %s", exc)
            return ExecutionResult(
                success=False,
                message=f"Failed to write to clipboard: {exc}",
                data={"error": str(exc)},
            )

        logger.info("Clipboard write successful: %d characters.", len(text))
        return ExecutionResult(
            success=True,
            message=f"Copied {len(text):,} characters to the clipboard.",
            data={"length": len(text)},
        )

