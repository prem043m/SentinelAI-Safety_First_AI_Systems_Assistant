"""Deterministic classification of quiz targets (topic vs document) and NL quiz intents."""

from __future__ import annotations

import re

_DOCUMENT_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".md",
        ".markdown",
        ".txt",
        ".rst",
        ".py",
        ".json",
        ".yaml",
        ".yml",
        ".toml",
        ".csv",
        ".log",
        ".ini",
        ".cfg",
        ".html",
        ".htm",
        ".js",
        ".ts",
        ".java",
        ".cpp",
        ".c",
        ".go",
        ".rs",
        ".pdf",
        ".docx",
    }
)


def is_document_target(target: str) -> bool:
    """Return True if *target* looks like a file/document path rather than a topic."""
    text = (target or "").strip().strip("'\"")
    if not text:
        return False
    if "/" in text or "\\" in text or text.startswith("~"):
        return True
    if re.match(r"^[A-Za-z]:", text):
        return True
    if text.startswith(".") and len(text) > 1:
        return True
    dot_idx = text.rfind(".")
    if dot_idx > 0:
        ext = text[dot_idx:].lower()
        if ext in _DOCUMENT_EXTENSIONS:
            return True
    return False


def extract_natural_language_quiz_request(text: str) -> tuple[bool, str | None]:
    """Detect natural-language quiz requests and extract the topic or document target.

    Returns ``(is_quiz_request, target_or_none)``.
    """
    raw = (text or "").strip()
    if not raw or raw.startswith("/"):
        return False, None

    # Pattern 1: "Read <doc> and quiz me on it" / "Read <doc> and test my understanding"
    m_doc = re.match(
        r"^(?:please\s+)?read\s+[\"']?([^\s\"']+(?:\.[A-Za-z0-9]{1,8})?)[\"']?\s+and\s+"
        r"(?:quiz\s+me(?:\s+on\s+it)?|test\s+my\s+(?:understanding|knowledge)(?:\s+of\s+it)?)\s*[.?!]?$",
        raw,
        re.IGNORECASE,
    )
    if m_doc:
        return True, m_doc.group(1).strip()

    # Pattern 2: "Give me a <topic> quiz" / "Create a <topic> quiz" / "Start a quiz on <topic>"
    m_give = re.match(
        r"^(?:please\s+)?(?:give\s+me|create|start|generate|make)\s+(?:a|an)\s+(.+?)\s+quiz\s*[.?!]?$",
        raw,
        re.IGNORECASE,
    )
    if m_give:
        topic = m_give.group(1).strip()
        if topic.lower() not in ("short", "quick", "new", "comprehension"):
            return True, topic
        return True, None

    # Pattern 3: "Quiz me on <topic/doc>" / "Test my understanding of <topic/doc>"
    m_on = re.match(
        r"^(?:please\s+)?(?:quiz\s+me\s+(?:on|about)|test\s+my\s+(?:understanding|knowledge)\s+(?:of|on|about)|"
        r"(?:give\s+me|start|create)\s+(?:a\s+)?quiz\s+(?:on|about|for|from))\s+(.+?)\s*[.?!]?$",
        raw,
        re.IGNORECASE,
    )
    if m_on:
        target = m_on.group(1).strip().strip("\"'")
        # Strip leading "the architecture described in " -> keep document/topic if present
        target = re.sub(r"^(?:the\s+)?(?:document|file)\s+", "", target, flags=re.IGNORECASE).strip()
        return True, target or None

    # Pattern 4: Bare "quiz me" / "start a quiz"
    if re.match(r"^(?:please\s+)?(?:quiz\s+me|start\s+(?:a\s+)?quiz)\s*[.?!]?$", raw, re.IGNORECASE):
        return True, None

    return False, None
