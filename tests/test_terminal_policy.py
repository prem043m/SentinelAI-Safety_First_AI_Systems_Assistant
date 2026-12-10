"""Tests for Terminal CommandPolicy validation and execution safety."""

from __future__ import annotations

import pytest
from app.tools.terminal.policy import CommandPolicy


def test_python_version_resolution():
    exe, args = CommandPolicy.validate_and_resolve("python_version", {})
    assert exe == "python"
    assert args == ["--version"]


def test_git_version_resolution():
    exe, args = CommandPolicy.validate_and_resolve("git_version", {})
    assert exe == "git"
    assert args == ["--version"]


def test_whoami_resolution():
    exe, args = CommandPolicy.validate_and_resolve("whoami", {})
    assert exe == "whoami"
    assert args == []


def test_hostname_resolution():
    exe, args = CommandPolicy.validate_and_resolve("hostname", {})
    assert exe == "hostname"
    assert args == []


def test_system_info_resolution():
    exe, args = CommandPolicy.validate_and_resolve("system_info", {})
    assert exe == "systeminfo"
    assert args == []


def test_where_python_resolution():
    exe, args = CommandPolicy.validate_and_resolve("where", {"executable": "python"})
    assert exe == "where"
    assert args == ["python"]


def test_where_git_resolution():
    exe, args = CommandPolicy.validate_and_resolve("where", {"executable": "git"})
    assert exe == "where"
    assert args == ["git"]


def test_where_unsupported_rejects():
    with pytest.raises(ValueError, match="is not allowlisted"):
        CommandPolicy.validate_and_resolve("where", {"executable": "powershell"})

    with pytest.raises(ValueError, match="is not allowlisted"):
        CommandPolicy.validate_and_resolve("where", {"executable": "cmd"})

    with pytest.raises(ValueError, match="is not allowlisted"):
        CommandPolicy.validate_and_resolve("where", {"executable": "node"})


def test_where_missing_executable_rejects():
    with pytest.raises(ValueError, match="Missing 'executable' parameter"):
        CommandPolicy.validate_and_resolve("where", {})


def test_unsupported_intent_rejects():
    with pytest.raises(ValueError, match="Unsupported terminal intent"):
        CommandPolicy.validate_and_resolve("run_command", {})


def test_dangerous_characters_rejected():
    dangerous_inputs = [
        "python & whoami",
        "python; whoami",
        "python | whoami",
        "python > out.txt",
        "python < in.txt",
        "$(whoami)",
        "`whoami`",
        "%PATH%",
        "${PATH}",
    ]
    for bad in dangerous_inputs:
        with pytest.raises(ValueError, match="Dangerous shell characters detected"):
            CommandPolicy.validate_and_resolve("where", {"executable": bad})


def test_control_characters_rejected():
    control_inputs = [
        "python\n",
        "python\r",
        "python\0",
    ]
    for bad in control_inputs:
        with pytest.raises(ValueError, match="Control or newline characters detected"):
            CommandPolicy.validate_and_resolve("where", {"executable": bad})


def test_paths_and_extensions_rejected():
    path_inputs = [
        "C:\\Windows\\System32\\cmd.exe",
        "/bin/sh",
        "python.exe",
    ]
    for bad in path_inputs:
        with pytest.raises(ValueError, match="Executable path prefixes or extensions not allowed"):
            CommandPolicy.validate_and_resolve("where", {"executable": bad})
