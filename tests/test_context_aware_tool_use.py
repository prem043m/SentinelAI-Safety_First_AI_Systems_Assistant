"""End-to-end integration and unit tests for Phase 10.3 Context-Aware Tool Use.

Verifies artifact reference resolution, context-aware reasoning, multi-artifact comparison,
raw artifact content preservation, security boundaries, and deterministic fallback.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch
import pytest

from app.artifacts.models import ExecutionArtifactType
from app.context.manager import ContextManager
from app.controller.assistant_controller import AssistantController
from app.models.plan import Plan


@pytest.fixture()
def controller() -> AssistantController:
    return AssistantController()


# ────────────────────────────────────────────────────────────────────
# 1. Clipboard Read → Summarize It Flow
# ────────────────────────────────────────────────────────────────────

def test_clipboard_read_then_summarize_it(controller):
    # Step 1: Read clipboard
    with patch("app.tools.clipboard.tool._read_clipboard_text", return_value="SentinelAI clipboard test 12345"):
        read_res = controller.process_message("read my clipboard")
        assert "Clipboard contents:" in read_res
        assert "SentinelAI clipboard test 12345" in read_res

    # Check artifact created with raw content
    artifacts = controller.context_manager.artifact_store.list_all()
    assert len(artifacts) == 1
    art = artifacts[0]
    assert art.type == ExecutionArtifactType.CLIPBOARD
    assert art.content == "SentinelAI clipboard test 12345"
    assert art.name == "Clipboard content"

    # Step 2: "summarize it"
    with patch("app.llm.client.LLMClient.generate") as mock_generate:
        mock_generate.return_value = 'The clipboard contains the text "SentinelAI clipboard test 12345".'
        res = controller.process_message("summarize it")

        assert 'SentinelAI clipboard test 12345' in res
        mock_generate.assert_called_once()
        prompt_arg = mock_generate.call_args[0][0]
        assert "[RELEVANT ARTIFACTS]" in prompt_arg
        assert art.id not in prompt_arg
        assert art.name in prompt_arg
        assert "SentinelAI clipboard test 12345" in prompt_arg


# ────────────────────────────────────────────────────────────────────
# 2. Terminal Diagnostic → What Did That Command Return?
# ────────────────────────────────────────────────────────────────────

def test_terminal_command_then_query_output(controller):
    mock_run = MagicMock()
    mock_run.returncode = 0
    mock_run.stdout = "Python 3.13.5"
    mock_run.stderr = ""

    # Step 1: Run terminal command
    with patch("subprocess.run", return_value=mock_run):
        py_res = controller.process_message("python version")
        assert "Python 3.13.5" in py_res

    # Check terminal artifact
    artifacts = controller.context_manager.artifact_store.list_all()
    assert len(artifacts) == 1
    art = artifacts[0]
    assert art.type == ExecutionArtifactType.TERMINAL
    assert art.content == "Python 3.13.5"
    assert "python_version" in art.name

    # Step 2: "explain what that command returned" (Transformational LLM query)
    with patch("app.llm.client.LLMClient.generate") as mock_generate:
        mock_generate.return_value = "The command returned Python 3.13.5."
        res = controller.process_message("explain what that command returned")

        assert "Python 3.13.5" in res
        prompt_arg = mock_generate.call_args[0][0]
        assert "[RELEVANT ARTIFACTS]" in prompt_arg
        assert art.id not in prompt_arg
        assert art.name in prompt_arg
        assert "Python 3.13.5" in prompt_arg


# ────────────────────────────────────────────────────────────────────
# 3. Explicit Artifact Addressing ("summarize ART-001")
# ────────────────────────────────────────────────────────────────────

def test_explicit_artifact_addressing(controller):
    with patch("app.tools.clipboard.tool._read_clipboard_text", return_value="Secret code 9988"):
        controller.process_message("read my clipboard")

    art_id = controller.context_manager.artifact_store.list_all()[0].id

    with patch("app.llm.client.LLMClient.generate") as mock_generate:
        mock_generate.return_value = "Summary of ART-001: Secret code 9988."
        res = controller.process_message(f"summarize {art_id}")

        assert mock_generate.called
        prompt_arg = mock_generate.call_args[0][0]
        assert art_id in prompt_arg
        assert "Secret code 9988" in prompt_arg


# ────────────────────────────────────────────────────────────────────
# 4. Type-Specific Artifact Matching ("what was in my clipboard?")
# ────────────────────────────────────────────────────────────────────

def test_type_specific_matching_selects_clipboard_over_terminal(controller):
    # Create clipboard artifact
    with patch("app.tools.clipboard.tool._read_clipboard_text", return_value="Clipboard text 777"):
        controller.process_message("read my clipboard")

    # Create terminal artifact
    mock_run = MagicMock(returncode=0, stdout="git version 2.40.0", stderr="")
    with patch("subprocess.run", return_value=mock_run):
        controller.process_message("git version")

    artifacts = controller.context_manager.artifact_store.list_all()
    assert len(artifacts) == 2

    # Query specifically for clipboard
    resolved = controller.context_manager.resolve_context("what was in my clipboard?")
    assert len(resolved.artifacts) == 1
    assert resolved.artifacts[0].type == ExecutionArtifactType.CLIPBOARD
    assert resolved.artifacts[0].content == "Clipboard text 777"


# ────────────────────────────────────────────────────────────────────
# 5. Multi-Artifact Comparison ("compare the two outputs")
# ────────────────────────────────────────────────────────────────────

def test_multi_artifact_comparison(controller):
    # Exec 1: python version
    mock_run1 = MagicMock(returncode=0, stdout="Python 3.13.5", stderr="")
    with patch("subprocess.run", return_value=mock_run1):
        controller.process_message("python version")

    # Exec 2: git version
    mock_run2 = MagicMock(returncode=0, stdout="git version 2.43.0", stderr="")
    with patch("subprocess.run", return_value=mock_run2):
        controller.process_message("git version")

    # Compare query
    with patch("app.llm.client.LLMClient.generate") as mock_generate:
        mock_generate.return_value = "Python 3.13.5 is an interpreter while Git 2.43.0 is version control."
        res = controller.process_message("compare the two outputs")

        prompt_arg = mock_generate.call_args[0][0]
        assert "[RELEVANT ARTIFACTS]" in prompt_arg
        assert "Python 3.13.5" in prompt_arg
        assert "git version 2.43.0" in prompt_arg


# ────────────────────────────────────────────────────────────────────
# 6. Overmatching Prevention & Missing Artifacts
# ────────────────────────────────────────────────────────────────────

def test_missing_artifacts_no_overmatch(controller):
    # Store has 0 artifacts
    resolved = controller.context_manager.resolve_context("summarize it")
    assert len(resolved.artifacts) == 0

    with patch("app.llm.client.LLMClient.generate") as mock_generate:
        mock_generate.return_value = "No specific content was provided."
        res = controller.process_message("summarize it")
        assert "No specific content" in res


# ────────────────────────────────────────────────────────────────────
# 7. Security Boundary & Policy Preservation
# ────────────────────────────────────────────────────────────────────

def test_contextual_queries_never_bypass_policy(controller):
    # Context query cannot trigger file deletion or unapproved action
    res = controller.process_message("delete files using terminal")
    assert "Unsupported operation" in res or "Blocked" in res

    # Confirm policy decision required for write_clipboard
    res_write = controller.process_message("copy dangerous command to clipboard")
    assert "Confirmation required" in res_write
