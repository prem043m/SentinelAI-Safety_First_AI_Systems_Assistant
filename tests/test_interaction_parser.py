"""Phase 1.5-B tests for CommandParser."""

from __future__ import annotations

import pytest

from app.interaction.parser import CommandParser, ParseError, ParsedCommand
from app.registry.store import ManifestRegistry


@pytest.fixture()
def registry() -> ManifestRegistry:
    return ManifestRegistry(load_user_manifests=False)


def test_parse_slash_commands_with_quotes_spaces_and_flags(registry: ManifestRegistry) -> None:
    parser = CommandParser()

    p_read = parser.parse('/read "My Notes.md"', registry)
    assert isinstance(p_read, ParsedCommand)
    assert p_read.name == "read"
    assert p_read.intent == "read_file"
    assert p_read.args == ("My Notes.md",)

    p_find = parser.parse('/find "*.py" docs --depth 2 --limit 10', registry)
    assert isinstance(p_find, ParsedCommand)
    assert p_find.name == "find"
    assert p_find.intent == "search_files"
    assert p_find.args == ("*.py", "docs")
    assert p_find.flags == {"depth": 2, "limit": 10}


def test_parse_aliases_and_session_commands(registry: ManifestRegistry) -> None:
    parser = CommandParser()

    p_cat = parser.parse("/cat README.md", registry)
    assert isinstance(p_cat, ParsedCommand)
    assert p_cat.name == "read"
    assert p_cat.intent == "read_file"

    p_ws = parser.parse("/workspace remove", registry)
    assert isinstance(p_ws, ParsedCommand)
    assert p_ws.name == "workspace"
    assert p_ws.args == ("remove",)


def test_parse_rejects_missing_args_bad_flags_and_unclosed_quotes(registry: ManifestRegistry) -> None:
    parser = CommandParser()

    err_missing = parser.parse("/read", registry)
    assert isinstance(err_missing, ParseError)
    assert err_missing.code == "MISSING_ARG"

    err_flag = parser.parse("/find notes --depth abc", registry)
    assert isinstance(err_flag, ParseError)
    assert err_flag.code == "INVALID_FLAG"

    err_quote = parser.parse('/read "unclosed.txt', registry)
    assert isinstance(err_quote, ParseError)
    assert err_quote.code == "SYNTAX_ERROR"


@pytest.mark.parametrize(
    "bad_cmd",
    [
        "/read ../secret.txt",
        "/read ..\\secret.txt",
        "/ls foo/../bar",
        "/info notes.txt\x00.exe",
    ],
)
def test_parse_rejects_path_traversal_and_null_bytes(registry: ManifestRegistry, bad_cmd: str) -> None:
    res = CommandParser().parse(bad_cmd, registry)
    assert isinstance(res, ParseError)
    assert res.code == "SECURITY_TRAVERSAL"
