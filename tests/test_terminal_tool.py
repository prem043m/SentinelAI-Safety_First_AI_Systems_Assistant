"""Tests for TerminalTool subprocess execution, validation, limits and exceptions."""

from __future__ import annotations

import subprocess
from unittest.mock import MagicMock, patch

import pytest

from app.models.plan import Plan
from app.tools.terminal.tool import TerminalTool


@pytest.fixture()
def tool() -> TerminalTool:
    return TerminalTool()


def test_terminal_tool_correct_argv_and_shell_false(tool):
    plan = Plan(intent="python_version", tool="terminal", parameters={})
    mock_res = MagicMock()
    mock_res.returncode = 0
    mock_res.stdout = "Python 3.10.2"
    mock_res.stderr = ""

    with patch("subprocess.run", return_value=mock_res) as mock_run:
        res = tool.execute(plan)

    assert res.success is True
    assert res.message == "Python 3.10.2"
    mock_run.assert_called_once()
    args, kwargs = mock_run.call_args
    assert args[0] == ["python", "--version"]
    assert kwargs["shell"] is False
    assert kwargs["capture_output"] is True


def test_terminal_tool_stdout_and_stderr_combined(tool):
    plan = Plan(intent="git_version", tool="terminal", parameters={})
    mock_res = MagicMock()
    mock_res.returncode = 0
    mock_res.stdout = "git version 2.34.1"
    mock_res.stderr = "warning: check system environment"

    with patch("subprocess.run", return_value=mock_res) as mock_run:
        res = tool.execute(plan)

    assert res.success is True
    assert "git version 2.34.1" in res.message
    assert "warning:" in res.message


def test_terminal_tool_timeout_handling(tool):
    plan = Plan(intent="system_info", tool="terminal", parameters={})

    with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(["systeminfo"], 5)) as mock_run:
        res = tool.execute(plan)

    assert res.success is False
    assert "timed out" in res.message.lower()
    assert res.data["error"] == "TimeoutExpired"


def test_terminal_tool_file_not_found_handling(tool):
    plan = Plan(intent="git_version", tool="terminal", parameters={})

    with patch("subprocess.run", side_effect=FileNotFoundError("git not in PATH")) as mock_run:
        res = tool.execute(plan)

    assert res.success is False
    assert "not found" in res.message.lower()
    assert res.data["error"] == "FileNotFoundError"


def test_terminal_tool_permission_error_handling(tool):
    plan = Plan(intent="whoami", tool="terminal", parameters={})

    with patch("subprocess.run", side_effect=PermissionError("Permission denied")) as mock_run:
        res = tool.execute(plan)

    assert res.success is False
    assert "permission denied" in res.message.lower()
    assert res.data["error"] == "PermissionError"


def test_terminal_tool_generic_os_error_handling(tool):
    plan = Plan(intent="hostname", tool="terminal", parameters={})

    with patch("subprocess.run", side_effect=OSError("Low memory")) as mock_run:
        res = tool.execute(plan)

    assert res.success is False
    assert "OS error" in res.message


def test_terminal_tool_output_truncation(tool):
    plan = Plan(intent="system_info", tool="terminal", parameters={})
    mock_res = MagicMock()
    mock_res.returncode = 0
    mock_res.stdout = "A" * 6000
    mock_res.stderr = ""

    with patch("subprocess.run", return_value=mock_res) as mock_run:
        res = tool.execute(plan)

    assert res.success is True
    assert len(res.message) <= 5050
    assert "[output truncated]" in res.message
    assert res.data["truncated"] is True


def test_terminal_tool_non_zero_exit_code(tool):
    plan = Plan(intent="where", tool="terminal", parameters={"executable": "git"})
    mock_res = MagicMock()
    mock_res.returncode = 1
    mock_res.stdout = ""
    mock_res.stderr = "git not found in current directories"

    with patch("subprocess.run", return_value=mock_res) as mock_run:
        res = tool.execute(plan)

    assert res.success is False
    assert "git not found" in res.message
    assert res.data["exit_code"] == 1


def test_terminal_tool_rejects_unsupported_intents(tool):
    plan = Plan(intent="run_powershell", tool="terminal", parameters={})
    res = tool.execute(plan)
    assert res.success is False
    assert "rejected" in res.message.lower()
