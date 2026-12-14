"""Topic and document-grounded quiz generation with strict structural validation."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.quiz.models import QuizQuestion, QuizSession

logger = logging.getLogger("SentinelAI.QuizGenerator")

_MAX_DOC_CHARS = 6000
_DEFAULT_QUESTION_COUNT = 4


class QuizGenerationError(RuntimeError):
    """Raised when a quiz cannot be safely or validly generated."""


_CURATED_TOPIC_BANK: dict[str, list[dict[str, Any]]] = {
    "python": [
        {
            "prompt": "Which Python data structure is immutable after creation?",
            "options": ["list", "dict", "tuple", "set"],
            "correct_index": 2,
            "explanation": "A tuple is immutable once created, whereas lists, dicts, and sets can be modified in place.",
        },
        {
            "prompt": "What does the `with` statement in Python guarantee for a context manager?",
            "options": [
                "It runs the block in a background thread",
                "It calls `__exit__` to clean up resources even if an exception occurs",
                "It caches the return value automatically",
                "It disables garbage collection inside the block",
            ],
            "correct_index": 1,
            "explanation": "Context managers guarantee `__exit__` is invoked on exit, ensuring deterministic cleanup.",
        },
        {
            "prompt": "What is the key difference between `is` and `==` in Python?",
            "options": [
                "`is` checks object identity; `==` checks value equality",
                "`is` is only for numbers; `==` is only for strings",
                "They are identical in all cases",
                "`==` checks memory address; `is` calls `__eq__`",
            ],
            "correct_index": 0,
            "explanation": "`is` compares memory identity (`id(a) == id(b)`), while `==` invokes value equality (`__eq__`).",
        },
        {
            "prompt": "Which keyword turns a Python function into a lazy generator?",
            "options": ["return", "async", "yield", "lambda"],
            "correct_index": 2,
            "explanation": "Using `yield` produces a generator function that yields values lazily on iteration.",
        },
    ],
    "sql": [
        {
            "prompt": "Which SQL clause filters groups after aggregation (such as `COUNT` or `SUM`)?",
            "options": ["WHERE", "HAVING", "ORDER BY", "DISTINCT"],
            "correct_index": 1,
            "explanation": "`WHERE` filters rows before grouping, whereas `HAVING` filters aggregated groups.",
        },
        {
            "prompt": "What does `INNER JOIN` return?",
            "options": [
                "All rows from the left table only",
                "Only rows with matching keys in both tables",
                "The Cartesian product of both tables",
                "All rows from both tables with NULLs",
            ],
            "correct_index": 1,
            "explanation": "`INNER JOIN` keeps only rows where the join condition matches in both tables.",
        },
        {
            "prompt": "Which constraint uniquely identifies each row in a table and cannot be NULL?",
            "options": ["FOREIGN KEY", "INDEX", "PRIMARY KEY", "CHECK"],
            "correct_index": 2,
            "explanation": "A `PRIMARY KEY` enforces uniqueness and non-nullability for every row.",
        },
    ],
}


def _parse_llm_questions(raw_text: str) -> list[QuizQuestion]:
    """Extract and validate a JSON array of QuizQuestion items from LLM output."""
    text = (raw_text or "").strip()
    if not text:
        return []
    # Reject code-generation responses (e.g. def test_..., import pytest)
    if re.search(r"\b(def\s+test_|import\s+pytest|class\s+Test)\b", text):
        return []

    match = re.search(r"\[[\s\S]*\]", text)
    if not match:
        return []
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []

    questions: list[QuizQuestion] = []
    for idx, item in enumerate(data[:6]):
        if not isinstance(item, dict):
            continue
        prompt = str(item.get("prompt") or item.get("question") or "").strip()
        options_raw = item.get("options")
        correct_idx = item.get("correct_index")
        explanation = str(item.get("explanation") or "").strip()
        if not prompt or not isinstance(options_raw, list) or len(options_raw) < 2:
            continue
        options = tuple(str(o).strip() for o in options_raw if str(o).strip())
        if len(options) < 2 or len(set(options)) < 2:
            continue
        if not isinstance(correct_idx, int) or not (0 <= correct_idx < len(options)):
            continue
        if not explanation:
            explanation = f"The correct answer is '{options[correct_idx]}'."
        questions.append(
            QuizQuestion(
                question_id=f"q-{idx + 1}",
                prompt=prompt,
                options=options,
                correct_index=correct_idx,
                explanation=explanation,
            )
        )
    return questions


def _extract_document_facts(content: str) -> list[tuple[str, str]]:
    """Extract grounded (topic_label, statement) pairs directly from document text."""
    facts: list[tuple[str, str]] = []
    current_heading = "Document Overview"
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#"):
            heading = line.lstrip("#").strip()
            if heading:
                current_heading = heading
            continue
        if line.startswith(("-", "*", "•")) and len(line) > 12:
            cleaned = line.lstrip("-*• ").strip()
            if len(cleaned) >= 12 and not cleaned.startswith("```"):
                facts.append((current_heading, cleaned))
            continue
        if ":" in line and not line.startswith("http") and 15 <= len(line) <= 180:
            facts.append((current_heading, line))
            continue
        if len(line) >= 35 and not line.startswith("```") and len(facts) < 12:
            facts.append((current_heading, line[:180]))
    return facts


def _build_grounded_document_questions(source_path: str, content: str) -> list[QuizQuestion]:
    """Build deterministic comprehension questions strictly grounded in *content*."""
    facts = _extract_document_facts(content)
    if not facts:
        return []

    questions: list[QuizQuestion] = []
    # Deduplicate statements while preserving order
    seen_stmt: set[str] = set()
    unique_facts: list[tuple[str, str]] = []
    for heading, stmt in facts:
        if stmt not in seen_stmt:
            seen_stmt.add(stmt)
            unique_facts.append((heading, stmt))

    distractor_pool = [
        "This detail is not supported by the document.",
        "The document states this is handled exclusively by an external cloud service.",
        "The document specifies this feature is deprecated and removed.",
        "No configuration or architectural rule is mentioned for this item.",
    ]

    for idx, (heading, stmt) in enumerate(unique_facts[:_DEFAULT_QUESTION_COUNT]):
        # Use other document statements as distractors if we have >= 4 distinct facts, else neutral distractors
        other_stmts = [s for j, (_, s) in enumerate(unique_facts) if j != idx]
        distractors = other_stmts[:3]
        while len(distractors) < 3:
            distractors.append(distractor_pool[len(distractors)])

        # Rotate correct position deterministically so it's not always index 0
        correct_idx = idx % 4
        options_list = list(distractors[:3])
        options_list.insert(correct_idx, stmt)

        questions.append(
            QuizQuestion(
                question_id=f"q-{idx + 1}",
                prompt=f"According to '{source_path}' (section: {heading}), which statement is accurate?",
                options=tuple(options_list),
                correct_index=correct_idx,
                explanation=f"Grounded in '{source_path}' under '{heading}': {stmt}",
            )
        )
    return questions


def generate_topic_quiz(topic: str, llm_client: Any = None) -> QuizSession:
    """Generate a structured single-select quiz on *topic* (never touches filesystem)."""
    clean_topic = (topic or "").strip()
    if not clean_topic:
        raise QuizGenerationError("Please specify a quiz topic.")

    questions: list[QuizQuestion] = []
    if llm_client is not None:
        prompt = (
            f"Create 4 single-select multiple-choice quiz questions on the topic '{clean_topic}'. "
            "Return ONLY a JSON array of objects, each with keys: "
            '"prompt" (string), "options" (array of 4 strings), '
            '"correct_index" (integer 0-3), and "explanation" (string). '
            "Do NOT output Python code or pytest tests."
        )
        try:
            raw = llm_client.generate(prompt)
            questions = _parse_llm_questions(raw)
        except Exception as exc:
            logger.debug("LLM topic quiz generation failed for '%s': %s", clean_topic, exc)

    if not questions:
        bank = _CURATED_TOPIC_BANK.get(clean_topic.lower())
        if bank:
            questions = [
                QuizQuestion(
                    question_id=f"q-{idx + 1}",
                    prompt=item["prompt"],
                    options=tuple(item["options"]),
                    correct_index=int(item["correct_index"]),
                    explanation=item["explanation"],
                )
                for idx, item in enumerate(bank)
            ]

    if not questions:
        raise QuizGenerationError(
            f"Could not generate a quiz for topic '{clean_topic}': local model is unavailable or returned invalid quiz data."
        )

    return QuizSession(
        title=f"{clean_topic.title()} Quiz",
        source_type="topic",
        source_label=clean_topic,
        questions=tuple(questions),
    )


def generate_document_quiz(
    source_path: str,
    content: str,
    llm_client: Any = None,
) -> QuizSession:
    """Generate a comprehension quiz grounded strictly in *content*."""
    text = (content or "").strip()
    if not text:
        raise QuizGenerationError(f"Document '{source_path}' is empty; cannot generate a quiz.")

    coverage_note: str | None = None
    excerpt = text
    if len(text) > _MAX_DOC_CHARS:
        excerpt = text[:_MAX_DOC_CHARS]
        coverage_note = (
            f"Document exceeded {_MAX_DOC_CHARS:,} characters; "
            "quiz covers the first extracted section."
        )

    questions: list[QuizQuestion] = []
    if llm_client is not None:
        prompt = (
            f"Based ONLY on the following document '{source_path}', create 4 single-select "
            "comprehension questions. Preserve the document's terminology and do not invent facts. "
            'Return ONLY a JSON array of objects with keys: "prompt", "options" (4 strings), '
            '"correct_index" (0-3), "explanation". Do NOT output code.\n\n'
            f"DOCUMENT:\n{excerpt}"
        )
        try:
            raw = llm_client.generate(prompt)
            questions = _parse_llm_questions(raw)
        except Exception as exc:
            logger.debug("LLM document quiz generation failed for '%s': %s", source_path, exc)

    if not questions:
        questions = _build_grounded_document_questions(source_path, excerpt)

    if not questions:
        raise QuizGenerationError(
            f"Could not extract enough structured facts from '{source_path}' to build a quiz."
        )

    return QuizSession(
        title=f"Document Quiz: {source_path}",
        source_type="document",
        source_label=source_path,
        questions=tuple(questions),
        coverage_note=coverage_note,
    )
