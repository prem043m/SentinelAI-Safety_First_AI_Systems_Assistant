from difflib import get_close_matches
import re
from copy import deepcopy

from app.config.settings import MAX_WORKFLOW_STEPS
from app.models.plan import Plan, PlanOutcome, PlanStep
from app.planner.commands import COMMANDS
from app.planner.strategy import PlannerStrategy


class RulePlanner(PlannerStrategy):
    """Rule-based planner supporting single-step and multi-step natural-language requests.

    Architecture:
        create_plan(input)
            ├── _try_multi_step_plan(input)  →  Plan(steps=[...]) or None
            │       ├── _split_at_connectors(input)  →  quote-aware clause list
            │       └── _plan_single_request(clause)  →  Plan (per clause)
            └── _plan_single_request(input)  →  Plan (single-step fallback)

    The planner is completely inert: it produces Plan/PlanStep data objects
    and NEVER executes tools, commands, workflows, or policy actions.
    """

    # Sequential connectors for multi-step decomposition.
    # Ordered longest-first so "and then" is matched before bare "then",
    # and "once that is complete" is matched before partial substrings.
    _SEQUENTIAL_CONNECTORS = [
        "once that is complete",
        "once that is done",
        "followed by",
        "after that",
        "and then",
        "then",
    ]

    # Gerund → base verb normalization for clause-leading words after splitting.
    _GERUND_TO_BASE = {
        "copying": "copy",
        "writing": "write",
        "reading": "read",
        "opening": "open",
        "launching": "launch",
        "starting": "start",
        "searching": "search",
        "listing": "list",
        "checking": "check",
        "showing": "show",
    }

    # ═══════════════════════════════════════════════════════════════
    # Public API
    # ═══════════════════════════════════════════════════════════════

    def create_plan(self, user_input: str) -> Plan:
        """Create an execution plan from user input.

        Tries multi-step decomposition first. If that fails or produces only
        one clause, falls through to single-step planning.
        """
        normalized_input = self._normalize_command_text(user_input)

        # Try multi-step decomposition first
        multi_plan = self._try_multi_step_plan(normalized_input, user_input)
        if multi_plan is not None:
            return multi_plan

        # Fall through to single-step planning
        return self._plan_single_request(normalized_input, user_input)

    # ═══════════════════════════════════════════════════════════════
    # Multi-step decomposition
    # ═══════════════════════════════════════════════════════════════

    def _try_multi_step_plan(self, normalized_input: str, original_input: str) -> Plan | None:
        """Attempt to decompose a multi-step natural-language request.

        Returns a multi-step Plan if ALL clauses are deterministically plannable.
        Returns None if decomposition fails, produces only one clause, or any
        clause falls through to chat (non-deterministic).

        IMPORTANT: Never partially executes. If any clause cannot be
        deterministically planned, the entire decomposition is abandoned.
        """
        clauses = self._split_at_connectors(normalized_input)
        if clauses is None or len(clauses) < 2:
            return None

        if len(clauses) > MAX_WORKFLOW_STEPS:
            return Plan(
                intent="unsupported_operation",
                tool="unknown",
                parameters={
                    "query": original_input,
                    "reason": f"Multi-step request contains {len(clauses)} steps, "
                              f"exceeding the limit of {MAX_WORKFLOW_STEPS}.",
                },
                outcome=PlanOutcome.UNSUPPORTED,
            )

        clause_plans: list[Plan] = []
        for clause in clauses:
            clean = self._normalize_clause(clause)
            norm = self._normalize_command_text(clean)
            plan = self._plan_single_request(norm, clean)
            clause_plans.append(plan)

        # If ALL clauses are chat (pure conversation), fall through to normal chat.
        if all(p.outcome == PlanOutcome.CHAT for p in clause_plans):
            return None

        # If ANY clause is unsupported, the whole multi-step request is unsupported.
        for i, plan in enumerate(clause_plans):
            if plan.outcome == PlanOutcome.UNSUPPORTED:
                return Plan(
                    intent="unsupported_operation",
                    tool="unknown",
                    parameters={
                        "query": original_input,
                        "reason": f"Multi-step request contains an unsupported operation "
                                  f"in clause {i + 1}: '{clauses[i].strip()}'.",
                    },
                    outcome=PlanOutcome.UNSUPPORTED,
                )

        # If ANY clause is chat/unrecognized while others are known capabilities,
        # DO NOT partially execute the parsed prefix. Return unsupported.
        for i, plan in enumerate(clause_plans):
            if plan.outcome == PlanOutcome.CHAT:
                return Plan(
                    intent="unsupported_operation",
                    tool="unknown",
                    parameters={
                        "query": original_input,
                        "reason": f"Multi-step request cannot be deterministically planned: "
                                  f"clause {i + 1} ('{clauses[i].strip()}') is unrecognized. "
                                  f"Partial execution is not permitted.",
                    },
                    outcome=PlanOutcome.UNSUPPORTED,
                )

        # All clauses are deterministic capabilities — build sequential multi-step Plan.
        steps: list[PlanStep] = []
        for i, plan in enumerate(clause_plans):
            step = PlanStep(
                id=f"step-{i + 1}",
                intent=plan.intent,
                tool=plan.tool,
                parameters=dict(plan.parameters),
                depends_on=[f"step-{i}"] if i > 0 else [],
            )
            steps.append(step)

        return Plan(steps=steps)

    # ═══════════════════════════════════════════════════════════════
    # Quote-aware connector splitting
    # ═══════════════════════════════════════════════════════════════

    def _split_at_connectors(self, text: str) -> list[str] | None:
        """Split text at sequential connectors, respecting quoted regions.

        Handles ``first ... then ...`` pattern by stripping the leading ``first``.
        Returns a list of >= 2 clauses if valid connectors are found, None otherwise.
        Recursively splits the "after" portion for 3+ step requests.
        """
        stripped = text.strip()

        # Handle "first ... then ..." pattern
        first_prefix = re.match(r"^first\s+", stripped, re.IGNORECASE)
        if first_prefix:
            stripped = stripped[first_prefix.end():]

        quoted_ranges = self._find_quoted_ranges(stripped)
        match = self._find_first_connector(stripped, quoted_ranges)

        if match is None:
            return None

        pos, end_pos = match
        before = stripped[:pos].strip()
        after = stripped[end_pos:].strip()

        if not before or not after:
            return None

        # Recursively split the "after" part for 3+ step requests
        sub = self._split_at_connectors(after)
        if sub is not None:
            return [before] + sub
        return [before, after]

    def _find_first_connector(
        self, text: str, quoted_ranges: list[tuple[int, int]]
    ) -> tuple[int, int] | None:
        """Find the leftmost valid sequential connector outside quoted regions.

        Connectors are checked longest-first. At each text position, the longest
        matching connector wins. Across positions, the leftmost match wins.
        """
        text_lower = text.lower()
        best: tuple[int, int] | None = None

        for connector in self._SEQUENTIAL_CONNECTORS:
            search_start = 0
            while True:
                pos = text_lower.find(connector, search_start)
                if pos == -1:
                    break

                end_pos = pos + len(connector)

                # Skip if inside a quoted region
                if self._is_in_quoted_range(pos, end_pos, quoted_ranges):
                    search_start = end_pos
                    continue

                # Check word boundaries
                if pos > 0 and text_lower[pos - 1].isalnum():
                    search_start = end_pos
                    continue
                if end_pos < len(text_lower) and text_lower[end_pos].isalnum():
                    search_start = end_pos
                    continue

                # Valid connector — keep if leftmost, or same position but longer
                if best is None or pos < best[0] or (pos == best[0] and end_pos > best[1]):
                    best = (pos, end_pos)

                break  # Only need first valid occurrence of each connector

        return best

    @staticmethod
    def _find_quoted_ranges(text: str) -> list[tuple[int, int]]:
        """Find all quoted regions (start index, end index inclusive) in text."""
        ranges: list[tuple[int, int]] = []
        i = 0
        while i < len(text):
            if text[i] in ('"', "'"):
                quote_char = text[i]
                start = i
                i += 1
                while i < len(text) and text[i] != quote_char:
                    i += 1
                if i < len(text):
                    ranges.append((start, i))
                    i += 1
                else:
                    # Unclosed quote — treat remainder as quoted
                    ranges.append((start, len(text) - 1))
                    break
            else:
                i += 1
        return ranges

    @staticmethod
    def _is_in_quoted_range(pos: int, end_pos: int, ranges: list[tuple[int, int]]) -> bool:
        """Check if the range [pos, end_pos) overlaps any quoted region."""
        for start, end in ranges:
            if pos <= end and end_pos > start:
                return True
        return False

    def _normalize_clause(self, clause: str) -> str:
        """Normalize a clause extracted from multi-step splitting.

        Strips trailing punctuation and converts leading gerunds to base verb form
        (e.g. ``copying`` → ``copy``).
        """
        clause = clause.strip().rstrip(".,;!?")

        tokens = clause.split(maxsplit=1)
        if tokens:
            first_lower = tokens[0].lower()
            if first_lower in self._GERUND_TO_BASE:
                base = self._GERUND_TO_BASE[first_lower]
                clause = f"{base} {tokens[1]}" if len(tokens) > 1 else base

        return clause

    # ═══════════════════════════════════════════════════════════════
    # Single-step planning (existing intent matching)
    # ═══════════════════════════════════════════════════════════════

    def _plan_single_request(self, normalized_input: str, original_input: str) -> Plan:
        """Plan a single atomic request using existing rule-based intent matching.

        This method contains ALL the existing intent matching logic. It is called
        by create_plan() for single-step requests and by _try_multi_step_plan()
        for each clause in a multi-step request.

        The method is completely inert: it only produces Plan objects and never
        executes tools, commands, or policy actions.
        """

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
                    parameters={"query": original_input, "reason": "Command chaining, redirection, pipes, and subshell syntax are not supported."},
                    outcome=PlanOutcome.UNSUPPORTED,
                )

        for pattern, reason in unsupported_rules:
            if re.search(pattern, normalized_lower):
                return Plan(
                    intent="unsupported_operation",
                    tool="unknown",
                    parameters={"query": original_input, "reason": reason},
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
            r"(?:copy|write)\s+(.+?)\s+to\s+(?:the\s+|my\s+)?clipboard",
            normalized_input,
            re.IGNORECASE,
        )

        if clipboard_write_match:
            content = clipboard_write_match.group(1).strip()
            # Strip surrounding quotes if present
            if len(content) >= 2 and content[0] in ('"', "'") and content[-1] == content[0]:
                content = content[1:-1]
            return Plan(
                intent="write_clipboard",
                tool="clipboard",
                parameters={"text": content},
            )

        github_match = re.search(
            r"(?:open|go\s+to|browse|visit|navigate\s+to)\s+"
            r"(?:https?://)?(?:www\.)?github(?:\.com)?/(\S+)",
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

        if not url_match:
            # Match well-known site names like "open youtube", "open google"
            site_match = re.search(
                r"(?:open|go\s+to|browse|visit|navigate\s+to)\s+"
                r"\b(youtube|google|reddit|wikipedia|github)\b(?!\.)",
                normalized_input,
                re.IGNORECASE,
            )
            if site_match:
                site_name = site_match.group(1).lower()
                return Plan(
                    intent="open_url",
                    tool="browser",
                    parameters={"url": f"https://www.{site_name}.com"},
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
        if re.search(
            r"\bwhat(?:'s|\s+is)\s+(?:the\s+)?(?:current\s+)?python\s+version\b"
            r"|\bwhat\s+version\s+of\s+python\b"
            r"|\bwhich\s+version\s+of\s+python\b"
            r"|\bwhich\s+python\s+version\b"
            r"|\b(?:check|show|get|display|print)\s+(?:the\s+)?(?:current\s+)?python\s+version\b"
            r"|\bpython\s+version\b"
            r"|\bpython\s+--version\b"
            r"|\bpython\s+-[vV]\b",
            normalized_input, re.IGNORECASE,
        ):
            return Plan(
                intent="python_version",
                tool="terminal",
                parameters={},
            )

        # ── Terminal: git_version ─────────────────────────────────
        if re.search(
            r"\bwhat(?:'s|\s+is)\s+(?:the\s+)?(?:current\s+)?git\s+version\b"
            r"|\bwhat\s+version\s+of\s+git\b"
            r"|\bwhich\s+(?:version\s+of\s+)?git\s+version\b"
            r"|\b(?:check|show|get|display|print)\s+(?:the\s+)?(?:current\s+)?git\s+version\b"
            r"|\bgit\s+version\b"
            r"|\bgit\s+--version\b"
            r"|\bgit\s+-[vV]\b",
            normalized_input, re.IGNORECASE,
        ):
            return Plan(
                intent="git_version",
                tool="terminal",
                parameters={},
            )

        # ── Terminal: whoami ──────────────────────────────────────
        if re.search(
            r"\bwho\s+am\s+i\b"
            r"|^whoami$"
            r"|\bwhat(?:'s|\s+is)\s+(?:the\s+|my\s+)?(?:current\s+)?(?:username|user(?:\s*name)?)\b"
            r"|\b(?:show|get|display|print|check)\s+(?:the\s+)?current\s+user\b"
            r"|\bwho\s+is\s+(?:the\s+)?(?:current\s+)?(?:logged[\s\-]?in\s+)?user\b"
            r"|\bwho\s+is\s+logged\s+in\b"
            r"|^current\s+user$",
            normalized_input, re.IGNORECASE,
        ):
            return Plan(
                intent="whoami",
                tool="terminal",
                parameters={},
            )

        # ── Terminal: hostname ────────────────────────────────────
        if re.search(
            r"\bwhat(?:'s|\s+is)\s+(?:the|my|this)?\s*(?:computer\s+|system\s+|machine\s+|device\s+|pc\s+)?hostname\b"
            r"|\bhostname\s+of\s+(?:this|the|my)\s+(?:computer|machine|system|pc)\b"
            r"|\b(?:show|get|check|display|print)\s+(?:the\s+|my\s+)?(?:computer\s+|system\s+|machine\s+)?hostname\b"
            r"|\b(?:computer|system|machine)\s+hostname\b"
            r"|^hostname$",
            normalized_input, re.IGNORECASE,
        ):
            return Plan(
                intent="hostname",
                tool="terminal",
                parameters={},
            )

        # ── Terminal: system_info ─────────────────────────────────
        if re.search(
            r"\bwhat(?:'s|\s+is)\s+(?:the\s+|my\s+)?system\s+(?:info|information)\b"
            r"|\b(?:show|get|display|print|check)\s+(?:the\s+)?system\s+(?:info|information)\b"
            r"|\bsystem\s+information\b"
            r"|\bsystem\s+info\b"
            r"|^systeminfo$",
            normalized_input, re.IGNORECASE,
        ):
            return Plan(
                intent="system_info",
                tool="terminal",
                parameters={},
            )

        # ── Terminal: where ───────────────────────────────────────
        where_match = re.search(
            r"\b(?:where\s+is(?:\s+(?:the|my))?)\s+(\S+?)(?:\s+(?:installed|located|at))?\s*[?.]*$"
            r"|\blocate\s+(\S+?)(?:\s+(?:executable|binary|program))?\s*[?.]*$"
            r"|\bfind\s+(?:the\s+|my\s+)?(?:path|location)\s+(?:of|for)\s+(\S+?)(?:\s+(?:executable))?\s*[?.]*$"
            r"|^where\s+(\S+?)(?:\s+is\s+(?:installed|located))?\s*[?.]*$",
            normalized_input, re.IGNORECASE,
        )
        if where_match:
            raw_target = next(g for g in where_match.groups() if g is not None)
            target = raw_target.strip().rstrip("?.").lower()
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
                parameters={"query": original_input, "reason": "Arbitrary command execution is not supported. SentinelAI only supports designated diagnostic terminal commands."},
                outcome=PlanOutcome.UNSUPPORTED,
            )

        return Plan(
            intent="chat",
            tool="llm",
            parameters={"prompt": original_input},
            outcome=PlanOutcome.CHAT,
        )

    # ═══════════════════════════════════════════════════════════════
    # Static helpers
    # ═══════════════════════════════════════════════════════════════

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
            r"\bgitub\b": "github",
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
        if (path.startswith('"') and path.endswith('"')) or (path.startswith("'") and path.endswith("'")):
            path = path[1:-1].strip()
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
