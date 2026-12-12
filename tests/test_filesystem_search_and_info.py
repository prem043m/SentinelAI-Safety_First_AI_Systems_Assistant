"""Phase 1.5-B Task B2 tests: bounded read-only search_files and file_info via Archon."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.archon.authority import ArchonAuthority
from app.models.plan import Plan
from app.policy.risk import RiskLevel
from app.registry.store import ManifestRegistry
from app.tools.filesystem.config import AllowedRoot
from app.tools.filesystem.sandbox import SandboxConfig
from app.tools.filesystem.tool import FilesystemTool


def _make_fs_tool(root_dir: Path) -> FilesystemTool:
    sandbox = SandboxConfig(persistence_path=root_dir / ".sandbox_test.json")
    sandbox.add_root(root_dir, readable=True, writable=False, deletable=False)
    return FilesystemTool(authority=ArchonAuthority(sandbox=sandbox))


def test_file_info_returns_file_info_fields_within_approved_root(tmp_path: Path) -> None:
    sample = tmp_path / "notes.md"
    sample.write_text("# Notes\nHello", encoding="utf-8")
    tool = _make_fs_tool(tmp_path)

    res = tool.execute(Plan(intent="file_info", tool="filesystem", parameters={"path": str(sample)}))
    assert res.success is True
    info = res.data["file_info"]
    assert info["name"] == "notes.md"
    assert info["path"] == str(sample.resolve())
    assert info["size"] == sample.stat().st_size
    assert info["extension"] == ".md"
    assert info["is_directory"] is False
    assert isinstance(info["modified_at"], float)


def test_search_files_finds_matches_with_depth_and_result_caps(tmp_path: Path) -> None:
    (tmp_path / "alpha.txt").write_text("a", encoding="utf-8")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "alpha_sub.txt").write_text("b", encoding="utf-8")
    deep = sub / "deep"
    deep.mkdir()
    (deep / "alpha_deep.txt").write_text("c", encoding="utf-8")
    (tmp_path / ".hidden_alpha.txt").write_text("secret", encoding="utf-8")

    tool = _make_fs_tool(tmp_path)

    # Depth 1 includes sub/alpha_sub.txt but not sub/deep/alpha_deep.txt
    res_depth = tool.execute(
        Plan(
            intent="search_files",
            tool="filesystem",
            parameters={"path": str(tmp_path), "pattern": "alpha", "max_depth": 1},
        )
    )
    assert res_depth.success is True
    names = {item["name"] for item in res_depth.data["matches"]}
    assert names == {"alpha.txt", "alpha_sub.txt"}
    assert ".hidden_alpha.txt" not in names

    # Result cap honored
    for i in range(6):
        (tmp_path / f"item_{i}.log").write_text("x", encoding="utf-8")
    res_cap = tool.execute(
        Plan(
            intent="search_files",
            tool="filesystem",
            parameters={"path": str(tmp_path), "pattern": "*.log", "max_results": 3},
        )
    )
    assert res_cap.success is True
    assert len(res_cap.data["matches"]) == 3


def test_search_files_and_file_info_refuse_outside_root_and_symlinks(tmp_path: Path) -> None:
    approved = tmp_path / "approved"
    outside = tmp_path / "outside"
    approved.mkdir()
    outside.mkdir()
    secret = outside / "secret.txt"
    secret.write_text("top secret", encoding="utf-8")

    tool = _make_fs_tool(approved)

    # Direct outside path denied
    r1 = tool.execute(Plan(intent="file_info", tool="filesystem", parameters={"path": str(secret)}))
    assert r1.success is False

    # Traversal denied
    r2 = tool.execute(
        Plan(
            intent="search_files",
            tool="filesystem",
            parameters={"path": str(approved / ".." / "outside"), "pattern": "secret"},
        )
    )
    assert r2.success is False

    # Symlink inside approved root pointing outside is never followed
    link_dir = approved / "escape_link"
    try:
        os.symlink(outside, link_dir, target_is_directory=True)
    except OSError:
        pytest.skip("Symlink creation requires elevated privileges on this Windows host")

    r3 = tool.execute(
        Plan(
            intent="search_files",
            tool="filesystem",
            parameters={"path": str(approved), "pattern": "secret"},
        )
    )
    assert r3.success is True
    assert r3.data["matches"] == []


def test_search_files_and_file_info_registered_in_manifest() -> None:
    reg = ManifestRegistry(load_user_manifests=False)
    for intent, slash in (("search_files", "find"), ("file_info", "info")):
        op = reg.operation(intent)
        assert op is not None
        assert op.allowed is True
        assert op.implemented is True
        assert op.risk is RiskLevel.LOW
        assert op.confirmation is False
        assert op.slash_name == slash
        assert reg.is_authorized_pair(intent, "filesystem")
        assert reg.lookup_slash(slash) is op
