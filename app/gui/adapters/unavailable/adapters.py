"""Honest UNAVAILABLE adapters for planned Phase 2–10 features.

These adapters never simulate unsupported functionality or fabricate results.
"""

from __future__ import annotations

from app.gui.adapters.ports import AdapterMode, AutomationRecipeDTO


class UnavailableAutomationAdapter:
    """Automation port for Phase 5 (Recipes, Habit Mining, Schedules)."""

    mode: AdapterMode = AdapterMode.UNAVAILABLE

    def list_recipes(self) -> list[AutomationRecipeDTO]:
        return []

    def unavailable_reason(self) -> str | None:
        return "Automations, saved recipes, and schedules arrive in Phase 5."
