"""Immutable capability manifest models and strict JSON schema validation."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

from app.policy.risk import RiskLevel

_ALLOWED_MANIFEST_KEYS: frozenset[str] = frozenset(
    {"name", "tool", "operations", "source", "version", "description", "scopes"}
)
_REQUIRED_MANIFEST_KEYS: frozenset[str] = frozenset({"name", "tool", "operations"})

_ALLOWED_OPERATION_KEYS: frozenset[str] = frozenset(
    {
        "intent",
        "risk",
        "confirmation",
        "allowed",
        "implemented",
        "params_schema",
        "description",
        "extra_tools",
        "slash_name",
        "ui_group",
        "ui_label",
        "ui_aliases",
    }
)
_REQUIRED_OPERATION_KEYS: frozenset[str] = frozenset({"intent", "risk", "confirmation"})


class ManifestValidationError(ValueError):
    """Raised when a capability manifest fails schema or field validation."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class ManifestSource(str, Enum):
    """Origin category of a capability manifest."""

    BUILTIN = "builtin"
    USER = "user"
    APP = "app"
    FOLDER = "folder"


def _require_non_empty_str(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ManifestValidationError(f"Field '{field_name}' must be a non-empty string.")
    return value.strip()


def _require_strict_bool(value: Any, field_name: str) -> bool:
    """Require an actual JSON/Python boolean (never coerce strings/ints like 'false' or 1)."""
    if not isinstance(value, bool):
        raise ManifestValidationError(
            f"Field '{field_name}' must be a boolean, got {type(value).__name__}."
        )
    return value


def _parse_risk_level(value: Any) -> RiskLevel:
    if isinstance(value, RiskLevel):
        return value
    if isinstance(value, str):
        normalized = value.strip().upper()
        try:
            return RiskLevel(normalized)
        except ValueError as exc:
            raise ManifestValidationError(
                f"Invalid risk level '{value}'; expected one of LOW, MEDIUM, HIGH, CRITICAL."
            ) from exc
    raise ManifestValidationError(
        f"Field 'risk' must be a RiskLevel or string, got {type(value).__name__}."
    )


def _require_str_tuple(value: Any, field_name: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)):
        raise ManifestValidationError(f"Field '{field_name}' must be a list or tuple of strings.")
    items: list[str] = []
    for item in value:
        items.append(_require_non_empty_str(item, f"{field_name}[]"))
    return tuple(items)


def _normalize_command_token(value: Any, field_name: str) -> str:
    raw = _require_non_empty_str(value, field_name)
    cleaned = raw.lstrip("/").strip().lower()
    if not cleaned or any(ch.isspace() for ch in cleaned):
        raise ManifestValidationError(
            f"Field '{field_name}' must be a single command token without whitespace, got {value!r}."
        )
    return cleaned


@dataclass(frozen=True, slots=True)
class OperationSpec:
    """Authoritative security & capability specification for one intent."""

    intent: str
    risk: RiskLevel
    confirmation: bool
    allowed: bool = True
    implemented: bool = False
    params_schema: Mapping[str, Any] = field(default_factory=dict)
    description: str = ""
    extra_tools: tuple[str, ...] = field(default_factory=tuple)
    slash_name: str | None = None
    ui_group: str | None = None
    ui_label: str | None = None
    ui_aliases: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        cleaned_intent = _require_non_empty_str(self.intent, "intent")
        parsed_risk = _parse_risk_level(self.risk)
        conf = _require_strict_bool(self.confirmation, "confirmation")
        allowed = _require_strict_bool(self.allowed, "allowed")
        impl = _require_strict_bool(self.implemented, "implemented")

        if not isinstance(self.params_schema, Mapping):
            raise ManifestValidationError("Field 'params_schema' must be a mapping/object.")
        for key in self.params_schema:
            if not isinstance(key, str) or not key.strip():
                raise ManifestValidationError("All 'params_schema' keys must be non-empty strings.")

        if not isinstance(self.description, str):
            raise ManifestValidationError("Field 'description' must be a string.")

        extras = tuple(
            dict.fromkeys(_require_non_empty_str(t, "extra_tools[]") for t in self.extra_tools)
        )

        cleaned_slash = (
            _normalize_command_token(self.slash_name, "slash_name")
            if self.slash_name is not None
            else None
        )
        cleaned_group = (
            _require_non_empty_str(self.ui_group, "ui_group")
            if self.ui_group is not None
            else None
        )
        cleaned_label = (
            _require_non_empty_str(self.ui_label, "ui_label")
            if self.ui_label is not None
            else None
        )
        if isinstance(self.ui_aliases, (str, bytes)) or not isinstance(self.ui_aliases, (list, tuple)):
            raise ManifestValidationError("Field 'ui_aliases' must be a list or tuple of strings.")
        normalized_aliases: list[str] = []
        seen_aliases: set[str] = set()
        for alias in self.ui_aliases:
            tok = _normalize_command_token(alias, "ui_aliases[]")
            if cleaned_slash is not None and tok == cleaned_slash:
                raise ManifestValidationError(
                    f"Operation '{cleaned_intent}' duplicates slash_name '{cleaned_slash}' in ui_aliases."
                )
            if tok in seen_aliases:
                raise ManifestValidationError(
                    f"Operation '{cleaned_intent}' contains duplicate alias '{tok}'."
                )
            seen_aliases.add(tok)
            normalized_aliases.append(tok)

        object.__setattr__(self, "intent", cleaned_intent)
        object.__setattr__(self, "risk", parsed_risk)
        object.__setattr__(self, "confirmation", conf)
        object.__setattr__(self, "allowed", allowed)
        object.__setattr__(self, "implemented", impl)
        object.__setattr__(self, "params_schema", MappingProxyType(dict(self.params_schema)))
        object.__setattr__(self, "extra_tools", extras)
        object.__setattr__(self, "slash_name", cleaned_slash)
        object.__setattr__(self, "ui_group", cleaned_group)
        object.__setattr__(self, "ui_label", cleaned_label)
        object.__setattr__(self, "ui_aliases", tuple(normalized_aliases))


@dataclass(frozen=True, slots=True)
class CapabilityManifest:
    """Immutable manifest declaring operations owned by a single tool domain."""

    name: str
    tool: str
    operations: tuple[OperationSpec, ...]
    source: ManifestSource = ManifestSource.BUILTIN
    version: str = "1.0.0"
    description: str = ""
    scopes: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        cleaned_name = _require_non_empty_str(self.name, "name")
        cleaned_tool = _require_non_empty_str(self.tool, "tool")
        if not isinstance(self.source, ManifestSource):
            try:
                src = ManifestSource(str(self.source).strip().lower())
            except ValueError as exc:
                raise ManifestValidationError(f"Invalid manifest source: {self.source!r}") from exc
        else:
            src = self.source

        cleaned_version = _require_non_empty_str(self.version, "version")
        if not isinstance(self.description, str):
            raise ManifestValidationError("Field 'description' must be a string.")

        if isinstance(self.operations, (str, bytes)) or not isinstance(self.operations, (list, tuple)):
            raise ManifestValidationError("Field 'operations' must be a sequence of OperationSpec.")
        ops = tuple(self.operations)
        if not ops:
            raise ManifestValidationError("Manifest 'operations' must not be empty.")

        seen_intents: set[str] = set()
        for op in ops:
            if not isinstance(op, OperationSpec):
                raise ManifestValidationError("Each operation entry must be an OperationSpec.")
            if op.intent in seen_intents:
                raise ManifestValidationError(
                    f"Manifest '{cleaned_name}' contains duplicate intent '{op.intent}'."
                )
            seen_intents.add(op.intent)

        scopes = _require_str_tuple(list(self.scopes), "scopes")

        object.__setattr__(self, "name", cleaned_name)
        object.__setattr__(self, "tool", cleaned_tool)
        object.__setattr__(self, "operations", ops)
        object.__setattr__(self, "source", src)
        object.__setattr__(self, "version", cleaned_version)
        object.__setattr__(self, "scopes", scopes)


def _parse_operation_dict(raw_op: Any) -> OperationSpec:
    if not isinstance(raw_op, Mapping):
        raise ManifestValidationError("Each entry in 'operations' must be a JSON object.")

    keys = set(raw_op.keys())
    unknown = sorted(keys - _ALLOWED_OPERATION_KEYS)
    if unknown:
        raise ManifestValidationError(
            f"Unknown field(s) in operation specification: {', '.join(unknown)}"
        )

    missing = sorted(_REQUIRED_OPERATION_KEYS - keys)
    if missing:
        raise ManifestValidationError(
            f"Missing required field(s) in operation specification: {', '.join(missing)}"
        )

    extra_tools = _require_str_tuple(raw_op.get("extra_tools"), "extra_tools")
    ui_aliases = _require_str_tuple(raw_op.get("ui_aliases"), "ui_aliases")

    return OperationSpec(
        intent=raw_op["intent"],
        risk=raw_op["risk"],
        confirmation=raw_op["confirmation"],
        allowed=raw_op["allowed"] if "allowed" in raw_op else True,
        implemented=raw_op["implemented"] if "implemented" in raw_op else False,
        params_schema=raw_op["params_schema"] if "params_schema" in raw_op else {},
        description=raw_op["description"] if "description" in raw_op else "",
        extra_tools=extra_tools,
        slash_name=raw_op.get("slash_name"),
        ui_group=raw_op.get("ui_group"),
        ui_label=raw_op.get("ui_label"),
        ui_aliases=ui_aliases,
    )


def load_manifest_from_dict(
    data: Mapping[str, Any],
    *,
    source: ManifestSource = ManifestSource.USER,
) -> CapabilityManifest:
    """Validate and construct a CapabilityManifest from a parsed JSON mapping."""
    if not isinstance(data, Mapping):
        raise ManifestValidationError("Manifest root must be a JSON object.")

    keys = set(data.keys())
    unknown = sorted(keys - _ALLOWED_MANIFEST_KEYS)
    if unknown:
        raise ManifestValidationError(
            f"Unknown top-level field(s) in manifest: {', '.join(unknown)}"
        )

    missing = sorted(_REQUIRED_MANIFEST_KEYS - keys)
    if missing:
        raise ManifestValidationError(
            f"Missing required top-level field(s) in manifest: {', '.join(missing)}"
        )

    if "source" in data and data["source"] != source.value:
        raise ManifestValidationError(
            f"Manifest 'source' ({data['source']!r}) cannot override expected source '{source.value}'."
        )

    raw_ops = data["operations"]
    if not isinstance(raw_ops, list) or not raw_ops:
        raise ManifestValidationError("Field 'operations' must be a non-empty JSON array.")

    operations = tuple(_parse_operation_dict(op) for op in raw_ops)
    scopes = _require_str_tuple(data.get("scopes"), "scopes")

    return CapabilityManifest(
        name=data["name"],
        tool=data["tool"],
        operations=operations,
        source=source,
        version=data.get("version", "1.0.0"),
        description=data.get("description", ""),
        scopes=scopes,
    )


def load_manifest_file(
    path: Path | str,
    *,
    source: ManifestSource = ManifestSource.USER,
) -> CapabilityManifest:
    """Read, parse, and strictly validate a capability manifest JSON file."""
    file_path = Path(path)
    try:
        raw_text = file_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ManifestValidationError(f"Unable to read manifest '{file_path}': {exc}") from exc

    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ManifestValidationError(f"Malformed JSON in manifest '{file_path}': {exc}") from exc

    return load_manifest_from_dict(payload, source=source)
