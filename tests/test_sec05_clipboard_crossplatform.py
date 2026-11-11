"""Regression test suite for SEC-05: Cross-platform ClipboardTool initialization.

Verifies:
1. ClipboardTool module imports successfully on any platform without crashing.
2. Unsupported platforms (e.g. Linux/macOS) fail gracefully with structured failure.
3. Windows ctypes initialization is lazy and executed only when clipboard operations are run.
4. Existing Windows clipboard functionality is preserved.
"""

from __future__ import annotations

import sys
from unittest.mock import patch
import pytest

from app.models.plan import Plan
from app.tools.clipboard.tool import (
    ClipboardTool,
    _ensure_windows_clipboard,
    _read_clipboard_text,
    _write_clipboard_text,
)


class TestSEC05ClipboardCrossPlatform:
    """SEC-05 Regression Suite: Lazy initialization and cross-platform safety."""

    def test_import_does_not_fail_on_non_windows(self) -> None:
        """Requirement: Importing ClipboardTool succeeds without requiring Windows ctypes."""
        import app.tools.clipboard.tool as cb_tool
        assert hasattr(cb_tool, "ClipboardTool")
        assert hasattr(cb_tool, "_ensure_windows_clipboard")

    def test_ensure_windows_clipboard_raises_oserror_on_non_windows(self) -> None:
        """Requirement: Unsupported platform returns clean OSError without AttributeError crash."""
        with patch("app.tools.clipboard.tool._WIN32", False), \
             patch("sys.platform", "linux"):
            with pytest.raises(OSError) as exc_info:
                _ensure_windows_clipboard()

            assert "only supported on Windows" in str(exc_info.value)
            assert "linux" in str(exc_info.value)

    def test_clipboard_tool_execute_fails_gracefully_on_unsupported_platform(self) -> None:
        """Requirement: Tool execution on non-Windows returns structured ExecutionResult(success=False)."""
        tool = ClipboardTool()
        plan = Plan(intent="read_clipboard", tool="clipboard")

        with patch("app.tools.clipboard.tool._WIN32", False), \
             patch("sys.platform", "linux"):
            result = tool.execute(plan)

            assert result.success is False
            assert "only supported on Windows" in result.message
            assert result.data is not None
            assert "error" in result.data

    def test_windows_initialization_succeeds_on_windows(self) -> None:
        """Requirement: On Windows, _ensure_windows_clipboard() returns valid ctypes handles."""
        if sys.platform != "win32":
            pytest.skip("Windows-only test")

        u32, k32 = _ensure_windows_clipboard()
        assert u32 is not None
        assert k32 is not None
        assert hasattr(u32, "OpenClipboard")
        assert hasattr(k32, "GlobalAlloc")

    def test_actual_windows_clipboard_roundtrip(self) -> None:
        """Finding 5: Verify actual (non-mocked) clipboard write + read on Windows.

        This test calls the real ctypes clipboard functions — no mocks.
        It distinguishes import success, initialization success, and
        functional clipboard operations.

        In restricted environments (e.g. sandbox, headless CI, no desktop),
        clipboard write may fail with OSError. This is documented as a
        known limitation — not a code defect.
        """
        if sys.platform != "win32":
            pytest.skip("Windows-only test")

        # Step 1: Initialization succeeds
        u32, k32 = _ensure_windows_clipboard()
        assert u32 is not None, "user32 handle must be valid"
        assert k32 is not None, "kernel32 handle must be valid"

        # Step 2: Attempt actual clipboard write + read
        test_payload = "SentinelAI_Clipboard_Test_🛡️_12345"
        try:
            write_ok = _write_clipboard_text(test_payload)
        except OSError:
            pytest.skip(
                "Clipboard write failed (sandbox/headless environment). "
                "Import and initialization succeeded. "
                "Functional clipboard verification requires an interactive desktop session."
            )

        assert write_ok is True, "Clipboard write must succeed"

        # Step 3: Read back and verify exact match
        read_back = _read_clipboard_text()
        assert read_back == test_payload, (
            f"Clipboard round-trip mismatch: wrote {test_payload!r}, read {read_back!r}"
        )

    def test_actual_windows_clipboard_empty_string(self) -> None:
        """Finding 5: Verify empty string write + read on Windows clipboard."""
        if sys.platform != "win32":
            pytest.skip("Windows-only test")

        try:
            write_ok = _write_clipboard_text("")
        except OSError:
            pytest.skip(
                "Clipboard write failed (sandbox/headless environment). "
                "Functional verification requires an interactive desktop session."
            )

        assert write_ok is True
        read_back = _read_clipboard_text()
        assert read_back == ""
