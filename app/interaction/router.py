"""InteractionRouter: routes DIRECT, RULE, CHAT, and SESSION requests without executing tools."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

from app.interaction.parser import CommandParser, ParseError, ParsedCommand
from app.interaction.resolver import CapabilityResolver
from app.models.plan import Plan
from app.planner.planner import Planner
from app.policy.rules import get_default_registry
from app.quiz.classifier import is_document_target
from app.registry.store import ManifestRegistry


class InteractionMode(str, Enum):
    """Execution routing mode for a user request."""

    DIRECT = "DIRECT"
    RULE = "RULE"
    CHAT = "CHAT"
    SESSION = "SESSION"


@dataclass(frozen=True, slots=True)
class RoutedRequest:
    """Result of routing user input (never executes tools)."""

    mode: InteractionMode
    raw: str
    parsed: ParsedCommand | None = None
    plan: Plan | None = None
    error: ParseError | None = None
    session_action: str | None = None


class InteractionRouter:
    """Routes slash commands directly to Plans and natural language to Planner."""

    def __init__(
        self,
        registry: ManifestRegistry | None = None,
        planner: Planner | None = None,
    ) -> None:
        self._registry = registry or get_default_registry()
        self._planner = planner or Planner()
        self._parser = CommandParser()
        self._resolver = CapabilityResolver()

    def route(
        self,
        text: str,
        context: dict[str, Any] | None = None,
    ) -> RoutedRequest:
        if (text or "").lstrip().startswith("/"):
            parsed = self._parser.parse(text, self._registry)
            if isinstance(parsed, ParseError):
                return RoutedRequest(
                    mode=InteractionMode.DIRECT,
                    raw=text,
                    error=parsed,
                )

            if parsed.name in ("help", "recent", "reset", "workspace"):
                return RoutedRequest(
                    mode=InteractionMode.SESSION,
                    raw=text,
                    parsed=parsed,
                    session_action=parsed.name,
                )

            if parsed.name == "quiz":
                if not parsed.args or not is_document_target(parsed.args[0]):
                    return RoutedRequest(
                        mode=InteractionMode.SESSION,
                        raw=text,
                        parsed=parsed,
                        session_action="quiz",
                    )

            resolved = self._resolver.resolve(parsed, self._registry, context=context)
            if isinstance(resolved, ParseError):
                return RoutedRequest(
                    mode=InteractionMode.DIRECT,
                    raw=text,
                    parsed=parsed,
                    error=resolved,
                )

            return RoutedRequest(
                mode=InteractionMode.DIRECT,
                raw=text,
                parsed=parsed,
                plan=resolved,
            )

        plan = self._planner.create_plan(text)
        mode = (
            InteractionMode.CHAT
            if getattr(plan, "intent", None) == "chat"
            and len(getattr(plan, "steps", ()) or ()) <= 1
            else InteractionMode.RULE
        )
        return RoutedRequest(mode=mode, raw=text, plan=plan)
