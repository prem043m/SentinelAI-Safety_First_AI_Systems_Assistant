"""Command policy for terminal execution safety."""

from __future__ import annotations

from typing import Any


class CommandPolicy:
    """Validates terminal intents and maps them to fixed safe arguments.

    Enforces that user inputs contain no dangerous metacharacters and
    strictly restricts parameterized lookups.
    """

    SUPPORTED_OPERATIONS = {
        "python_version",
        "git_version",
        "whoami",
        "hostname",
        "system_info",
        "where",
    }

    DANGEROUS_CHARS = set("&|;><$`%{}")

    @classmethod
    def validate_and_resolve(
        cls, intent: str, parameters: dict[str, Any]
    ) -> tuple[str, list[str]]:
        """Validate the intent and parameters, resolving to a safe executable and argv list.

        Args:
            intent: The intent identifier (e.g. 'python_version').
            parameters: Extracted natural language query arguments.

        Returns:
            A tuple of (executable_name, argv_list).

        Raises:
            ValueError: On unsupported intents, command injection risks, or validation errors.
        """
        if intent not in cls.SUPPORTED_OPERATIONS:
            raise ValueError(f"Unsupported terminal intent: '{intent}'")

        # Defense in depth: Check parameter values for injection metacharacters, control bytes or spacing violations.
        for name, val in parameters.items():
            if not isinstance(val, str):
                continue
            if any(char in cls.DANGEROUS_CHARS for char in val):
                raise ValueError(
                    f"Dangerous shell characters detected in parameter '{name}': '{val}'"
                )
            if "\n" in val or "\r" in val or "\0" in val:
                raise ValueError(
                    f"Control or newline characters detected in parameter '{name}'"
                )
            # Prevent attempts to invoke executables by checking for path separators or extensions.
            if "/" in val or "\\" in val or val.lower().endswith(".exe"):
                raise ValueError(
                    f"Executable path prefixes or extensions not allowed: '{val}'"
                )

        if intent == "python_version":
            return "python", ["--version"]
        elif intent == "git_version":
            return "git", ["--version"]
        elif intent == "whoami":
            return "whoami", []
        elif intent == "hostname":
            return "hostname", []
        elif intent == "system_info":
            return "systeminfo", []
        elif intent == "where":
            target = parameters.get("executable")
            if not target or not isinstance(target, str):
                raise ValueError("Missing 'executable' parameter for where command")
            canonical_target = target.strip().lower()
            # Strict parameter allowlist: only 'python' or 'git' allowed
            if canonical_target not in ("python", "git"):
                raise ValueError(
                    f"Target executable '{target}' is not allowlisted for location searches"
                )
            return "where", [canonical_target]

        raise ValueError(f"Unhandled terminal operation: '{intent}'")
