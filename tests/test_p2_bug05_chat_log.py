"""Regression test suite for P2 Stage 2: BUG-05.

Verifies:
1. get_debug_prompt_path returns an absolute path rooted at the project directory.
2. get_debug_prompt_path respects SENTINELAI_DEBUG_PROMPT_PATH environment variable override.
3. ChatTool writes prompt to the resolved absolute path without relying on bare cwd.
4. ChatTool handles filesystem write failures gracefully (no unhandled exceptions).
"""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from app.context.manager import ContextManager
from app.llm.service import LLMService
from app.models.plan import Plan
from app.tools.chat.tool import ChatTool, get_debug_prompt_path


class MockLLM(LLMService):
    def __init__(self, response: str = "mock response") -> None:
        self.response = response

    def generate(self, prompt: str) -> str:
        return self.response


class TestBUG05ChatLogPath:
    """BUG-05: Non-bare log path handling in ChatTool."""

    def test_default_debug_prompt_path_is_absolute(self) -> None:
        """Verify the default debug prompt path is an absolute path ending in logs/last_prompt.txt."""
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SENTINELAI_DEBUG_PROMPT_PATH", None)
            path = get_debug_prompt_path()

        assert path.is_absolute()
        assert path.name == "last_prompt.txt"
        assert path.parent.name == "logs"

    def test_debug_prompt_path_env_override(self, tmp_path: Path) -> None:
        """Verify SENTINELAI_DEBUG_PROMPT_PATH overrides the default destination."""
        custom_file = tmp_path / "custom_logs" / "prompt.log"
        with patch.dict(os.environ, {"SENTINELAI_DEBUG_PROMPT_PATH": str(custom_file)}):
            path = get_debug_prompt_path()

        assert path == custom_file.resolve()

    def test_chat_tool_writes_to_resolved_path(self, tmp_path: Path) -> None:
        """Verify ChatTool writes the prompt to the configured path."""
        target_file = tmp_path / "test_logs" / "last_prompt.txt"

        llm = MockLLM(response="Hello user!")
        cm = ContextManager()
        tool = ChatTool(llm=llm, context_manager=cm)
        plan = Plan(intent="chat", tool="llm", parameters={"prompt": "Hello"})

        with patch.dict(
            os.environ,
            {"SENTINELAI_DEBUG_PROMPT": "1", "SENTINELAI_DEBUG_PROMPT_PATH": str(target_file)},
        ):
            result = tool.execute(plan)

        assert result.success is True
        assert target_file.exists()
        assert "Hello" in target_file.read_text(encoding="utf-8")

    def test_chat_tool_gracefully_handles_write_permission_error(self, tmp_path: Path) -> None:
        """Verify ChatTool completes chat execution even if writing debug prompt fails."""
        llm = MockLLM(response="Hello user!")
        cm = ContextManager()
        tool = ChatTool(llm=llm, context_manager=cm)
        plan = Plan(intent="chat", tool="llm", parameters={"prompt": "Hello"})

        with patch("pathlib.Path.mkdir", side_effect=PermissionError("Read only")), \
             patch("pathlib.Path.write_text", side_effect=PermissionError("Read only")):
            result = tool.execute(plan)

        # Must NOT raise, chat tool must still return success
        assert result.success is True
        assert result.message == "Hello user!"
