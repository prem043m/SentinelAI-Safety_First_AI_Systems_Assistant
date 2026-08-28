"""Chat tool — routes conversational prompts through the standard tool pipeline."""

from __future__ import annotations

import hashlib
import logging
import os
from typing import Callable

import requests

from app.context.manager import ContextManager
from app.llm.service import LLMService
from app.models.plan import Plan
from app.tools.base import Tool
from app.core.logger import RequestLogger
from app.core.timing import timer_scope, record_metadata
from app.tools.result import ExecutionResult

logger = RequestLogger("SentinelAI.ChatTool")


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
    ) -> None:
        self._llm = llm
        self._context_manager = context_manager
        self._streaming_callback = streaming_callback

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

        try:
            with timer_scope("ContextResolver"):
                logger.info("Resolving context and artifacts for prompt...")
                resolved = self._context_manager.resolve_context(prompt)

            # ── Deterministic Simple Operations (Fast Path) ───────────────
            # For exact lookup queries, if a matching artifact is resolved, return directly.
            if resolved.artifacts:
                art = resolved.artifacts[0]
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
            with timer_scope("PromptBuilder"):
                logger.info("Building chat prompt from resolved context...")
                chat_prompt: str = self._context_manager.build_chat_prompt_resolved(resolved, prompt)

            # Calculate detailed character breakdown
            user_chars = len(prompt)
            artifact_chars = sum(len(art.content) for art in resolved.artifacts)
            history_chars = sum(len(entry.content) for entry in resolved.conversation_history)
            system_chars = len(self._context_manager._formatter._CHAT_INSTRUCTIONS)
            total_chars = len(chat_prompt)
            est_tokens = total_chars // 4
            prompt_hash = hashlib.sha256(chat_prompt.encode("utf-8")).hexdigest()[:12]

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

            logger.info(
                "Prompt Metrics: total_chars=%d (user=%d, history=%d, artifacts=%d, system=%d), est_tokens=%d, hash=%s",
                total_chars,
                user_chars,
                history_chars,
                artifact_chars,
                system_chars,
                est_tokens,
                prompt_hash,
            )

            # Format human-readable structured debug prompt file
            try:
                os.makedirs("logs", exist_ok=True)
                formatted_debug_prompt = (
                    f"================ SYSTEM ================\n"
                    f"{self._context_manager._formatter._CHAT_INSTRUCTIONS}\n\n"
                    f"================ ARTIFACTS ================\n"
                )
                if resolved.artifacts:
                    for art in resolved.artifacts:
                        formatted_debug_prompt += f"[{art.id}] Type: {art.type.value.upper()} | Name: {art.name}\n{art.content}\n\n"
                else:
                    formatted_debug_prompt += "None\n\n"

                formatted_debug_prompt += f"================ HISTORY ================\n"
                if resolved.conversation_history:
                    for entry in resolved.conversation_history:
                        formatted_debug_prompt += f"{entry.role.value.capitalize()}: {entry.content}\n"
                else:
                    formatted_debug_prompt += "None\n"

                formatted_debug_prompt += f"\n================ USER REQUEST ================\n{prompt}\n"

                with open("logs/last_prompt.txt", "w", encoding="utf-8") as f:
                    f.write(formatted_debug_prompt)
                logger.info("Saved structured debug prompt to 'logs/last_prompt.txt'")
            except Exception as e:
                logger.warning("Failed to save debug prompt file: %s", e)

            logger.info("Sending chat prompt to LLM...")
            with timer_scope("LLMRequest"):
                if self._streaming_callback is not None:
                    chunks: list[str] = []
                    for token in self._llm.generate_stream(chat_prompt):
                        self._streaming_callback(token)
                        chunks.append(token)
                    response = "".join(chunks)
                else:
                    response = self._llm.generate(chat_prompt)

            record_metadata("response_length", len(response))

        except (
            requests.exceptions.RequestException,
            KeyError,
            ConnectionError,
            TimeoutError,
            Exception,
        ) as exc:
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
            data={"type": "chat"},
        )

