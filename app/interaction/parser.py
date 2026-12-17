"""Quote-aware slash command parser with typed schemas and traversal checks."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.registry.store import ManifestRegistry

_SESSION_COMMANDS: frozenset[str] = frozenset({"help", "recent", "reset", "workspace"})
_WORKFLOW_SLASH_COMMANDS: frozenset[str] = frozenset({"summarize"})
_UNAVAILABLE_WRITE_COMMANDS: frozenset[str] = frozenset({"create", "edit", "delete"})


@dataclass(frozen=True, slots=True)
class ParsedCommand:
    """Structured representation of a parsed slash command."""

    name: str
    args: tuple[str, ...] = field(default_factory=tuple)
    flags: dict[str, Any] = field(default_factory=dict)
    raw: str = ""
    intent: str | None = None


@dataclass(frozen=True, slots=True)
class ParseError:
    """Deterministic parse or validation error for a slash command."""

    message: str
    code: str
    raw: str = ""


def _tokenize_command(text: str) -> list[str]:
    """Split a command string preserving quoted arguments and Windows backslashes."""
    tokens: list[str] = []
    current: list[str] = []
    quote_char: str | None = None
    in_token = False

    for ch in text:
        if quote_char is not None:
            if ch == quote_char:
                quote_char = None
            else:
                current.append(ch)
        elif ch in ('"', "'"):
            quote_char = ch
            in_token = True
        elif ch.isspace():
            if in_token:
                tokens.append("".join(current))
                current.clear()
                in_token = False
        else:
            current.append(ch)
            in_token = True

    if quote_char is not None:
        raise ValueError("Unclosed quote in command.")
    if in_token:
        tokens.append("".join(current))
    return tokens


def _has_traversal_or_null(token: str) -> bool:
    if "\x00" in token:
        return True
    normalized = token.replace("\\", "/")
    parts = [part for part in normalized.split("/") if part]
    return ".." in parts


class CommandParser:
    """Parses slash commands against ManifestRegistry command definitions."""

    def parse(self, text: str, registry: ManifestRegistry) -> ParsedCommand | ParseError:
        stripped = (text or "").strip()
        if not stripped.startswith("/"):
            return ParseError("Not a slash command.", code="NOT_COMMAND", raw=text)

        if "\x00" in stripped:
            return ParseError(
                "Null byte is not permitted in commands.",
                code="SECURITY_TRAVERSAL",
                raw=text,
            )

        body = stripped[1:].strip()
        if not body:
            return ParseError(
                "Empty command. Type /help for available commands.",
                code="EMPTY_COMMAND",
                raw=text,
            )

        try:
            tokens = _tokenize_command(body)
        except ValueError as exc:
            return ParseError(str(exc), code="SYNTAX_ERROR", raw=text)

        if not tokens:
            return ParseError(
                "Empty command. Type /help for available commands.",
                code="EMPTY_COMMAND",
                raw=text,
            )

        raw_cmd = tokens[0].lstrip("/").lower()
        rest = tokens[1:]

        positional: list[str] = []
        flags: dict[str, Any] = {}
        i = 0
        while i < len(rest):
            tok = rest[i]
            if _has_traversal_or_null(tok):
                return ParseError(
                    "Path traversal ('..') is not permitted.",
                    code="SECURITY_TRAVERSAL",
                    raw=text,
                )
            if tok in ("--depth", "--limit"):
                if i + 1 >= len(rest):
                    return ParseError(
                        f"Flag '{tok}' requires an integer value.",
                        code="INVALID_FLAG",
                        raw=text,
                    )
                val_str = rest[i + 1]
                try:
                    val = int(val_str)
                except ValueError:
                    return ParseError(
                        f"Flag '{tok}' must be an integer, got '{val_str}'.",
                        code="INVALID_FLAG",
                        raw=text,
                    )
                if tok == "--depth":
                    if val < 0:
                        return ParseError("--depth must be >= 0.", code="INVALID_FLAG", raw=text)
                    flags["depth"] = val
                else:
                    if val < 1:
                        return ParseError("--limit must be >= 1.", code="INVALID_FLAG", raw=text)
                    flags["limit"] = val
                i += 2
                continue
            if tok.startswith("--"):
                return ParseError(f"Unknown flag '{tok}'.", code="INVALID_FLAG", raw=text)
            positional.append(tok)
            i += 1

        # 1. Session & workflow meta-commands
        if raw_cmd in _SESSION_COMMANDS:
            if raw_cmd == "workspace" and (not positional or positional[0].lower() != "remove"):
                return ParseError(
                    "Usage: /workspace remove",
                    code="INVALID_ARGS",
                    raw=text,
                )
            return ParsedCommand(
                name=raw_cmd,
                args=tuple(positional),
                flags=flags,
                raw=text,
                intent=None,
            )

        if raw_cmd == "quiz":
            topic_or_path = " ".join(positional).strip()
            return ParsedCommand(
                name="quiz",
                args=(topic_or_path,) if topic_or_path else (),
                flags=flags,
                raw=text,
                intent="quiz",
            )

        if raw_cmd in _WORKFLOW_SLASH_COMMANDS:
            if not positional:
                return ParseError(
                    f"Usage: /{raw_cmd} <path>",
                    code="MISSING_ARG",
                    raw=text,
                )
            return ParsedCommand(
                name=raw_cmd,
                args=(positional[0],),
                flags=flags,
                raw=text,
                intent=raw_cmd,
            )

        # 2. Unavailable write commands
        if raw_cmd == "edit":
            return ParsedCommand(
                name="edit",
                args=tuple(positional),
                flags=flags,
                raw=text,
                intent="edit_file",
            )

        # 3. Registry-backed commands
        op = registry.lookup_slash(raw_cmd)
        if op is None:
            return ParseError(
                f"Unknown command '/{raw_cmd}'. Type /help for available commands.",
                code="UNKNOWN_COMMAND",
                raw=text,
            )

        canonical_name = op.slash_name or raw_cmd
        if canonical_name in _UNAVAILABLE_WRITE_COMMANDS:
            return ParsedCommand(
                name=canonical_name,
                args=tuple(positional),
                flags=flags,
                raw=text,
                intent=op.intent,
            )

        # Typed positional argument validation against schema
        if op.intent in ("read_file", "file_info", "open_url", "where") and not positional:
            return ParseError(
                f"Usage: /{canonical_name} <target>",
                code="MISSING_ARG",
                raw=text,
            )
        if op.intent == "search_files" and not positional:
            return ParseError(
                "Usage: /find <pattern> [path] [--depth N] [--limit N]",
                code="MISSING_ARG",
                raw=text,
            )
        if op.intent in ("open_application", "write_clipboard", "search_web") and not positional:
            return ParseError(
                f"Usage: /{canonical_name} <value>",
                code="MISSING_ARG",
                raw=text,
            )

        return ParsedCommand(
            name=canonical_name,
            args=tuple(positional),
            flags=flags,
            raw=text,
            intent=op.intent,
        )
