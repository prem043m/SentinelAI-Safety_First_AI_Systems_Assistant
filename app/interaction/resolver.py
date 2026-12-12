"""Deterministic resolution of parsed slash commands to execution Plans."""

from __future__ import annotations

from typing import Any

from app.interaction.parser import ParseError, ParsedCommand
from app.models.plan import Plan, PlanStep
from app.registry.store import ManifestRegistry

_TOOL_PRIORITY = ("filesystem", "application", "clipboard", "browser", "terminal", "llm")


def _select_tool(tools: frozenset[str]) -> str:
    for preferred in _TOOL_PRIORITY:
        if preferred in tools:
            return preferred
    return next(iter(sorted(tools)))


class CapabilityResolver:
    """Resolves a ParsedCommand into an inert Plan via ManifestRegistry."""

    def resolve(
        self,
        parsed: ParsedCommand,
        registry: ManifestRegistry,
        context: dict[str, Any] | None = None,
    ) -> Plan | ParseError:
        if parsed.name in ("help", "recent", "reset", "workspace"):
            return ParseError(
                f"Session command '/{parsed.name}' does not produce a tool plan.",
                code="SESSION_COMMAND",
                raw=parsed.raw,
            )

        if parsed.name in ("summarize", "quiz"):
            read_op = registry.operation("read_file")
            if read_op is None or not (read_op.allowed and read_op.implemented):
                return ParseError(
                    "File reading is currently unavailable.",
                    code="UNAVAILABLE",
                    raw=parsed.raw,
                )
            target_path = parsed.args[0]
            prompt = (
                f"Summarize the contents of {target_path}."
                if parsed.name == "summarize"
                else f"Create a short comprehension quiz based on {target_path}."
            )
            return Plan(
                steps=[
                    PlanStep(
                        id="step-1",
                        intent="read_file",
                        tool="filesystem",
                        parameters={"path": target_path},
                    ),
                    PlanStep(
                        id="step-2",
                        intent="chat",
                        tool="llm",
                        parameters={"prompt": prompt, "synthesis": True},
                        depends_on=["step-1"],
                    ),
                ]
            )

        if parsed.name in ("create", "edit", "delete"):
            return ParseError(
                f"Command '/{parsed.name}' is unavailable: coming with safe write support.",
                code="UNAVAILABLE",
                raw=parsed.raw,
            )

        if not parsed.intent:
            return ParseError(
                f"Command '/{parsed.name}' has no bound capability.",
                code="UNAVAILABLE",
                raw=parsed.raw,
            )

        op = registry.operation(parsed.intent)
        if op is None or not (op.allowed and op.implemented):
            return ParseError(
                f"Capability '/{parsed.name}' is currently unavailable.",
                code="UNAVAILABLE",
                raw=parsed.raw,
            )

        tools = registry.tools_for(op.intent)
        if not tools:
            return ParseError(
                f"No authorized tool bound to '{op.intent}'.",
                code="UNAVAILABLE",
                raw=parsed.raw,
            )
        tool = _select_tool(tools)
        params = self._build_parameters(op.intent, parsed, context)
        return Plan(intent=op.intent, tool=tool, parameters=params)

    @staticmethod
    def _build_parameters(
        intent: str,
        parsed: ParsedCommand,
        context: dict[str, Any] | None,
    ) -> dict[str, Any]:
        default_dir = str((context or {}).get("current_dir") or ".")

        if intent in ("read_file", "file_info"):
            return {"path": parsed.args[0]}
        if intent == "list_directory":
            return {"path": parsed.args[0] if parsed.args else default_dir}
        if intent == "search_files":
            params: dict[str, Any] = {
                "pattern": parsed.args[0],
                "path": parsed.args[1] if len(parsed.args) > 1 else default_dir,
            }
            if "depth" in parsed.flags:
                params["max_depth"] = parsed.flags["depth"]
            if "limit" in parsed.flags:
                params["max_results"] = parsed.flags["limit"]
            return params
        if intent == "open_application":
            return {"name": " ".join(parsed.args)}
        if intent == "write_clipboard":
            return {"text": " ".join(parsed.args)}
        if intent == "open_url":
            return {"url": parsed.args[0]}
        if intent == "search_web":
            return {"query": " ".join(parsed.args)}
        if intent == "where":
            return {"executable": parsed.args[0]}
        return {}
