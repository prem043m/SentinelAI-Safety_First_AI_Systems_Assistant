"""Tests for directory operations in FilesystemTool."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.models.plan import Plan
from app.tools.filesystem.config import AllowedRoot, FileOperation
from app.tools.filesystem.tool import FilesystemTool
from app.tools.filesystem.validator import PathValidator

@pytest.fixture()
def sandbox(tmp_path: Path) -> Path:
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "a.txt").write_text("A", encoding="utf-8")
    (docs / "b.txt").write_text("B"*10, encoding="utf-8")
    (docs / "c.md").write_text("C", encoding="utf-8")
    (docs / ".hidden").write_text("secret", encoding="utf-8")
    (docs / "sub").mkdir()
    return tmp_path

@pytest.fixture()
def validator(sandbox: Path) -> PathValidator:
    root = AllowedRoot(path=sandbox / "docs", readable=True)
    return PathValidator(roots=[root])

@pytest.fixture()
def tool(validator: PathValidator) -> FilesystemTool:
    return FilesystemTool(validator=validator)

def _list_plan(path: str, parameters: dict = None) -> Plan:
    params = {"path": path}
    if parameters:
        params.update(parameters)
    return Plan(
        intent="list_directory",
        tool="filesystem",
        parameters=params,
    )

def test_list_valid_directory(sandbox: Path, tool: FilesystemTool):
    plan = _list_plan(str(sandbox / "docs"))
    result = tool.execute(plan)
    assert result.success is True
    contents = result.data["directory_contents"]
    assert len(contents) == 4 # a.txt, b.txt, c.md, sub (.hidden excluded by default)

def test_list_not_a_directory(sandbox: Path, tool: FilesystemTool):
    plan = _list_plan(str(sandbox / "docs" / "a.txt"))
    result = tool.execute(plan)
    assert result.success is False
    assert "not a directory" in result.message

def test_list_hidden_files(sandbox: Path, tool: FilesystemTool):
    plan = _list_plan(str(sandbox / "docs"), parameters={"show_hidden": True})
    result = tool.execute(plan)
    assert result.success is True
    contents = result.data["directory_contents"]
    assert len(contents) == 5
    names = [c["name"] for c in contents]
    assert ".hidden" in names

def test_filter_extension(sandbox: Path, tool: FilesystemTool):
    plan = _list_plan(str(sandbox / "docs"), parameters={"filter_ext": ".txt"})
    result = tool.execute(plan)
    assert result.success is True
    contents = result.data["directory_contents"]
    names = [c["name"] for c in contents]
    assert "a.txt" in names
    assert "b.txt" in names
    assert "c.md" not in names
    assert "sub" in names # directories are kept unless filtered

def test_sort_by_size(sandbox: Path, tool: FilesystemTool):
    plan = _list_plan(str(sandbox / "docs"), parameters={"sort_by": "size", "sort_desc": True})
    result = tool.execute(plan)
    contents = result.data["directory_contents"]
    assert contents[0]["name"] == "b.txt" # size 10
    assert contents[1]["name"] == "a.txt" # size 1 (or sub which is size 0)

def test_file_metadata(sandbox: Path, tool: FilesystemTool):
    plan = _list_plan(str(sandbox / "docs"))
    result = tool.execute(plan)
    contents = result.data["directory_contents"]
    b_file = next(c for c in contents if c["name"] == "b.txt")
    assert b_file["size"] == 10
    assert b_file["extension"] == ".txt"
    assert b_file["is_directory"] is False
    assert b_file["modified_at"] > 0


def test_list_message_separates_folders_and_files(sandbox: Path, tool: FilesystemTool):
    result = tool.execute(_list_plan(str(sandbox / "docs")))
    assert result.success is True
    assert "**Folders (1):**" in result.message
    assert "`sub/`" in result.message
    assert "**Files (3):**" in result.message
    for name in ("a.txt", "b.txt", "c.md"):
        assert name in result.message


def test_list_empty_directory(tmp_path: Path):
    empty_dir = tmp_path / "empty_folder"
    empty_dir.mkdir()
    tool = FilesystemTool(validator=PathValidator(roots=[AllowedRoot(path=empty_dir, readable=True)]))
    result = tool.execute(_list_plan(str(empty_dir)))
    assert result.success is True
    assert result.data["total_count"] == 0
    assert "empty (0 items)" in result.message.lower()


def test_list_directory_with_spaces_unicode_and_long_names(tmp_path: Path):
    spaced = tmp_path / "My Project Folder"
    spaced.mkdir()
    unicode_name = "résumé_日本語.txt"
    long_name = "long_filename_" + ("x" * 100) + ".log"
    (spaced / unicode_name).write_text("hi", encoding="utf-8")
    (spaced / long_name).write_text("log", encoding="utf-8")
    (spaced / "sub dir").mkdir()

    tool = FilesystemTool(validator=PathValidator(roots=[AllowedRoot(path=spaced, readable=True)]))
    result = tool.execute(_list_plan(str(spaced)))
    assert result.success is True
    assert unicode_name in result.message
    assert long_name in result.message
    assert "sub dir/" in result.message


def test_list_large_directory_pagination(tmp_path: Path):
    big = tmp_path / "big_dir"
    big.mkdir()
    for idx in range(25):
        (big / f"item_{idx:03d}.txt").write_text("x", encoding="utf-8")

    tool = FilesystemTool(validator=PathValidator(roots=[AllowedRoot(path=big, readable=True)]))
    page1 = tool.execute(_list_plan(str(big), parameters={"limit": 10, "offset": 0}))
    assert page1.success is True
    assert page1.data["total_count"] == 25
    assert page1.data["truncated"] is True
    assert len(page1.data["directory_contents"]) == 10
    assert "Showing 10 of 25 items" in page1.message

    page2 = tool.execute(_list_plan(str(big), parameters={"limit": 20, "offset": 10}))
    assert page2.success is True
    assert len(page2.data["directory_contents"]) == 15
    assert "item_024.txt" in page2.message


def test_list_missing_directory(sandbox: Path, tool: FilesystemTool):
    result = tool.execute(_list_plan(str(sandbox / "docs" / "does_not_exist")))
    assert result.success is False
    assert "not a directory" in result.message.lower() or "not exist" in result.message.lower()


def test_list_permission_denied_directory(sandbox: Path, tool: FilesystemTool):
    with patch("pathlib.Path.iterdir", side_effect=PermissionError("Access denied")):
        result = tool.execute(_list_plan(str(sandbox / "docs")))
    assert result.success is False
    assert "permission denied" in result.message.lower()


def test_list_outside_approved_roots_rejected(tmp_path: Path):
    approved = tmp_path / "approved"
    outside = tmp_path / "outside"
    approved.mkdir()
    outside.mkdir()
    tool = FilesystemTool(validator=PathValidator(roots=[AllowedRoot(path=approved, readable=True)]))
    result = tool.execute(_list_plan(str(outside)))
    assert result.success is False


def test_end_to_end_assistant_controller_list_12_items(tmp_path: Path):
    from app.archon.authority import ArchonAuthority
    from app.controller.assistant_controller import AssistantController
    from app.tools.filesystem.sandbox import SandboxConfig

    ws = tmp_path / "desktop_cat"
    ws.mkdir()
    expected_folders = ["assets", "sprites", "tests"]
    expected_files = [
        "README.md",
        "main.py",
        "config.json",
        "requirements.txt",
        "cat_engine.py",
        "physics.py",
        "tray.py",
        "theme.qss",
        "LICENSE",
    ]
    for d in expected_folders:
        (ws / d).mkdir()
    for f in expected_files:
        (ws / f).write_text("data", encoding="utf-8")

    sandbox = SandboxConfig(tmp_path / "sandbox.json")
    sandbox.add_root(ws, readable=True)
    authority = ArchonAuthority(sandbox)
    ctrl = AssistantController(authority=authority)

    response = ctrl.process_message(f"List files in {ws}")
    assert "12 items found" in response
    for name in expected_folders + expected_files:
        assert name in response, f"Missing entry '{name}' in final response"
