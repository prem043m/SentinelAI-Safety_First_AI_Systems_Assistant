from difflib import get_close_matches
import re
from copy import deepcopy

from app.models.plan import Plan, PlanOutcome
from app.planner.commands import COMMANDS
from app.planner.strategy import PlannerStrategy


class RulePlanner(PlannerStrategy):
    def create_plan(self, user_input: str) -> Plan:
        normalized_input = self._normalize_command_text(user_input)

        # Check for recognized domain but unsupported operations (Unsupported Capability)
        unsupported_rules = [
            (r"\b(delete|remove|rm|erase|destroy)\b", "File deletion is not supported."),
            (r"\b(copy|cp|duplicate|clone)\b(?!.*\bclipboard\b)", "File copying is not supported."),
            (r"\b(move|mv|rename)\b", "File moving/renaming is not supported."),
            (r"\b(write|create|make|touch|mkdir|edit|modify)\s+(file|directory|folder)\b(?!.*\bclipboard\b)", "Creating/modifying files or directories is not supported."),
            (r"\b(shutdown|restart|reboot|logoff|log\s*out|lock|sleep|hibernate)\b", "System power actions are not supported."),
            (r"\b(refresh|reload)\s+(applications|apps)\b", "Refreshing applications registry is not supported."),
            (r"\b(install|uninstall)\s+(app|application|program|software)\b", "Installing or uninstalling applications is not supported."),
        ]

        normalized_lower = normalized_input.lower()
        if any(term in normalized_lower for term in ("python", "git", "whoami", "hostname", "systeminfo", "where", "run", "execute")):
            if any(char in normalized_lower for char in ("&", "|", ";", ">", "<", "$", "`")):
                return Plan(
                    intent="unsupported_operation",
                    tool="unknown",
                    parameters={"query": user_input, "reason": "Command chaining, redirection, pipes, and subshell syntax are not supported."},
                    outcome=PlanOutcome.UNSUPPORTED,
                )

        for pattern, reason in unsupported_rules:
            if re.search(pattern, normalized_lower):
                return Plan(
                    intent="unsupported_operation",
                    tool="unknown",
                    parameters={"query": user_input, "reason": reason},
                    outcome=PlanOutcome.UNSUPPORTED,
                )

        for command in COMMANDS:
            if self._matches(command["patterns"], normalized_input):
                return deepcopy(command["plan"])

        # ── Clipboard: read ───────────────────────────────────────
        clipboard_read_match = re.search(
            r"\b(?:read|show|paste|display|get|what(?:'s|\s+is)\s+in)\s+(?:my\s+)?clipboard\b",
            normalized_input,
            re.IGNORECASE,
        )

        if clipboard_read_match:
            return Plan(
                intent="read_clipboard",
                tool="clipboard",
                parameters={},
            )

        # ── Clipboard: write ──────────────────────────────────────
        clipboard_write_match = re.search(
            r"(?:copy|write)\s+(.+?)\s+to\s+(?:the\s+)?clipboard",
            normalized_input,
            re.IGNORECASE,
        )

        if clipboard_write_match:
            return Plan(
                intent="write_clipboard",
                tool="clipboard",
                parameters={"text": clipboard_write_match.group(1).strip()},
            )

        github_match = re.search(
            r"(?:open|go\s+to|browse|visit|navigate\s+to)\s+"
            r"(?:https?://)?(?:www\.)?(?:gitub|github)(?:\.com)?/(\S+)",
            normalized_input,
            re.IGNORECASE,
        )

        if github_match:
            return Plan(
                intent="open_url",
                tool="browser",
                parameters={"url": f"https://github.com/{github_match.group(1).lstrip('/')}"},
            )

        # ── Browser: open URL ─────────────────────────────────────
        url_match = re.search(
            r"(?:open|go\s+to|browse|visit|navigate\s+to)\s+"
            r"((?:https?://)\S+)",
            normalized_input,
            re.IGNORECASE,
        )

        if not url_match:
            # Match bare domains like "open google.com"
            url_match = re.search(
                r"(?:open|go\s+to|browse|visit|navigate\s+to)\s+"
                r"(\S+\.\S+)",
                normalized_input,
                re.IGNORECASE,
            )

        if url_match:
            return Plan(
                intent="open_url",
                tool="browser",
                parameters={"url": url_match.group(1)},
            )

        # ── Browser: search web ───────────────────────────────────
        search_match = re.search(
            r"(?:search(?:\s+for)?|google)\s+(.+)",
            normalized_input,
            re.IGNORECASE,
        )

        if search_match:
            return Plan(
                intent="search_web",
                tool="browser",
                parameters={"query": search_match.group(1)},
            )

        # ── Filesystem: read file ─────────────────────────────────
        file_match = re.search(
            r"read(?:\s+file)?\s+(.+)",
            normalized_input,
            re.IGNORECASE,
        )

        if file_match:
            return Plan(
                intent="read_file",
                tool="filesystem",
                parameters={"path": self._normalize_path(file_match.group(1))},
            )

        # ── Filesystem: list directory ────────────────────────────
        list_match = re.search(
            r"list(?:\s+(?:directory|files\s+in))?\s+(.+)",
            normalized_input,
            re.IGNORECASE,
        )

        if list_match:
            return Plan(
                intent="list_directory",
                tool="filesystem",
                parameters={"path": self._normalize_path(list_match.group(1))},
            )


        # ── Terminal: python_version ──────────────────────────────
        if re.search(r"\b(?:check\s+)?python\s+version\b|\bwhat\s+version\s+of\s+python\b", normalized_input, re.IGNORECASE):
            return Plan(
                intent="python_version",
                tool="terminal",
                parameters={},
            )

        # ── Terminal: git_version ─────────────────────────────────
        if re.search(r"\bgit\s+version\b|\bwhat\s+version\s+of\s+git\b", normalized_input, re.IGNORECASE):
            return Plan(
                intent="git_version",
                tool="terminal",
                parameters={},
            )

        # ── Terminal: whoami ──────────────────────────────────────
        if re.search(r"\bwho\s+am\s+i\b|\bshow\s+current\s+user\b", normalized_input, re.IGNORECASE):
            return Plan(
                intent="whoami",
                tool="terminal",
                parameters={},
            )

        # ── Terminal: hostname ────────────────────────────────────
        if re.search(r"\bwhat\s+is\s+my\s+hostname\b|\bshow\s+hostname\b", normalized_input, re.IGNORECASE):
            return Plan(
                intent="hostname",
                tool="terminal",
                parameters={},
            )

        # ── Terminal: system_info ─────────────────────────────────
        if re.search(r"\bshow\s+system\s+information\b|\bsystem\s+info\b", normalized_input, re.IGNORECASE):
            return Plan(
                intent="system_info",
                tool="terminal",
                parameters={},
            )

        # ── Terminal: where ───────────────────────────────────────
        where_match = re.search(r"\bwhere\s+is\s+(\S+)\b", normalized_input, re.IGNORECASE)
        if where_match:
            target = where_match.group(1).strip().rstrip("?.")
            return Plan(
                intent="where",
                tool="terminal",
                parameters={"executable": target},
            )

        # Unsupported terminal / arbitrary execution block
        unsupported_term_match = re.search(
            r"\b(run|execute|open|start|launch)\s+(powershell|cmd|terminal|shell|bash|sh|script|command|git|pip|python)\b"
            r"|\b(powershell|cmd\.exe|powershell\.exe|bash|sh|curl|wget|git\s+reset|git\s+status|pip\s+install)\b",
            normalized_input,
            re.IGNORECASE,
        )
        if unsupported_term_match:
            return Plan(
                intent="unsupported_operation",
                tool="unknown",
                parameters={"query": user_input, "reason": "Arbitrary command execution is not supported. SentinelAI only supports designated diagnostic terminal commands."},
                outcome=PlanOutcome.UNSUPPORTED,
            )

        return Plan(
            intent="chat",
            tool="llm",
            parameters={"prompt": user_input},
            outcome=PlanOutcome.CHAT,
        )

    @staticmethod
    def _matches(patterns: list[str], text: str) -> bool:
        normalized_text = text.lower().strip()

        for pattern in patterns:
            if re.search(pattern, normalized_text):
                return True

        return False

    @staticmethod
    def _normalize_command_text(text: str) -> str:
        """Normalize common typos in user command text and verbs."""
        if not text:
            return text

        # Word replacements for common typos
        typo_map = {
            r"\b(summerize|summarise|sumarize|sumarise)\b": "summarize",
            r"\b(clipbard|clipbd|clip-board)\b": "clipboard",
            r"\b(verion|vrsion)\b": "version",
            r"\b(explen|explain)\b": "explain",
        }

        normalized = text
        for pattern, replacement in typo_map.items():
            normalized = re.sub(pattern, replacement, normalized, flags=re.IGNORECASE)

        tokens = normalized.split(maxsplit=1)
        if not tokens:
            return normalized

        command_verbs = [
            "open",
            "launch",
            "start",
            "search",
            "google",
            "read",
            "list",
            "go",
            "browse",
            "visit",
            "navigate",
            "summarize",
            "explain",
            "copy",
            "write",
        ]
        match = get_close_matches(tokens[0].lower(), command_verbs, n=1, cutoff=0.75)
        if not match:
            return normalized

        if len(tokens) == 1:
            return match[0]

        return f"{match[0]} {tokens[1]}"

    @staticmethod
    def _normalize_path(path: str) -> str:
        """Normalize extracted file path string (e.g. 'the README.md file' -> 'README.md')."""
        path = path.strip()
        path = path.rstrip(".?")
        
        if path.lower().startswith("the "):
            path = path[4:].strip()
            
        lower_path = path.lower()
        if lower_path.endswith(" file"):
            path = path[:-5].strip()
        elif lower_path.endswith(" files"):
            path = path[:-6].strip()
        elif lower_path.endswith(" directory"):
            path = path[:-10].strip()
        elif lower_path.endswith(" folder"):
            path = path[:-7].strip()
            
        path = path.rstrip(".?")
        return path
