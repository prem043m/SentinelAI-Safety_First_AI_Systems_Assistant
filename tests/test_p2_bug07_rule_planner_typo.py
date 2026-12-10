"""Regression test suite for P2 Stage 4: BUG-07.

Verifies:
1. RulePlanner URL regex does not embed 'gitub' directly in the pattern.
2. RulePlanner maps 'open github/user/repo' to https://github.com/user/repo.
3. RulePlanner maps 'open https://github.com/user/repo' to https://github.com/user/repo.
4. Command text normalization maps typo 'gitub' to 'github' via _normalize_command_text.
5. Typo 'open gitub/user/repo' correctly produces https://github.com/user/repo via normalization pipeline.
"""

from __future__ import annotations

import inspect
import pytest

from app.planner.rule_planner import RulePlanner


class TestBUG07RulePlannerTypo:
    """BUG-07: RulePlanner github regex typo remediation."""

    def test_regex_does_not_contain_embedded_gitub(self) -> None:
        """Verify the source code of RulePlanner does not embed gitub in URL regex."""
        source = inspect.getsource(RulePlanner._plan_single_request)
        # Verify the github regex does not contain (?:gitub|github)
        assert "(?:gitub|github)" not in source
        assert "github(?:" in source or "github" in source

    def test_open_github_shorthand(self) -> None:
        """Verify 'open github/user/repo' produces correct URL."""
        planner = RulePlanner()
        plan = planner.create_plan("open github/torvalds/linux")

        assert plan.intent == "open_url"
        assert plan.tool == "browser"
        assert plan.parameters.get("url") == "https://github.com/torvalds/linux"

    def test_open_github_full_url(self) -> None:
        """Verify 'open https://github.com/torvalds/linux' produces correct URL."""
        planner = RulePlanner()
        plan = planner.create_plan("open https://github.com/torvalds/linux")

        assert plan.intent == "open_url"
        assert plan.tool == "browser"
        assert plan.parameters.get("url") == "https://github.com/torvalds/linux"

    def test_command_text_normalization_corrects_gitub_typo(self) -> None:
        """Verify _normalize_command_text corrects 'gitub' to 'github'."""
        normalized = RulePlanner._normalize_command_text("open gitub/user/repo")
        assert "gitub" not in normalized
        assert "github" in normalized

    def test_typo_command_produces_correct_plan(self) -> None:
        """Verify 'open gitub/prem043m' resolves to https://github.com/prem043m via normalization."""
        planner = RulePlanner()
        plan = planner.create_plan("open gitub/prem043m")

        assert plan.intent == "open_url"
        assert plan.tool == "browser"
        assert plan.parameters.get("url") == "https://github.com/prem043m"
