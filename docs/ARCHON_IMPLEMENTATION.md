# ARCHON — Filesystem Sandbox Authority
## Implementation Ledger

**Status**: Phase A6 Complete — Aegis/Archon boundary specification documented  
**Baseline test count**: 719  
**Start date**: 2026-10-01  
**Authoritative document**: This file tracks every phase, decision, and invariant.

---

## Phase A0 — Reconnaissance Results

### 1. Existing Filesystem Infrastructure

The codebase already has a partial path-validation system:

| File | Role | Status |
|------|------|--------|
| `app/tools/filesystem/config.py` | `AllowedRoot`, `FileOperation`, `BLOCKED_PATTERNS`, `create_default_roots()` | EXISTS — **hardcoded roots, must be replaced** |
| `app/tools/filesystem/validator.py` | `PathValidator` — validates paths against allowed roots | EXISTS — good implementation, preserved |
| `app/tools/filesystem/tool.py` | `FilesystemTool` — reads files, lists directories | EXISTS — passes through PathValidator |
| `app/tools/filesystem/capability.py` | Capability metadata for planner | EXISTS — no changes needed |

#### Current `create_default_roots()` — SECURITY PROBLEM

```python
def create_default_roots() -> list[AllowedRoot]:
    home = Path.home()
    return [
        AllowedRoot(path=home / "Documents", readable=True, writable=True),
        AllowedRoot(path=home / "OneDrive" / "Documents", readable=True, writable=True),
        AllowedRoot(path=home / "Desktop", readable=True, writable=True),
        AllowedRoot(path=home / "OneDrive" / "Desktop", readable=True, writable=True),
        AllowedRoot(path=home / "Downloads", readable=True, writable=False),
        AllowedRoot(path=Path("D:/"), readable=True, writable=True),  # ENTIRE D: DRIVE!
    ]
```

**Problems**:
1. D:/ includes SentinelAI project directory (not explicitly trusted, but implicitly accessible)
2. All roots are hardcoded — user has zero control
3. No "deny by default" — access always exists on startup
4. No persistence of user-approved roots
5. GUI has no sandbox management UI

### 2. Internal Infrastructure Filesystem Access (NOT going through Archon)

These are internal agent infrastructure writes that are EXEMPT from Archon by design:

| Location | Purpose | Archon scope? |
|----------|---------|---------------|
| `app/utils/logger.py` — `logs/` dir + `sentinel.log` | Application log file | NO — internal infrastructure |
| `app/tools/chat/tool.py` — `logs/last_prompt.txt` | Debug prompt dump | NO — internal infrastructure |
| `app/evaluation/storage.py` — JSONL files | Evaluation data | NO — internal infrastructure |
| `app/tools/application/database.py` — `~/.sentinelai/applications.json` | App registry | NO — internal infrastructure |
| `app/tools/application/scanner.py` — scans PATH | App discovery | NO — internal infrastructure |
| `app/gui/widgets/settings_view.py` — `os.startfile(logs_dir)` | Opens logs in Explorer (UI action) | NO — not a data read |

### 3. User-Facing Filesystem Access (MUST go through Archon)

| Intent | Tool | Parameters | Archon enforced? |
|--------|------|-----------|-----------------|
| `read_file` | `filesystem` | `path` | YES — currently via `PathValidator` |
| `list_directory` | `filesystem` | `path` | YES — currently via `PathValidator` |

### 4. PathValidator — Security Assessment

**Good**:
- Uses `canonical.relative_to(root_resolved)` — component-aware containment check (NOT string prefix) ✓
- Calls `Path.resolve(strict=False)` — canonicalizes `..` components ✓
- Case-insensitive blocked pattern matching ✓
- Per-root read/write/delete permission model ✓

**Gaps** (to fill in Archon):
- No symlink/junction/reparse point defense beyond `resolve()`
- No configurable/persistent sandbox roots
- No Windows-specific path normalization (drive letter casing)
- No "empty roots = deny all" enforcement (currently `create_default_roots()` always populates)

### 5. ContextManager / ArtifactStore

`ArtifactStore` is **pure in-memory** — no disk writes. Safe. ✓  
`ContextManager.capture()` captures artifacts in memory only. ✓

### 6. Test Coverage of Filesystem

Existing tests (all passing in baseline of 719):
- `tests/test_filesystem_config.py` — 15 tests for `AllowedRoot`, `FileOperation`, `create_default_roots`, `BLOCKED_PATTERNS`, size limits
- `tests/test_path_validator.py` — 34 tests for `PathValidator` (valid paths, traversal, blocked patterns, permissions, multiple roots, logging)
- `tests/test_filesystem_tool.py` — ~70 tests for `FilesystemTool`
- `tests/test_filesystem_directory.py` — ~20 tests for directory listing

---

## Architecture Decision: What IS Archon

Archon is **not a new class on top of `FilesystemTool`**. Archon IS the reformed sandbox configuration system:

```
User approves directory D:\Projects
           ↓
    SandboxConfig (persisted, user-controlled)
           ↓
    PathValidator(roots=config.get_roots())
           ↓
    FilesystemTool (unchanged interface)
```

Archon's components:
1. **`SandboxConfig`** — replaces `create_default_roots()`: empty by default, user-managed, persisted to `~/.sentinelai/sandbox.json`
2. **`PathValidator`** — largely unchanged, but receives dynamic roots from `SandboxConfig`
3. **`FilesystemTool`** — receives a `PathValidator` configured by `SandboxConfig`
4. **Archon Authority** — thin facade class exposing the sandbox audit/inspection API
5. **GUI sandbox manager** — new panel in SettingsView to add/remove/view approved roots

---

## Phase Plan

| Phase | Goal | Files |
|-------|------|-------|
| A0 | Reconnaissance (DONE) | — |
| A1 | `SandboxConfig` — user-controlled, empty-by-default, persisted | NEW `app/tools/filesystem/sandbox.py` + `tests/test_archon_sandbox.py` |
| A2 | Secure path resolution hardening (Windows symlink/reparse/junction defense) | MODIFY `validator.py` |
| A3 | `ArchonAuthority` — inspection + audit API | NEW `app/archon/__init__.py`, `app/archon/authority.py` |
| A4 | Migrate `FilesystemTool` to use `SandboxConfig` | MODIFY `tool.py`, `registry.py` |
| A5 | Security hardening tests | NEW `tests/test_archon_security.py` |
| A6 | Aegis/Archon boundary — document only, no code changes | UPDATE `docs/ARCHON_IMPLEMENTATION.md` |
| A7 | GUI sandbox management (view/add/remove approved roots) | MODIFY `settings_view.py` |
| A8 | Final certification — all 18 invariants verified | NEW `tests/test_archon_certification.py` |

---

## Core Invariants (Never Violate)

1. **DENY BY DEFAULT** — `SandboxConfig` with no approved roots means zero filesystem access
2. **LLM cannot grant access** — `SandboxConfig` only modified through `GuiController.add_sandbox_root()` or CLI flag
3. **Planner cannot bypass Archon** — `FilesystemTool` always calls `PathValidator` first
4. **GUI cannot bypass Archon** — `GuiController` only modifies `SandboxConfig`; all reads go through `FilesystemTool`
5. **ArtifactStore/ContextResolver cannot bypass Archon** — both are in-memory only (already true)
6. **Never use string-prefix containment** — always use `path.relative_to()` (already true in `PathValidator`)
7. **Resolve Windows paths safely** — normalize drive letter casing, handle UNC paths
8. **Defend against symlink/junction/reparse escapes** — detect and reject reparse points that escape approved roots
9. **Fail closed on uncertainty** — if resolution fails, deny access
10. **Do NOT auto-trust SentinelAI project directory** — no implicit roots

---

## Progress Log

| Date | Phase | Status | Notes |
|------|-------|--------|-------|
| 2026-10-01 | A0 | ✅ COMPLETE | Baseline: 719 tests. Prior work committed. |
| 2026-10-01 | A1 | ✅ COMPLETE | 48 new tests. Regression: 767 passed. `create_default_roots()` preserved (legacy migration rule). |
| 2026-10-01 | A2 | ✅ COMPLETE | 34 new tests. Regression: 801 passed. PathValidator hardened with _safe_resolve, _normalize_drive, _is_reparse_point, _check_no_escaping_reparse_points. |
| 2026-10-01 | A3 | ✅ COMPLETE | 21 new tests. Regression: 822 passed. ArchonAuthority thin facade in app/archon/. |
| 2026-10-01 | A4 | ✅ COMPLETE | 17 new tests. Regression: 839 passed. FilesystemTool migrated to ArchonAuthority; create_default_roots no longer active authority. |
| 2026-10-01 | A5 | ✅ COMPLETE | 24 new tests. Regression: 863 passed. Dedicated security test suite in tests/test_archon_security.py. Null byte rejection & persistence loading validation added. |
| 2026-10-01 | A6 | ✅ COMPLETE | Aegis/Archon boundary specification documented (zero code changes). Regression: 863 passed. |
| — | A7 | PENDING | |
| — | A8 | PENDING | |

---

## Phase A6 — Aegis / Archon Boundary Specification

### 1. Authority Hierarchy

The SentinelAI architecture enforces a strict four-layer authority hierarchy:

```
    SentinelAI
       │
       ▼
    Cosmos ── Application / Desktop Authority (lifecycle, system-level orchestration)
       │
       ▼
    Aegis  ── Governance / Policy / Risk / Confirmation Authority (PolicyEngine)
       │
       ▼
    Archon ── Filesystem Sandbox Authority (SandboxConfig, ArchonAuthority, PathValidator)
       │
       ▼
    ToolExecutor / FilesystemTool ── Execution Boundary (Pure File I/O)
```

### 2. Core Responsibility Separation

| Boundary Layer | Responsible Component(s) | Primary Authority Domain | Does NOT Own |
|---|---|---|---|
| **Aegis** | `PolicyEngine`, Policy Rules | Intent authorization, Risk tier classification (LOW/MEDIUM/HIGH), User confirmation gating, Capability matching. | Target path canonicalization, sandbox root containment, reparse-point resolution, file I/O operations. |
| **Archon** | `SandboxConfig`, `ArchonAuthority`, `PathValidator` | Filesystem target validation, user-approved sandbox root storage, drive normalization, system directory blocklists, Windows reparse-point defense. | Intent risk evaluation, user confirmation prompts, LLM policy rules, file I/O operations. |
| **Execution** | `ToolExecutor`, `FilesystemTool` | Safe UTF-8 file reading, size limit enforcement, binary content detection, directory item iteration. | Policy authorization, sandbox root management, path security validation logic. |

### 3. Sequential Dual-Gate Pipeline

Every filesystem request follows a mandatory, non-bypassable sequential dual-gate pipeline:

```
                       User Request / Plan
                                │
                                ▼
         ┌──────────────────────────────────────────────┐
         │ Gate 1: Aegis / PolicyEngine                 │
         │ Evaluates: Intent ("read_file"), Risk Tier,  │
         │ User Confirmation & Policy Rules.            │
         └──────────────────────┬───────────────────────┘
                                │ (Passes Policy)
                                ▼
         ┌──────────────────────────────────────────────┐
         │ Gate 2: Archon / ArchonAuthority             │
         │ Evaluates: Target Path Containment in        │
         │ SandboxConfig, Reparse Points, System Block. │
         └──────────────────────┬───────────────────────┘
                                │ (Passes Sandbox Validation)
                                ▼
         ┌──────────────────────────────────────────────┐
         │ Execution: FilesystemTool                    │
         │ Performs: File I/O (stat, open, read_text).  │
         └──────────────────────────────────────────────┘
```

### 4. Non-Interference & Invariant Contracts

1. **Dual-Gate Invariant (Sequential AND)**: An operation executes if and only if **BOTH** Gate 1 (Aegis) AND Gate 2 (Archon) approve. Failure at either gate immediately halts execution and returns an error `ExecutionResult`.
2. **Aegis Cannot Bypass Archon**: Even if Aegis/PolicyEngine evaluates a request as LOW risk or explicitly confirmed by the user, Archon/PathValidator will STILL reject the request if the target path is outside approved sandbox roots or escapes via a symlink/junction.
3. **Archon Cannot Bypass Aegis**: Even if a target path lies inside an approved `SandboxConfig` root, the operation will STILL be rejected if Aegis/PolicyEngine blocks the intent or if user confirmation is denied.
4. **No Privilege Escalation**: Neither layer can delegate its authority to the other. Aegis never makes path-containment decisions; Archon never makes intent-policy decisions.
5. **Zero Code Modifications**: Phase A6 establishes this formal architectural specification without altering existing code or test behavior.

---

## A5 Design Decisions


### Decision: Dedicated security test suite in `tests/test_archon_security.py`

A dedicated test suite was created to rigorously test Archon's security boundary invariants (24 new tests):
1. **Deny-by-default invariant**: Unconfigured sandbox denies all read/list operations.
2. **Implicit non-trust invariant**: `D:\`, project root, home, Documents, Desktop, Downloads are NOT auto-trusted.
3. **System path blocking**: `Windows`, `System32`, `Program Files`, `AppData`, `$Recycle.Bin` cannot be added as roots.
4. **Traversal attack defense**: `..` escaping root, deep traversal, and embedded null byte injection.
5. **Drive case normalisation**: `c:` vs `C:` drive manipulation.
6. **Persistence integrity**: Malformed JSON, missing keys, or tampered paths (e.g. injected `C:\Windows`) fail closed or are filtered out during load.
7. **Boundary isolation**: Planner/LLM parameters cannot inject roots or bypass validation; `ArchonAuthority` exposes no root mutation or file I/O methods.

### Decision: Security hardening refinements in core Archon modules

During A5 security testing, two defensive refinements were added:
1. **Null byte rejection**: `PathValidator.validate()` checks for `\x00` characters at step 1 before OS path resolution, raising `PathValidationError("Null bytes are not permitted in file paths.")`.
2. **Persistence load validation**: `SandboxConfig._load()` validates each persisted path entry via `_resolve_and_validate()` during JSON deserialization, preventing tampered configuration files from loading restricted system directories like `C:\Windows`.


---

## A4 Design Decisions


### Decision: FilesystemTool migrated to ArchonAuthority by default

`FilesystemTool` now accepts `authority: ArchonAuthority | None = None` and defaults to constructing `ArchonAuthority()` (which binds to the persistent `SandboxConfig`).
- An empty sandbox results in immediate denial for all read and directory listing requests.
- No default roots (`D:\`, `~/Documents`, etc.) are auto-approved.
- All requests pass through `PathValidator` via `ArchonAuthority.validate_path()`.

### Decision: create_default_roots() is no longer the active authority

`create_default_roots()` is preserved in `app/tools/filesystem/config.py` for legacy compatibility, but it is **no longer imported or called** by `FilesystemTool` or `create_default_registry`.
- The only remaining calls are in `tests/test_filesystem_config.py` (unit testing the legacy helper function itself).
- Zero production code relies on `create_default_roots()`.

### Decision: Backwards compatibility preserved

`FilesystemTool(validator=...)` continues to be supported for existing tests and callers:
- If a `PathValidator` is provided explicitly (positionally or as a keyword argument), `FilesystemTool` directly validates via that validator.
- If omitted, `FilesystemTool` uses `ArchonAuthority`.

### Decision: Circular import prevention

`app/tools/filesystem/tool.py` uses `TYPE_CHECKING` for type annotations and imports `ArchonAuthority` inside `__init__` only when default instantiation is required. This cleanly eliminates the circular import cycle between `app.tools.filesystem` and `app.archon.authority`.

### Decision: create_default_registry optional injection

`create_default_registry` in `app/tools/registry.py` now accepts an optional `authority: ArchonAuthority | None = None` parameter and wires it to `FilesystemTool(authority=authority)`. Existing callers without the parameter continue to work with default settings.


---

## A3 Design Decisions

### Decision: ArchonAuthority is a pure facade — zero logic duplication

`ArchonAuthority` delegates:
- Sandbox configuration and approved root storage to `SandboxConfig`.
- Path resolution, component-aware containment, drive normalization, system path blocking, and reparse-point inspection to `PathValidator`.

It does not duplicate any containment, resolution, or permission logic.

### Decision: Zero filesystem I/O operations in ArchonAuthority

`ArchonAuthority` does NOT read, write, delete, or list directory contents. It does NOT invoke subprocesses or shell commands. It is strictly an inspection and authorization authority facade. Actual file operations remain exclusively in `FilesystemTool` (to be migrated in A4).

### Decision: Zero root-mutation API on ArchonAuthority

`ArchonAuthority` does not expose `add_root()`, `remove_root()`, or `clear()`. The LLM and Planner have zero mechanisms to mutate approved filesystem roots. Root management is strictly user-controlled via `SandboxConfig`.

### Decision: Structured inspection and non-raising authorization check

`ArchonAuthority` exposes:
- `is_configured() -> bool`: True if at least one approved root is configured.
- `is_empty() -> bool`: True if no roots are approved (deny-all state).
- `get_roots() -> list[AllowedRoot]`: Returns a safe list of approved roots.
- `list_roots() -> list[dict]`: Serializable summary for GUI/auditing.
- `inspect() -> dict`: Comprehensive audit snapshot without exposing sensitive internal state.
- `validate_path(path, operation) -> ValidatedPath`: Raises `PathValidationError` if denied.
- `check_authorization(path, operation) -> ArchonAuthorizationResult`: Returns structured result with `allowed`, `reason`, `canonical_path`, `root`, and `operation` without raising.

### Explicit Non-Scope Confirmations for A3:
- A3 does NOT migrate `FilesystemTool`.
- A3 does NOT remove `create_default_roots()`.
- A3 does NOT add GUI management.
- A3 does NOT implement A5 certification.


---

## A2 Design Decisions

### Decision: Three gaps addressed — no more, no less

A2 adds exactly three hardening properties to `PathValidator`:

1. **Fail-closed on resolution errors** — `_safe_resolve()` wraps `resolve(strict=False)` in
   `try/except (OSError, ValueError)` and converts any failure to `PathValidationError`.
   This prevents unusual inputs (null bytes in paths, very long paths, OS errors) from
   surfacing as unhandled exceptions that could terminate or confuse the request pipeline.

2. **Drive letter normalisation** — `_normalize_drive()` uppercases the drive letter
   (`c:` → `C:`) on both the `canonical` path and each `root_resolved` path before
   calling `relative_to()`. On Windows, `resolve()` already normalises via `GetLongPathNameW`
   but defence-in-depth handles roots constructed from user-supplied lowercase drive strings
   at `AllowedRoot` creation time. This is a no-op on non-Windows platforms.

3. **Reparse-point containment scan** — `_check_no_escaping_reparse_points()` walks
   each existing directory component of the relative path (between root and target)
   using `os.lstat()` to detect reparse points WITHOUT following them, then re-resolves
   with `strict=True` to obtain the actual target, and verifies the target is within
   the approved root. Dangling/dead reparse points (where `strict=True` resolution fails)
   are denied because their safety cannot be confirmed.

### Decision: Reparse scan stops at first non-existent component

For write operations, the target file typically doesn't exist yet. The scan stops at
the first component that `Path.exists()` returns False for — this correctly handles
new file writes while still scanning all existing intermediate directories.

### Decision: System-path blocking rule NOT broadened

The A1 decision about system-path blocking in `SandboxConfig._check_not_system_path()`
(final-component + top-2-level ancestor check) was NOT changed in A2 as directed.
The corresponding distinction:
- `C:\Users\x\AppData` → BLOCK (final component = AppData)
- `C:\Users\x\AppData\Local\Temp\pytest...\workspace` → ALLOW (final component = workspace)

### Decision: No changes to PolicyEngine, Planner, ToolExecutor, GUI

A2 is purely a `PathValidator` hardening change. No other module was modified.

### Files Changed in A2

| File | Change |
|------|--------|
| `app/tools/filesystem/validator.py` | Added `_normalize_drive`, `_is_reparse_point`, `_safe_resolve` helpers; updated `validate()`, `_find_matching_root()`, added `_check_no_escaping_reparse_points()` |
| `tests/test_archon_path_hardening.py` | NEW — 34 tests covering all A2 additions |
| `docs/ARCHON_IMPLEMENTATION.md` | Updated status + decisions |


---

## A1 Design Decisions

### Decision: `create_default_roots()` is NOT removed in A1

**Rationale**: Legacy migration rule requires confirming all callers before removal.
`create_default_roots()` is still referenced by `FilesystemTool.__init__()` as its
default validator constructor. Removing it without migrating `FilesystemTool` would
break the existing tool and all existing filesystem tests. That migration is Phase A4.

**Status**: `create_default_roots()` marked DEPRECATE. Will be REMOVED in A4.

### Decision: System path blocking uses final-component + top-level-ancestor check

**Rationale**: Blocking ALL components would reject pytest's `tmp_path` (which lives
under `C:\Users\x\AppData\Local\Temp`). The correct rule:

1. Block if the **final component** of the candidate root is a restricted name
   (`C:\Windows`, `C:\Program Files`, `C:\Users\x\AppData`).
2. Block if a restricted name appears in the **first 2 path levels** (drive + 1 dir),
   catching cases like `C:\Windows\System32` where the terminal is not blocked but
   the parent is.

This correctly allows `C:\Users\x\AppData\Local\Temp\myproject` as a root while
blocking `C:\Users\x\AppData`.

### Decision: `SandboxConfig` is config-only — no PathValidator coupling in A1

`SandboxConfig` in A1 is a pure configuration module. It returns `list[AllowedRoot]`
via `get_roots()`. The wiring to `PathValidator` and `FilesystemTool` is Phase A4.
This keeps A1 minimal and independently testable.

### Decision: Persistence uses atomic write pattern (write_text)

`Path.write_text()` on Python 3.13 / Windows writes atomically enough for our use
case. Production-grade atomic rename is deferred to A5 hardening if required.

