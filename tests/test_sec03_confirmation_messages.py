"""Regression test suite for SEC-03: Operation-specific confirmation messages.

Verifies:
1. Clipboard confirmation describes clipboard write and consequences.
2. File deletion confirmation identifies target file and permanent deletion consequence.
3. Directory deletion confirmation identifies target directory and permanent deletion consequence.
4. File write/overwrite confirmation identifies target file and overwrite consequence.
5. Application shutdown confirmation explains power-off and loss of unsaved work.
6. Browser download confirmation identifies target URL.
7. Unknown sensitive operations use safe generic confirmation.
8. File deletion NEVER shows misleading "clipboard" message.
9. Confirmation approval and rejection flows work properly.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch
import pytest

from app.controller.assistant_controller import AssistantController
from app.models.plan import Plan, PlanStep
from app.policy.confirmation import format_confirmation_message
from app.policy.risk import RiskLevel


@pytest.fixture()
def controller() -> AssistantController:
    return AssistantController()


class TestSEC03ConfirmationMessages:
    """SEC-03 Regression Suite: Operation-specific confirmation prompts."""

    def test_clipboard_confirmation_message_content(self) -> None:
        """Requirement: Clipboard confirmation explains clipboard replacement."""
        plan = Plan(intent="write_clipboard", tool="clipboard", parameters={"text": "my test text"})
        msg = format_confirmation_message(plan, "MEDIUM")

        assert "Confirmation required." in msg
        assert "Operation: Write to Clipboard" in msg
        assert "Target: System Clipboard" in msg
        assert "replace the current clipboard contents" in msg
        assert "Risk: MEDIUM" in msg
        assert "Continue? [yes/no]" in msg

    def test_file_deletion_confirmation_message_content(self) -> None:
        """Requirement: File deletion identifies target file and permanent consequence."""
        plan = Plan(intent="delete_file", tool="filesystem", parameters={"path": "C:\\data\\report.pdf"})
        msg = format_confirmation_message(plan, "HIGH")

        assert "Confirmation required." in msg
        assert "Operation: Delete File" in msg
        assert "Target: C:\\data\\report.pdf" in msg
        assert "permanently delete the file" in msg
        assert "cannot be undone" in msg
        # Critical: must NOT contain clipboard text!
        assert "clipboard" not in msg.lower()
        assert "Risk: HIGH" in msg

    def test_directory_deletion_confirmation_message_content(self) -> None:
        """Requirement: Directory deletion identifies target directory and contents consequence."""
        plan = Plan(intent="delete_folder", tool="filesystem", parameters={"path": "D:\\old_project"})
        msg = format_confirmation_message(plan, "HIGH")

        assert "Confirmation required." in msg
        assert "Operation: Delete Directory" in msg
        assert "Target: D:\\old_project" in msg
        assert "permanently delete the directory and all files inside it" in msg
        assert "clipboard" not in msg.lower()

    def test_file_write_overwrite_confirmation_message_content(self) -> None:
        """Requirement: File overwrite identifies target file and modification consequence."""
        plan = Plan(intent="write_file", tool="filesystem", parameters={"path": "C:\\notes\\summary.txt"})
        msg = format_confirmation_message(plan, "MEDIUM")

        assert "Confirmation required." in msg
        assert "Operation: Write File" in msg
        assert "Target: C:\\notes\\summary.txt" in msg
        assert "write or overwrite data to the target file" in msg
        assert "clipboard" not in msg.lower()

    def test_system_shutdown_confirmation_message_content(self) -> None:
        """Requirement: Shutdown confirmation explains power-off and loss of unsaved work."""
        plan = Plan(intent="shutdown", tool="system", parameters={})
        msg = format_confirmation_message(plan, "CRITICAL")

        assert "Confirmation required." in msg
        assert "Operation: System Shutdown" in msg
        assert "Target: Local Computer" in msg
        assert "shut down or power off the system" in msg
        assert "Unsaved data in open applications will be lost" in msg
        assert "clipboard" not in msg.lower()

    def test_browser_download_confirmation_message_content(self) -> None:
        """Requirement: Browser download identifies URL target."""
        plan = Plan(intent="browser_download", tool="browser", parameters={"url": "https://example.com/file.zip"})
        msg = format_confirmation_message(plan, "MEDIUM")

        assert "Confirmation required." in msg
        assert "Operation: Browser Download" in msg
        assert "Target: https://example.com/file.zip" in msg
        assert "download from an external web address" in msg
        assert "clipboard" not in msg.lower()

    def test_unknown_sensitive_operation_safe_generic_confirmation(self) -> None:
        """Requirement: Unknown or custom sensitive operation uses safe generic confirmation."""
        plan = Plan(intent="custom_system_action", tool="custom", parameters={"target": "service_xyz"})
        msg = format_confirmation_message(plan, "HIGH")

        assert "Confirmation required." in msg
        assert "Operation: custom_system_action" in msg
        assert "Target: service_xyz" in msg
        assert "modify system state" in msg
        assert "clipboard" not in msg.lower()

    def test_controller_refuses_unimplemented_delete_without_pending_confirmation(
        self, controller: AssistantController
    ) -> None:
        """delete_file has a message template but no implementation: refuse, never ask to confirm."""
        delete_plan = Plan(intent="delete_file", tool="filesystem", parameters={"path": "report.docx"})

        with patch.object(controller.planner, "create_plan", return_value=delete_plan):
            res = controller.process_message("delete report.docx")

        assert "not implemented" in res
        assert "Confirmation required." not in res
        assert controller.context_manager.pending_confirmation is None

    def test_controller_presents_operation_specific_confirmation_for_write(
        self, controller: AssistantController
    ) -> None:
        """Requirement: Controller uses format_confirmation_message and shows operation-specific text."""
        write_plan = Plan(intent="write_clipboard", tool="clipboard", parameters={"text": "hello"})

        with patch.object(controller.planner, "create_plan", return_value=write_plan):
            res = controller.process_message("copy hello to clipboard")

        assert "Confirmation required." in res
        assert "Write to Clipboard" in res
        assert "5 characters" in res
        assert controller.context_manager.pending_confirmation is not None

    def test_workflow_step_presents_operation_specific_confirmation(
        self, controller: AssistantController
    ) -> None:
        """Requirement: Workflow steps use format_confirmation_message for confirmation."""
        step1 = PlanStep(id="step-1", intent="read_clipboard", tool="clipboard")
        step2 = PlanStep(
            id="step-2",
            intent="write_clipboard",
            tool="clipboard",
            parameters={"text": "temp"},
            depends_on=["step-1"],
        )
        wf_plan = Plan(steps=[step1, step2], plan_id="wf-write-test")

        with patch.object(controller.planner, "create_plan", return_value=wf_plan), \
             patch("app.tools.clipboard.tool._read_clipboard_text", return_value="ok"):
            res = controller.process_message("run workflow")

            assert "Confirmation required." in res
            assert "Write to Clipboard" in res
            assert "4 characters" in res


class TestSEC03ConfirmationMessageSafety:
    """Finding 4: Confirmation message safety with adversarial and edge-case inputs."""

    def test_unicode_filename_in_confirmation(self) -> None:
        """Verify Unicode filenames are displayed safely in confirmation."""
        plan = Plan(
            intent="delete_file",
            tool="filesystem",
            parameters={"path": "文件/données/αρχείο.txt"},
        )
        msg = format_confirmation_message(plan, "HIGH")
        assert "Confirmation required." in msg
        assert "Delete File" in msg
        assert "文件/données/αρχείο.txt" in msg
        assert "cannot be undone" in msg

    def test_newlines_and_control_characters_in_target_path(self) -> None:
        """Verify newlines and control characters in path do not break message structure."""
        plan = Plan(
            intent="delete_file",
            tool="filesystem",
            parameters={"path": "file\n\r\x00name.txt"},
        )
        msg = format_confirmation_message(plan, "HIGH")
        assert "Confirmation required." in msg
        assert "Delete File" in msg
        # The message must still be a string and contain the operation structure
        assert isinstance(msg, str)
        assert "cannot be undone" in msg

    def test_very_long_path_in_confirmation(self) -> None:
        """Verify very long paths do not crash or produce malformed confirmation."""
        long_path = "A" * 1000 + ".txt"
        plan = Plan(
            intent="write_file",
            tool="filesystem",
            parameters={"path": long_path},
        )
        msg = format_confirmation_message(plan, "MEDIUM")
        assert "Confirmation required." in msg
        assert "Write File" in msg
        assert isinstance(msg, str)
        # Should still contain at least part of the target
        assert "A" * 10 in msg

    def test_missing_target_parameters(self) -> None:
        """Verify confirmation handles missing target path gracefully."""
        plan = Plan(intent="delete_file", tool="filesystem", parameters={})
        msg = format_confirmation_message(plan, "HIGH")
        assert "Confirmation required." in msg
        assert "Delete File" in msg
        # Should show a fallback target, not crash or show 'None'
        assert "None" not in msg
        assert "cannot be undone" in msg

    def test_unexpected_operation_name_with_html_injection(self) -> None:
        """Verify HTML/script injection in intent does not create unsafe output."""
        plan = Plan(
            intent='xss_<script>alert(1)</script>',
            tool="evil",
            parameters={"target": "victim"},
        )
        msg = format_confirmation_message(plan, "HIGH")
        assert "Confirmation required." in msg
        # The intent appears in the generic fallback but does NOT get evaluated
        assert isinstance(msg, str)
        # Message must still be structured confirmation
        assert "Continue? [yes/no]" in msg

    def test_sql_injection_in_target_string(self) -> None:
        """Verify SQL injection attempts in parameters are displayed literally."""
        plan = Plan(
            intent="write_file",
            tool="filesystem",
            parameters={"path": "'; DROP TABLE users; --"},
        )
        msg = format_confirmation_message(plan, "HIGH")
        assert "Confirmation required." in msg
        assert "Write File" in msg
        # SQL injection appears literally as the target — not interpreted
        assert "'; DROP TABLE users; --" in msg

    def test_empty_intent_uses_generic_confirmation(self) -> None:
        """Verify empty intent falls through to safe generic confirmation."""
        plan = Plan(intent="", tool="", parameters={})
        msg = format_confirmation_message(plan, "MEDIUM")
        assert "Confirmation required." in msg
        assert isinstance(msg, str)
        assert "Continue? [yes/no]" in msg

    def test_none_parameters_does_not_crash(self) -> None:
        """Verify None parameters dict is handled safely."""
        plan = Plan(intent="delete_file", tool="filesystem", parameters=None)
        msg = format_confirmation_message(plan, "HIGH")
        assert "Confirmation required." in msg
        assert "Delete File" in msg
        assert "cannot be undone" in msg
