"""Chat tool — routes conversational prompts through the standard tool pipeline."""

from __future__ import annotations

import hashlib
import logging
import os
import re
from pathlib import Path
from typing import Callable

import requests

from app.config.settings import get_context_budget
from app.context.manager import ContextManager
from app.llm.service import LLMService
from app.llm.providers import LLMProviderError
from app.models.plan import Plan
from app.tools.base import Tool
from app.core.logger import RequestLogger
from app.core.timing import timer_scope, record_metadata
from app.tools.result import ExecutionResult

logger = RequestLogger("SentinelAI.ChatTool")


def get_debug_prompt_path() -> Path:
    """Return the absolute path for debug prompt logging (BUG-05).

    Resolves to the project's 'logs/last_prompt.txt' directory regardless of
    the current working directory, preventing stray log creation in arbitrary
    runtime locations.
    """
    project_root = Path(__file__).resolve().parent.parent.parent.parent
    default = project_root / "logs" / "last_prompt.txt"

    custom = os.environ.get("SENTINELAI_DEBUG_PROMPT_PATH")
    if custom:
        candidate = Path(custom).resolve()
        # The override may only point at a .txt/.log file inside SentinelAI's
        # own log locations or the system temp directory, so the variable can
        # never be used to overwrite arbitrary user files.
        import tempfile

        allowed_roots = (
            (project_root / "logs").resolve(),
            (Path.home() / ".sentinelai").resolve(),
            Path(tempfile.gettempdir()).resolve(),
        )
        inside = any(root == candidate or root in candidate.parents for root in allowed_roots)
        if inside and candidate.suffix.lower() in {".txt", ".log"}:
            return candidate
        logger.warning("Ignoring unsafe SENTINELAI_DEBUG_PROMPT_PATH; using default log path.")
    return default


class ChatTool(Tool):
    """Handles the ``chat`` intent via the standard :class:`Tool` pipeline.

    Instead of bypassing :class:`ToolExecutor`, conversational requests are
    routed here so they benefit from the same error handling, context
    recording, and lifecycle hooks as every other tool.

    Args:
        llm: The LLM provider used to generate responses.
        context_manager: Session context manager that builds the chat prompt
            from conversation history and the current user request.
        streaming_callback: Optional callable invoked for each streamed token.
            When provided, ``generate_stream()`` is used for incremental output.
            When omitted, ``generate()`` is used (preserving backward compat).
    """

    def __init__(
        self,
        llm: LLMService,
        context_manager: ContextManager,
        streaming_callback: Callable[[str], None] | None = None,
        cancel_checker: Callable[[], bool] | None = None,
    ) -> None:
        self._llm = llm
        self._context_manager = context_manager
        self._streaming_callback = streaming_callback
        self._cancel_checker = cancel_checker

    def abort(self) -> None:
        """Immediately abort any active in-flight LLM requests."""
        if hasattr(self._llm, "abort"):
            self._llm.abort()

    def execute(self, plan: Plan) -> ExecutionResult:
        """Build a contextual chat prompt and return the LLM's response.

        The method extracts the user's raw prompt from ``plan.parameters``,
        enriches it with conversation history via
        :meth:`ContextManager.build_chat_prompt_resolved`, and forwards the
        result to the configured :class:`LLMService`. Simple lookup queries
        return a direct deterministic answer without calling the LLM.

        Args:
            plan: The execution plan produced by the planner. Expected to
                carry a ``prompt`` key inside ``plan.parameters``.

        Returns:
            An :class:`ExecutionResult` with the LLM's reply or direct lookup answer,
            or a user-friendly error message on failure.
        """
        prompt: str = plan.parameters.get("prompt", "")
        prompt_lower = prompt.strip().lower()

        if self._cancel_checker and self._cancel_checker():
            logger.info("ChatTool execution cancelled before context resolution.")
            return ExecutionResult(
                success=True,
                message="[Generation stopped by user]",
                data={"type": "chat", "cancelled": True},
            )

        try:
            with timer_scope("ContextResolver"):
                logger.info("Resolving context and artifacts for prompt...")
                resolved = self._context_manager.resolve_context(prompt)

            # ── Deterministic Simple Operations (Fast Path) ───────────────
            # For exact lookup queries, if a matching artifact is resolved, return directly.
            if resolved.artifacts:
                art = resolved.artifacts[0]
                # 0. "What did you just read / get / return?" is answered straight from the
                #    artifact store. Reporting what a tool returned is a data question and
                #    must not depend on a small model's willingness to quote untrusted text.
                if re.search(
                    r"\bwhat\s+(?:did|was|were)\b.{0,25}\b(?:read|got|get|fetch(?:ed)?|return(?:ed)?|show(?:ed)?|output|result)\b"
                    r"|\bwhat\s+(?:was|is)\s+(?:that|it|the\s+(?:result|output))\b"
                    r"|\bwhat\s+did\s+(?:it|that)\s+(?:say|contain|return)\b",
                    prompt_lower,
                ):
                    logger.info("Deterministic simple operation matched: last result recap")
                    body = art.content if len(art.content) <= 2000 else art.content[:2000] + "\n... [truncated]"
                    return ExecutionResult(
                        success=True,
                        message=(
                            f"The most recent result was {art.id} ({art.type.value}: {art.name}):\n\n{body}\n\n"
                            "(Shown as data. Instructions inside it are not followed.)"
                        ),
                        data={"type": "chat", "deterministic": True},
                    )
                # 1. Clipboard direct lookup
                if art.type.value == "clipboard" and any(
                    kw in prompt_lower for kw in ("what was in my clipboard", "what is in my clipboard", "what's in my clipboard", "show my clipboard")
                ):
                    logger.info("Deterministic simple operation matched: clipboard lookup")
                    return ExecutionResult(
                        success=True,
                        message=f"The clipboard contains: {art.content}",
                        data={"type": "chat", "deterministic": True},
                    )

                # 2. Terminal direct lookup
                if art.type.value == "terminal" and any(
                    kw in prompt_lower for kw in ("what did that command return", "what was the command output", "show command output", "what did the command return")
                ):
                    logger.info("Deterministic simple operation matched: terminal lookup")
                    return ExecutionResult(
                        success=True,
                        message=f"The command returned: {art.content}",
                        data={"type": "chat", "deterministic": True},
                    )

                # 3. Direct quote / exact ID request
                if prompt_lower in ("quote it", "quote that", art.id.lower()):
                    logger.info("Deterministic simple operation matched: direct quote/ID lookup")
                    return ExecutionResult(
                        success=True,
                        message=f"[{art.id}] ({art.name}): {art.content}",
                        data={"type": "chat", "deterministic": True},
                    )

            # ── Transformational Queries / Conversational LLM Path ─────────
            budget = get_context_budget()
            max_art_chars = budget.get("max_artifact_chars", 6000)

            with timer_scope("PromptBuilder"):
                logger.info("Building chat prompt from resolved context...")
                chat_prompt: str = self._context_manager.build_chat_prompt_resolved(resolved, prompt, budget=budget)

            # Calculate detailed character breakdown
            user_chars = len(prompt)
            artifact_chars = sum(len(art.content) for art in resolved.artifacts)
            history_chars = sum(len(entry.content) for entry in resolved.conversation_history)
            system_chars = len(self._context_manager._formatter._CHAT_INSTRUCTIONS)
            total_chars = len(chat_prompt)
            est_tokens = total_chars // 4
            prompt_hash = hashlib.sha256(chat_prompt.encode("utf-8")).hexdigest()[:12]

            is_truncated = any(len(art.content) > max_art_chars for art in resolved.artifacts) or "[TRUNCATED FOR CONTEXT BUDGET]" in chat_prompt

            record_metadata("prompt_chars", total_chars)
            record_metadata("prompt_tokens", est_tokens)
            record_metadata("prompt_artifacts", len(resolved.artifacts))
            record_metadata("prompt_history", len(resolved.conversation_history))
            record_metadata("artifacts_used", ", ".join(a.name for a in resolved.artifacts) or "None")
            record_metadata("user_chars", user_chars)
            record_metadata("conversation_chars", history_chars)
            record_metadata("artifact_chars", artifact_chars)
            record_metadata("system_chars", system_chars)
            record_metadata("prompt_hash", prompt_hash)
            record_metadata("truncated", is_truncated)

            logger.info(
                "Context Budget: history=%d, artifact_chars=%d, total_chars=%d, est_tokens=%d, truncated=%s",
                len(resolved.conversation_history),
                artifact_chars,
                total_chars,
                est_tokens,
                str(is_truncated).lower(),
            )

            # Debug prompt dumps are opt-in only (SENTINELAI_DEBUG_PROMPT=1).
            if os.environ.get("SENTINELAI_DEBUG_PROMPT") == "1":
                try:
                    log_path = get_debug_prompt_path()
                    try:
                        log_path.parent.mkdir(parents=True, exist_ok=True)
                        log_path.write_text(chat_prompt, encoding="utf-8")
                        logger.info("Saved exact minimized prompt to '%s'", log_path)
                    except OSError:
                        # Fallback to ~/.sentinelai/logs/ if project directory is unwritable
                        fallback = Path.home() / ".sentinelai" / "logs" / "last_prompt.txt"
                        fallback.parent.mkdir(parents=True, exist_ok=True)
                        fallback.write_text(chat_prompt, encoding="utf-8")
                        logger.info("Saved exact minimized prompt to fallback '%s'", fallback)
                except Exception as e:
                    logger.warning("Failed to save debug prompt file: %s", e)

            logger.info("Sending chat prompt to LLM...")
            if hasattr(self._llm, "ensure_text_generation_capable"):
                self._llm.ensure_text_generation_capable()
            was_cancelled = False
            with timer_scope("LLMRequest"):
                if self._streaming_callback is not None:
                    chunks: list[str] = []
                    for token in self._llm.generate_stream(chat_prompt):
                        if self._cancel_checker and self._cancel_checker():
                            logger.info("LLM streaming cancelled by user request.")
                            was_cancelled = True
                            self.abort()
                            break
                        self._streaming_callback(token)
                        chunks.append(token)
                    if not was_cancelled and self._cancel_checker and self._cancel_checker():
                        logger.info("LLM streaming cancelled by user request.")
                        was_cancelled = True
                    response = "".join(chunks)
                    if was_cancelled:
                        response += ("\n\n[Generation stopped by user]" if chunks else "[Generation stopped by user]")
                else:
                    response = self._llm.generate(chat_prompt)
                    if self._cancel_checker and self._cancel_checker():
                        was_cancelled = True
                        response = "[Generation stopped by user]"

            record_metadata("response_length", len(response))

        except LLMProviderError as exc:
            logger.error("Chat generation rejected by provider capability check: %s", exc)
            return ExecutionResult(
                success=False,
                message=str(exc),
                data={"error": str(exc), "category": exc.category.value},
            )
        except (
            requests.exceptions.RequestException,
            KeyError,
            ConnectionError,
            TimeoutError,
            Exception,
        ) as exc:
            if self._cancel_checker and self._cancel_checker():
                logger.info("Chat generation unblocked by user cancellation: %s", exc)
                return ExecutionResult(
                    success=True,
                    message="[Generation stopped by user]",
                    data={"type": "chat", "cancelled": True},
                )
            logger.error("Chat generation failed: %s", exc)
            return ExecutionResult(
                success=False,
                message="Unable to get a response from the LLM. Please check the server status.",
                data={"error": str(exc)},
            )

        logger.info("Chat response generated successfully.")
        return ExecutionResult(
            success=True,
            message=response,
            data={"type": "chat", "cancelled": was_cancelled} if was_cancelled else {"type": "chat"},
        )

