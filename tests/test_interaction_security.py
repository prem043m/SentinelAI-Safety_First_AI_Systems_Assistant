"""Phase 1.5-B security tests: DIRECT commands never bypass Aegis Policy or Archon Sandbox."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from app.archon.authority import ArchonAuthority
from app.context.manager import ContextManager
from app.controller.assistant_controller import AssistantController
from app.core.history import ExecutionHistory
from app.policy.engine import PolicyEngine
from app.tools.executor import ToolExecutor
from app.tools.filesystem.sandbox import SandboxConfig
from app.tools.registry import create_default_registry


def _build_controller(tmp_path: Path) -> tuple[AssistantController, Path, Path]:
    approved = tmp_path / "approved"
    outside = tmp_path / "outside"
    approved.mkdir()
    outside.mkdir()
    (approved / "ok.txt").write_text("allowed content", encoding="utf-8")
    (outside / "secret.txt").write_text("blocked secret", encoding="utf-8")

    sandbox = SandboxConfig(persistence_path=tmp_path / "sandbox.json")
    sandbox.add_root(approved, readable=True, writable=False, deletable=False)
    authority = ArchonAuthority(sandbox=sandbox)

    cm = ContextManager()
    tools = create_default_registry(context_manager=cm, authority=authority)
    ctrl = AssistantController(
        policy=PolicyEngine(),
        executor=ToolExecutor(tools),
        context_manager=cm,
        history=ExecutionHistory(),
        authority=authority,
    )
    return ctrl, approved, outside


def test_direct_command_bypasses_planner_only_and_enforces_aegis_confirmation(tmp_path: Path) -> None:
    ctrl, _, _ = _build_controller(tmp_path)

    with patch.object(ctrl.planner, "create_plan", side_effect=AssertionError("Planner must not run for DIRECT")):
        with patch("app.tools.clipboard.tool._write_clipboard_text") as mock_clip:
            resp = ctrl.process_message("/copy hello_sentinel")
            assert "Confirmation required" in resp
            assert ctrl.context_manager.pending_confirmation is not None
            mock_clip.assert_not_called()

            res2 = ctrl.process_message("yes")
            assert "Copied" in res2 or "clipboard" in res2.lower()
            mock_clip.assert_called_once_with("hello_sentinel")


def test_direct_filesystem_commands_enforce_archon_sandbox(tmp_path: Path) -> None:
    ctrl, approved, outside = _build_controller(tmp_path)

    ok_res = ctrl.process_message(f'/read "{approved / "ok.txt"}"')
    assert "Successfully read" in ok_res
    assert "allowed content" in ctrl.context_manager.artifact_store.list_all()[-1].content

    denied_res = ctrl.process_message(f'/read "{outside / "secret.txt"}"')
    assert "blocked secret" not in denied_res

    traversal_res = ctrl.process_message(f'/read "{approved / ".." / "outside" / "secret.txt"}"')
    assert "blocked secret" not in traversal_res
    assert "traversal" in traversal_res.lower()
