"""Controlled terminal tool for safe diagnostics."""

from __future__ import annotations

import subprocess
import time
from typing import Any

from app.config.settings import TERMINAL_COMMAND_TIMEOUT_SECONDS, TERMINAL_MAX_OUTPUT_CHARACTERS
from app.core.logger import RequestLogger
from app.core.timing import timer_scope
from app.models.plan import Plan
from app.tools.base import Tool
from app.tools.result import ExecutionResult
from app.tools.terminal.policy import CommandPolicy

logger = RequestLogger("SentinelAI.TerminalTool")


class TerminalTool(Tool):
    """Executes safe diagnostic commands under a strict allowlist.

    Uses shell=False and fixed arguments mapped inside CommandPolicy.
    """

    def execute(self, plan: Plan) -> ExecutionResult:
        intent = plan.intent
        params = plan.parameters or {}

        logger.info("TerminalTool executing operation '%s'...", intent)

        try:
            executable, args = CommandPolicy.validate_and_resolve(intent, params)
        except ValueError as exc:
            logger.warning("Terminal command rejected by CommandPolicy: %s", exc)
            return ExecutionResult(
                success=False,
                message=f"Terminal command rejected: {exc}",
                data={"error": str(exc)},
            )

        cmd_list = [executable] + args
        logger.info("Executing command: %s", " ".join(cmd_list))

        start_time = time.perf_counter()
        try:
            res = subprocess.run(
                cmd_list,
                shell=False,
                capture_output=True,
                text=True,
                timeout=TERMINAL_COMMAND_TIMEOUT_SECONDS,
                check=False,
            )
            elapsed = (time.perf_counter() - start_time) * 1000.0
            logger.info("Command completed with exit code %d in %.1f ms", res.returncode, elapsed)

            # Combine stdout and stderr safely
            output = ""
            if res.stdout:
                output += res.stdout
            if res.stderr:
                if output:
                    output += "\n"
                output += res.stderr

            output = output.strip()

            truncated = False
            if len(output) > TERMINAL_MAX_OUTPUT_CHARACTERS:
                output = output[:TERMINAL_MAX_OUTPUT_CHARACTERS] + "\n[output truncated]"
                truncated = True

            return ExecutionResult(
                success=(res.returncode == 0),
                message=output or "No output returned.",
                data={
                    "exit_code": res.returncode,
                    "output_length": len(output),
                    "truncated": truncated,
                    "executable": executable,
                    "args": args,
                },
            )

        except subprocess.TimeoutExpired:
            logger.error("Terminal command timed out after %s seconds.", TERMINAL_COMMAND_TIMEOUT_SECONDS)
            return ExecutionResult(
                success=False,
                message="Terminal operation timed out.",
                data={"error": "TimeoutExpired"},
            )
        except FileNotFoundError:
            logger.error("Executable '%s' not found.", executable)
            return ExecutionResult(
                success=False,
                message=f"Executable '{executable}' not found.",
                data={"error": "FileNotFoundError"},
            )
        except PermissionError:
            logger.error("Permission denied for executable '%s'.", executable)
            return ExecutionResult(
                success=False,
                message="Permission denied executing command.",
                data={"error": "PermissionError"},
            )
        except OSError as exc:
            logger.error("OS Error executing command: %s", exc)
            return ExecutionResult(
                success=False,
                message="Terminal command execution failed due to an OS error.",
                data={"error": str(exc)},
            )
        except Exception as exc:
            logger.error("Unexpected error executing terminal command: %s", exc, exc_info=True)
            return ExecutionResult(
                success=False,
                message="Terminal command execution failed.",
                data={"error": str(exc)},
            )
