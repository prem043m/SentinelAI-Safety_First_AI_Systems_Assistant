"""Filesystem tool — safe UTF-8 file reader.

This is the **only** module in SentinelAI that performs filesystem
I/O (open, read, stat).  All other layers remain I/O-free.

Security invariants:
- Every path is validated by the ``PathValidator`` before any OS
  access occurs.
- Binary files are rejected (``UnicodeDecodeError``).
- Files exceeding ``MAX_READ_SIZE_BYTES`` are rejected before
  reading.
- Every operation (success or failure) is logged.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from app.models.plan import Plan
from app.tools.base import Tool
from app.tools.filesystem.config import (
    MAX_READ_SIZE_BYTES,
    FileOperation,
)
from app.tools.filesystem.validator import (
    PathValidationError,
    PathValidator,
    ValidatedPath,
)
from app.tools.result import ExecutionResult

if TYPE_CHECKING:
    from app.archon.authority import ArchonAuthority

logger = logging.getLogger("SentinelAI.FilesystemTool")


from app.policy.rules import FILESYSTEM_IMPLEMENTED_INTENTS  # noqa: E402


class FilesystemTool(Tool):
    """Reads UTF-8 text files safely.

    The tool validates the requested path against the Archon filesystem
    authority (or an explicitly provided PathValidator), enforces size
    limits, rejects binary files, and returns the file content in
    ``ExecutionResult.data``.

    Args:
        authority: An optional :class:`ArchonAuthority` instance.
                   When provided (or by default if validator is None),
                   all path validation is resolved against the current
                   user-approved sandbox roots in SandboxConfig.
        validator: An optional legacy :class:`PathValidator` instance,
                   preserved for backwards compatibility with existing tests.
    """

    def __init__(
        self,
        authority: ArchonAuthority | None = None,
        validator: PathValidator | None = None,
    ) -> None:
        # Backwards compatibility: allow PathValidator as first positional argument
        if isinstance(authority, PathValidator):
            validator = authority
            authority = None

        if validator is not None:
            self._validator: PathValidator | None = validator
            self._authority: ArchonAuthority | None = authority
        else:
            self._validator = None
            if authority is None:
                from app.archon.authority import ArchonAuthority

                self._authority = ArchonAuthority()
            else:
                self._authority = authority

    @property
    def authority(self) -> ArchonAuthority | None:
        """The active ArchonAuthority instance, if configured."""
        return self._authority

    @property
    def validator(self) -> PathValidator | None:
        """The active PathValidator instance, if configured directly."""
        return self._validator

    def _validate_path(
        self,
        raw_path: str,
        operation: FileOperation,
    ) -> ValidatedPath:
        """Validate raw path against active validator or Archon authority."""
        if self._validator is not None:
            return self._validator.validate(raw_path, operation)
        assert self._authority is not None
        return self._authority.validate_path(raw_path, operation)

    # Operations this tool implements. Anything else is refused rather than
    # silently treated as a read (authorization must match the operation).
    SUPPORTED_INTENTS = FILESYSTEM_IMPLEMENTED_INTENTS

    @property
    def workspace(self) -> Path | None:
        """Directory that relative paths are resolved against.

        Defaults to the first user-approved root. It never widens the
        sandbox: the resolved path is still validated against approved roots.
        """
        explicit = getattr(self, "_workspace", None)
        if explicit is not None:
            return explicit
        roots = None
        if self._validator is not None:
            roots = getattr(self._validator, "_roots", None) or getattr(self._validator, "roots", None)
        elif self._authority is not None:
            try:
                roots = self._authority.get_roots()
            except Exception:  # pragma: no cover - defensive
                roots = None
        for root in roots or ():
            candidate = getattr(root, "path", root)
            try:
                return Path(candidate)
            except TypeError:  # pragma: no cover - defensive
                continue
        return None

    def set_workspace(self, path: str | Path | None) -> None:
        """Set (or clear) the workspace used to resolve relative paths."""
        self._workspace = Path(path) if path else None

    @staticmethod
    def _is_relative_request(raw_path: str) -> bool:
        text = raw_path.strip()
        if not text or text.startswith("~"):
            return False
        if text.startswith(("/", "\\")) or (len(text) > 1 and text[1] == ":"):
            return False
        return True

    def _resolve_against_workspace(self, raw_path: str) -> str:
        """Resolve a relative request against the workspace (not the process CWD)."""
        if not self._is_relative_request(raw_path):
            return raw_path
        base = self.workspace
        if base is None:
            return raw_path
        return str(base / raw_path.strip())

    def execute(self, plan: Plan) -> ExecutionResult:
        """Execute a filesystem request.

        Args:
            plan: A ``Plan`` containing intent and parameters.

        Returns:
            An ``ExecutionResult``.
        """
        if plan.intent not in self.SUPPORTED_INTENTS:
            logger.warning("Rejected unsupported filesystem intent '%s'", plan.intent)
            return ExecutionResult(
                success=False,
                message=f"Unsupported filesystem operation '{plan.intent}'.",
            )

        requested_path: str = plan.parameters.get("path", "")
        if requested_path.strip() == "." and self.workspace is None:
            return ExecutionResult(
                success=False,
                message="No active workspace is configured. Add or select an approved folder in Settings.",
            )
        raw_path = self._resolve_against_workspace(requested_path)

        # ── 1. Path validation ────────────────────────────────────
        try:
            validated = self._validate_path(
                raw_path, FileOperation.READ,
            )
        except PathValidationError as exc:
            logger.warning(
                "Rejected (validation): '%s' — %s",
                raw_path,
                exc.reason,
            )
            message = exc.reason
            if raw_path != requested_path:
                message = (
                    f"{exc.reason} (relative path '{requested_path}' was resolved against "
                    f"the workspace '{self.workspace}'; use an absolute path or add the "
                    f"folder as an approved root.)"
                )
            return ExecutionResult(
                success=False,
                message=message,
            )

        if plan.intent == "list_directory":
            return self._list_directory(validated.canonical, plan.parameters, validated.original)
        if plan.intent == "search_files":
            return self._search_files(validated.canonical, plan.parameters, validated.original)
        if plan.intent == "file_info":
            return self._file_info(validated.canonical, validated.original)
        return self._read_file(validated.canonical, validated.original)

    _MAX_SEARCH_DEPTH_CAP = 10
    _MAX_SEARCH_RESULTS_CAP = 100

    def _file_info(self, target: Path, original_path: str) -> ExecutionResult:
        if not target.exists():
            return ExecutionResult(
                success=False,
                message=f"Path '{original_path}' does not exist.",
            )
        if target.is_symlink():
            return ExecutionResult(
                success=False,
                message=f"Symlink targets cannot be inspected: '{original_path}'.",
            )

        import dataclasses
        from app.models.file_info import FileInfo

        try:
            st = target.stat()
        except OSError as exc:
            return ExecutionResult(
                success=False,
                message=f"Cannot inspect '{original_path}': {exc}",
            )

        is_dir = target.is_dir()
        info = FileInfo(
            name=target.name or str(target),
            path=str(target),
            size=0 if is_dir else st.st_size,
            extension="" if is_dir else target.suffix,
            is_directory=is_dir,
            modified_at=st.st_mtime,
        )
        return ExecutionResult(
            success=True,
            message=f"Inspected '{original_path}' ({'directory' if is_dir else f'{info.size} bytes'}).",
            data={"file_info": dataclasses.asdict(info)},
        )

    def _search_files(self, directory: Path, parameters: dict, original_path: str) -> ExecutionResult:
        if not directory.is_dir():
            return ExecutionResult(
                success=False,
                message=f"Search root '{original_path}' is not a directory.",
            )

        raw_pattern = str(parameters.get("pattern") or "").strip()
        if not raw_pattern:
            return ExecutionResult(
                success=False,
                message="Search pattern must not be empty.",
            )

        try:
            max_depth = int(parameters.get("max_depth", 5))
        except (TypeError, ValueError):
            max_depth = 5
        max_depth = max(0, min(max_depth, self._MAX_SEARCH_DEPTH_CAP))

        try:
            max_results = int(parameters.get("max_results", 50))
        except (TypeError, ValueError):
            max_results = 50
        max_results = max(1, min(max_results, self._MAX_SEARCH_RESULTS_CAP))

        show_hidden = bool(parameters.get("show_hidden", False))

        import dataclasses
        import fnmatch
        from collections import deque
        from app.models.file_info import FileInfo

        has_glob = any(ch in raw_pattern for ch in "*?[]")
        lower_pattern = raw_pattern.lower()
        matches: list[FileInfo] = []
        queue: deque[tuple[Path, int]] = deque([(directory, 0)])

        while queue and len(matches) < max_results:
            current_dir, depth = queue.popleft()
            try:
                entries = sorted(current_dir.iterdir(), key=lambda p: p.name.lower())
            except OSError:
                continue

            for item in entries:
                if len(matches) >= max_results:
                    break
                if item.is_symlink():
                    continue
                if not show_hidden and item.name.startswith("."):
                    continue

                is_dir = item.is_dir()
                name_lower = item.name.lower()
                matched = (
                    fnmatch.fnmatch(name_lower, lower_pattern)
                    if has_glob
                    else (lower_pattern in name_lower)
                )
                if matched:
                    try:
                        st = item.stat()
                        size = 0 if is_dir else st.st_size
                        modified_at = st.st_mtime
                    except OSError:
                        size = 0
                        modified_at = 0.0
                    matches.append(
                        FileInfo(
                            name=item.name,
                            path=str(item),
                            size=size,
                            extension="" if is_dir else item.suffix,
                            is_directory=is_dir,
                            modified_at=modified_at,
                        )
                    )

                if is_dir and depth < max_depth:
                    queue.append((item, depth + 1))

        return ExecutionResult(
            success=True,
            message=f"Found {len(matches)} match(es) for '{raw_pattern}' in '{original_path}'.",
            data={
                "pattern": raw_pattern,
                "matches": [dataclasses.asdict(m) for m in matches],
            },
        )

    def _list_directory(self, directory: Path, parameters: dict, original_path: str) -> ExecutionResult:
        if not directory.is_dir():
            return ExecutionResult(
                success=False,
                message=f"Path '{original_path}' is not a directory."
            )

        filter_ext = parameters.get("filter_ext")
        sort_by = parameters.get("sort_by", "name")
        sort_desc = parameters.get("sort_desc", False)
        show_hidden = parameters.get("show_hidden", False)

        from app.models.file_info import FileInfo
        from pathlib import Path

        results: list[FileInfo] = []
        try:
            for item in directory.iterdir():
                if not show_hidden and item.name.startswith("."):
                    continue

                if filter_ext and not item.is_dir() and item.suffix.lower() != str(filter_ext).lower():
                    continue

                try:
                    stat = item.stat()
                    size = stat.st_size if not item.is_dir() else 0
                    modified_at = stat.st_mtime
                except OSError:
                    size = 0
                    modified_at = 0.0

                info = FileInfo(
                    name=item.name,
                    path=str(item),
                    size=size,
                    extension=item.suffix,
                    is_directory=item.is_dir(),
                    modified_at=modified_at,
                )
                results.append(info)
        except PermissionError:
            logger.error("List failed (permission denied): '%s'.", directory)
            return ExecutionResult(
                success=False,
                message=f"Permission denied: cannot list '{original_path}'.",
            )
        except OSError as exc:
            logger.error("List failed (OS error): '%s' — %s", directory, exc)
            return ExecutionResult(
                success=False,
                message=f"Cannot list '{original_path}': {exc}",
            )

        if sort_by == "size":
            results.sort(key=lambda x: x.size, reverse=sort_desc)
        elif sort_by == "modified_at":
            results.sort(key=lambda x: x.modified_at, reverse=sort_desc)
        else:
            results.sort(key=lambda x: x.name.lower(), reverse=sort_desc)

        total_count = len(results)
        try:
            offset = max(0, int(parameters.get("offset", 0)))
        except (TypeError, ValueError):
            offset = 0
        raw_limit = parameters.get("limit", 200)
        try:
            limit = max(1, int(raw_limit)) if raw_limit is not None else 200
        except (TypeError, ValueError):
            limit = 200

        shown = results[offset : offset + limit]
        truncated = (offset + len(shown)) < total_count or offset > 0

        display_path = str(directory) if original_path.strip() == "." else original_path
        message = self._format_directory_listing(
            display_path,
            shown,
            total_count=total_count,
            offset=offset,
            truncated=truncated,
        )

        logger.info("List successful: '%s' (%d items).", directory, total_count)

        import dataclasses
        return ExecutionResult(
            success=True,
            message=message,
            data={
                "directory_contents": [dataclasses.asdict(i) for i in shown],
                "total_count": total_count,
                "offset": offset,
                "limit": limit,
                "truncated": truncated,
            },
        )

    @staticmethod
    def _format_size(size_bytes: int) -> str:
        if size_bytes < 1024:
            return f"{size_bytes} B"
        if size_bytes < 1024 * 1024:
            return f"{size_bytes / 1024:.1f} KB"
        return f"{size_bytes / (1024 * 1024):.1f} MB"

    @classmethod
    def _format_directory_listing(
        cls,
        display_path: str,
        entries: list,
        *,
        total_count: int,
        offset: int,
        truncated: bool,
    ) -> str:
        lines: list[str] = [f"**Contents of `{display_path}`**", ""]
        if total_count == 0:
            lines.append("Directory is empty (0 items).")
            return "\n".join(lines)

        noun = "item" if total_count == 1 else "items"
        lines.append(f"{total_count} {noun} found")

        folders = [e for e in entries if e.is_directory]
        files = [e for e in entries if not e.is_directory]

        if folders:
            lines.append("")
            lines.append(f"**Folders ({len(folders)}):**")
            for folder in folders:
                lines.append(f"- `{folder.name}/`")

        if files:
            lines.append("")
            lines.append(f"**Files ({len(files)}):**")
            for file_item in files:
                lines.append(f"- `{file_item.name}` ({cls._format_size(file_item.size)})")

        if truncated:
            lines.append("")
            lines.append(
                f"*Showing {len(entries)} of {total_count} items (offset {offset}). "
                f"Specify a higher `limit` or `offset` to view remaining entries.*"
            )

        return "\n".join(lines)

    def _read_file(self, canonical: Path, original_path: str) -> ExecutionResult:
        from pathlib import Path
        # ── 2. Size check (before opening) ────────────────────────
        try:
            size = canonical.stat().st_size
        except FileNotFoundError:
            logger.warning("Read failed (not found): '%s'.", canonical)
            return ExecutionResult(success=False, message=f"File not found: '{original_path}'.")
        except PermissionError:
            logger.error("Read failed (permission denied): '%s'.", canonical)
            return ExecutionResult(success=False, message=f"Permission denied: cannot access '{original_path}'.")
        except OSError as exc:
            logger.error("Read failed (OS error during stat): '%s' — %s", canonical, exc)
            return ExecutionResult(
                success=False,
                message=f"Cannot access '{original_path}': an operating system error occurred.",
                data={"error": type(exc).__name__},
            )

        if size > MAX_READ_SIZE_BYTES:
            limit_mb = MAX_READ_SIZE_BYTES / (1024 * 1024)
            logger.warning("Read rejected (too large): '%s' is %d bytes (limit: %d bytes).", canonical, size, MAX_READ_SIZE_BYTES)
            return ExecutionResult(success=False, message=f"Cannot read '{original_path}': file size ({size:,} bytes) exceeds the {limit_mb:.0f} MB limit.")

        # ── 3. Read UTF-8 content ─────────────────────────────────
        try:
            content = canonical.read_text(encoding="utf-8")
        except IsADirectoryError:
            return self._list_directory(canonical, {}, original_path)
        except UnicodeDecodeError:
            logger.warning("Read rejected (binary): '%s' is not valid UTF-8.", canonical)
            return ExecutionResult(success=False, message=f"Cannot read '{original_path}': file appears to be binary, not UTF-8 text.")
        except FileNotFoundError:
            logger.warning("Read failed (not found after stat): '%s'.", canonical)
            return ExecutionResult(success=False, message=f"File not found: '{original_path}'.")
        except PermissionError:
            try:
                iterator = canonical.iterdir()
                try:
                    next(iterator)
                except StopIteration:
                    pass
            except NotADirectoryError:
                logger.error("Read failed (permission denied): '%s'.", canonical)
                return ExecutionResult(success=False, message=f"Permission denied: cannot read '{original_path}'.")
            except PermissionError:
                logger.error("Read failed (permission denied): '%s'.", canonical)
                return ExecutionResult(success=False, message=f"Permission denied: cannot read '{original_path}'.")
            else:
                # Path is an accessible directory that failed read_text due to directory status; list it
                return self._list_directory(canonical, {}, original_path)
        except OSError as exc:
            logger.error("Read failed (OS error): '%s' — %s", canonical, exc)
            return ExecutionResult(
                success=False,
                message=f"Cannot read '{original_path}': an operating system error occurred.",
                data={"error": type(exc).__name__},
            )

        # ── 4. Success ────────────────────────────────────────────
        logger.info("Read successful: '%s' (%d bytes).", canonical, size)

        return ExecutionResult(
            success=True,
            message=f"Successfully read '{original_path}' ({size:,} bytes).",
            data={
                "content": content,
                "path": str(canonical),
                "size_bytes": size,
                "mime_type": "text/plain; charset=utf-8",
            }
        )
