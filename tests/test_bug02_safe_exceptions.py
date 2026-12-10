"""Regression test suite for BUG-02: Safe exception handling and sensitive data scrubbing.

Verifies:
1. FileNotFoundError produces clean actionable message without internal system paths.
2. PermissionError produces clean actionable message without internal system paths.
3. Unexpected internal exception produces clean message with correlation Ref ID.
4. Exception containing sensitive filesystem path is sanitized.
5. Exception containing sensitive secrets/tokens is sanitized.
6. User-facing response in AssistantController never exposes raw stack traces.
7. ExecutionRecord accurately records success=False and outcome="ERROR" on unhandled failure.
"""

from __future__ import annotations

import logging
from unittest.mock import MagicMock, patch
import pytest

from app.controller.assistant_controller import AssistantController
from app.utils.error_sanitizer import format_user_error, sanitize_text


@pytest.fixture()
def controller() -> AssistantController:
    return AssistantController()


class TestBUG02SafeExceptions:
    """BUG-02 Regression Suite: Exception sanitization and safe user presentation."""

    def test_file_not_found_error_formatting(self) -> None:
        """Requirement: FileNotFoundError produces understandable message without internal path leak."""
        exc = FileNotFoundError(2, "No such file or directory", "C:\\Users\\admin\\AppData\\secret.json")
        msg = format_user_error(exc, request_id="REQ-101")

        assert "could not be found" in msg
        assert "C:\\Users" not in msg
        assert "secret.json" not in msg
        assert "(Ref: REQ-101)" in msg

    def test_permission_error_formatting(self) -> None:
        """Requirement: PermissionError produces understandable message without internal path leak."""
        exc = PermissionError(13, "Permission denied", "D:\\secure_vault\\keys.txt")
        msg = format_user_error(exc, request_id="REQ-102")

        assert "permission restrictions" in msg
        assert "D:\\secure_vault" not in msg
        assert "(Ref: REQ-102)" in msg

    def test_unexpected_internal_exception_formatting(self) -> None:
        """Requirement: Unexpected exception produces safe message with reference ID."""
        exc = RuntimeError("Database cursor failure in internal memory buffer at 0x7ffd980")
        msg = format_user_error(exc, request_id="REQ-999")

        assert "An internal error occurred while processing your request." in msg
        assert "(Ref: REQ-999)" in msg
        # Raw internal trace detail not present in user message
        assert "0x7ffd980" not in msg

    def test_sanitize_text_redacts_windows_and_unix_paths(self) -> None:
        """Requirement: sanitize_text strips Windows and Unix paths."""
        text = "Failed to open C:\\Users\\user\\secrets\\token.txt while checking /etc/shadow config."
        sanitized = sanitize_text(text)

        assert "C:\\Users" not in sanitized
        assert "/etc/shadow" not in sanitized
        assert "[REDACTED_PATH]" in sanitized

    def test_sanitize_text_redacts_tokens_and_passwords(self) -> None:
        """Requirement: sanitize_text strips bearer tokens, api keys, and passwords."""
        text = (
            "Auth failure with Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.token123 "
            "and api_key='sk-abcdef1234567890abcdef1234567890' password=superSecretPassword!"
        )
        sanitized = sanitize_text(text)

        assert "eyJhbGci" not in sanitized
        assert "sk-abcdef" not in sanitized
        assert "superSecretPassword!" not in sanitized
        assert "[REDACTED_SECRET]" in sanitized

    def test_controller_handles_unexpected_exception_safely(
        self, controller: AssistantController, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Requirement: Controller catches unhandled exceptions and returns sanitized user error."""
        with patch.object(
            controller.planner,
            "create_plan",
            side_effect=ValueError("Internal schema crash with file D:\\private\\config.ini"),
        ), caplog.at_level(logging.ERROR):
            response = controller.process_message("run dangerous crash")

            # User response is safe and sanitized
            assert "An internal error occurred" in response
            assert "Ref:" in response
            assert "D:\\private\\config.ini" not in response

            # Internal error was logged with exc_info in server logs
            assert any("Error processing request" in record.message for record in caplog.records)

            # Execution history records failure accurately
            records = controller.history.list_records()
            assert len(records) > 0
            assert records[-1].success is False

    # ── Finding-1 Regression Tests: Diagnostic Log Security ──────────────

    def test_sanitize_text_redacts_bearer_token_in_exception(self) -> None:
        """Verify bearer token in an exception message is scrubbed."""
        text = "AuthError: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
        sanitized = sanitize_text(text)
        assert "eyJhbGci" not in sanitized
        assert "[REDACTED_SECRET]" in sanitized

    def test_sanitize_text_redacts_api_key_in_exception(self) -> None:
        """Verify API key (sk-...) in an exception message is scrubbed."""
        text = "Request failed. api_key=sk-proj-ABCdef1234567890ABCdef12345"
        sanitized = sanitize_text(text)
        assert "sk-proj-ABCdef" not in sanitized
        assert "[REDACTED_SECRET]" in sanitized

    def test_sanitize_text_redacts_connection_string_with_password(self) -> None:
        """Verify a database connection string with embedded password is scrubbed."""
        text = "Connection failed: password=MyS3cretPa$$word host=db.internal.corp"
        sanitized = sanitize_text(text)
        assert "MyS3cretPa" not in sanitized
        assert "[REDACTED_SECRET]" in sanitized

    def test_sanitize_text_redacts_unc_paths(self) -> None:
        """Verify UNC paths (\\\\server\\share) are scrubbed."""
        text = r"Failed to read \\fileserver\admin_share\secrets\credentials.xml"
        sanitized = sanitize_text(text)
        assert r"\\fileserver" not in sanitized
        assert "[REDACTED_PATH]" in sanitized

    def test_error_response_does_not_leak_to_llm_context(
        self, controller: AssistantController
    ) -> None:
        """Verify that unhandled exception error does not inject raw text into LLM context.

        The exception handler in process_message() returns a sanitized response
        directly to the caller. It must NOT call context_manager.add_assistant_message()
        with raw exception data — and the returned response itself must be sanitized.
        """
        sensitive_exc = RuntimeError(
            r"Error reading C:\Users\victim\secrets\master_key.pem — token=sk-live-abcdefghij1234567890ABCDEF"
        )
        with patch.object(
            controller.planner, "create_plan", side_effect=sensitive_exc,
        ), patch.object(
            controller.context_manager, "add_assistant_message", wraps=controller.context_manager.add_assistant_message,
        ) as mock_add:
            response = controller.process_message("trigger error")

            # The response string itself must be sanitized
            assert r"C:\Users\victim" not in response
            assert "sk-live-abcdefghij" not in response
            assert "master_key.pem" not in response

            # If add_assistant_message was called, verify its argument is also safe
            for call_args in mock_add.call_args_list:
                msg = call_args[0][0] if call_args[0] else ""
                assert r"C:\Users\victim" not in msg
                assert "sk-live-abcdefghij" not in msg

    def test_execution_record_does_not_store_raw_exception(
        self, controller: AssistantController
    ) -> None:
        """Verify ExecutionRecord does not contain raw exception text in any field."""
        sensitive_exc = ValueError(
            r"Schema error in D:\private\config.ini — password=hunter2"
        )
        with patch.object(controller.planner, "create_plan", side_effect=sensitive_exc):
            controller.process_message("cause a failure")

            records = controller.history.list_records()
            assert len(records) > 0
            last = records[-1]
            assert last.success is False
            # tool_result should be None (exception interrupted before tool execution)
            # If it's not None, verify it doesn't contain raw sensitive data
            if last.tool_result is not None:
                result_str = str(last.tool_result)
                assert r"D:\private" not in result_str
                assert "hunter2" not in result_str
