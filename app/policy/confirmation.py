"""Authoritative operation-specific confirmation message generator.

Enforces:
1. Operation-specific confirmation messages reflecting actual intent.
2. Identifies the target resource whenever applicable.
3. Explains the real-world consequences of the action.
4. Distinguishes clipboard overwrite, file deletion, file overwrite, shutdown, etc.
5. Unknown operations fallback to safe generic confirmation.
6. The Policy Engine / trusted code is the sole authority (never trust LLM text).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any


def compute_plan_hash(plan_or_steps: Any) -> str:
    """Compute a deterministic SHA-256 hex digest over a Plan or sequence of PlanSteps.

    Binds pending confirmations to the exact canonical (intent, tool, parameters)
    sequence so tampered or mutated plans cannot be executed on approval.
    """
    steps = getattr(plan_or_steps, "steps", None)
    if steps:
        raw_steps = steps
    elif isinstance(plan_or_steps, (list, tuple)):
        raw_steps = plan_or_steps
    elif plan_or_steps is not None and hasattr(plan_or_steps, "intent"):
        raw_steps = [plan_or_steps]
    else:
        raw_steps = []

    canonical_steps = [
        {
            "intent": str(getattr(step, "intent", "") or ""),
            "tool": str(getattr(step, "tool", "") or ""),
            "parameters": dict(getattr(step, "parameters", {}) or {}),
        }
        for step in raw_steps
    ]
    payload = json.dumps(
        canonical_steps,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def format_confirmation_message(plan: Any, risk_level: str) -> str:
    """Generate an authoritative, operation-specific confirmation message.

    Args:
        plan: The execution plan or step requiring confirmation.
        risk_level: The risk level string (e.g. 'HIGH', 'CRITICAL', 'MEDIUM').

    Returns:
        A structured, human-readable confirmation prompt.
    """
    intent = getattr(plan, "intent", "unknown_operation")
    params = getattr(plan, "parameters", {}) or {}

    if intent == "write_clipboard":
        text_preview = params.get("text", "")
        length_info = f" ({len(text_preview)} characters)" if text_preview else ""
        description = (
            "Operation: Write to Clipboard\n"
            "Target: System Clipboard\n"
            f"Consequence: This will replace the current clipboard contents{length_info}."
        )
    elif intent == "delete_file":
        target = params.get("path") or params.get("file") or "unspecified file"
        description = (
            "Operation: Delete File\n"
            f"Target: {target}\n"
            "Consequence: This will permanently delete the file. This action cannot be undone."
        )
    elif intent == "delete_folder":
        target = params.get("path") or params.get("folder") or "unspecified directory"
        description = (
            "Operation: Delete Directory\n"
            f"Target: {target}\n"
            "Consequence: This will permanently delete the directory and all files inside it. This action cannot be undone."
        )
    elif intent in ("write_file", "overwrite_file", "modify_file"):
        target = params.get("path") or params.get("file") or "unspecified file"
        description = (
            "Operation: Write File\n"
            f"Target: {target}\n"
            "Consequence: This will write or overwrite data to the target file. Existing content may be modified or replaced."
        )
    elif intent in ("shutdown", "shutdown_system"):
        description = (
            "Operation: System Shutdown\n"
            "Target: Local Computer\n"
            "Consequence: This will shut down or power off the system. Unsaved data in open applications will be lost."
        )
    elif intent == "browser_download":
        url = params.get("url") or "external web resource"
        description = (
            "Operation: Browser Download\n"
            f"Target: {url}\n"
            "Consequence: This will initiate a download from an external web address."
        )
    elif intent == "browser_automation":
        description = (
            "Operation: Browser Automation\n"
            "Target: Web Browser\n"
            "Consequence: This will allow automated interaction with web pages."
        )
    else:
        # Safe generic confirmation for unknown / sensitive operations
        target_info = ""
        for key in ("path", "name", "url", "target", "file", "folder"):
            if key in params and params[key]:
                target_info = f"\nTarget: {params[key]}"
                break
        description = (
            f"Operation: {intent}{target_info}\n"
            "Consequence: This operation may modify system state, files, or sensitive resources."
        )

    return (
        f"Confirmation required.\n\n"
        f"{description}\n\n"
        f"Risk: {risk_level}\n\n"
        f"Continue? [yes/no]"
    )
