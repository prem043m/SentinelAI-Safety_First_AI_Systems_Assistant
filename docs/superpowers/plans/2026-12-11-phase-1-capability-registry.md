# SentinelAI Phase 1 — Manifest-Driven Capability Registry Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the static policy and capability tables in `app/policy/rules.py` (`POLICY_RULES`, `INTENT_TOOL_BINDING`, `IMPLEMENTED_INTENTS`, `FILESYSTEM_IMPLEMENTED_INTENTS`, `SUPPORTED_FILESYSTEM_PERMISSIONS`) with a manifest-driven `ManifestRegistry` that serves as the single source of truth for `PolicyEngine`, `ToolExecutor`, `FilesystemTool`, `SettingsView`, the planner's `CapabilityRegistry` / `DefaultPromptBuilder`, and user-approved app/folder scopes.

**Architecture:** Introduce an immutable manifest layer (`app/registry/`) with strict JSON schema validation, built-in manifests for all 23 existing intents across 8 tool domains (`llm`, `clipboard`, `filesystem`, `application`, `browser`, `terminal`, `system`, `unknown`), and a `ManifestRegistry` that merges built-ins with user JSON manifests (`~/.sentinelai/capabilities/`), enforcing built-in risk/confirmation/binding floors and quarantining malformed or privilege-escalating files. Preserve exact behavioral parity via a golden snapshot test before removing the old static constants.

**Tech Stack:** Python 3.11+, stdlib `dataclasses`, `json`, `pathlib`, `enum`, `pytest`.

**Spec:** `docs/superpowers/specs/2026-12-02-sentinelai-agent-platform-design.md` (Section 7 & 8).  
**Roadmap:** `docs/superpowers/plans/2026-12-03-sentinelai-roadmap.md` (Phase 1, lines 37–46).

## Global Constraints
- Full suite `QT_QPA_PLATFORM=offscreen .\.Senv\Scripts\python.exe -m pytest tests -q` must stay green at every task (`1088+ passed, 0 failed`).
- Migration rule: **never** delete static tables in `app/policy/rules.py` until the golden snapshot test proves the `ManifestRegistry`-backed wrappers produce identical results.
- Invariants unchanged: planners are inert; `PolicyEngine` then `ToolExecutor` enforce `(intent, tool)` double check; Archon deny-by-default sandbox cannot be widened by manifests; unknown capability/intent fails closed; model/LLM cannot register, modify, or approve manifests.
- Every task includes security tests verifying: no risk downgrade below built-in floor, no tool rebinding of existing intents, and quarantine (never partial loading) of malformed/adversarial manifests.

## Review Focus
1. All 23 intents in today's `POLICY_RULES` (14 implemented + 8 defined-but-unimplemented + `unsupported_operation`) and the legacy secondary `"chat"` binding (`{"llm", "chat"}`) are represented identically by built-in manifests (Task 1 & Task 3).
2. `load_manifest_from_dict` / `load_manifest_file` reject unknown keys, non-bool `"false"`/`"0"` flags, and duplicate intents with `ManifestValidationError` (Task 2).
3. A user JSON manifest in `~/.sentinelai/capabilities/` that tries to lower risk, disable confirmation, enable an unimplemented built-in op, or rebind an intent to another tool is rejected and quarantined as `<file>.corrupt-<ts>` without affecting valid manifests (Task 4).
4. `DefaultPromptBuilder` and `CapabilityLoader` expose only `allowed=True` & `implemented=True` capabilities from the unified source so small local models are never prompted with unimplemented intents (Task 6).
5. Approved apps (`ApplicationDatabase`) and approved Archon folders (`SandboxConfig`) project read-only manifest entries with scoped permissions while preserving existing persistence stores (Task 7).

---

### Task 1: Golden snapshot test for existing policy & capability tables

**Files:**
- Create: `tests/test_registry_golden.py`

**Interfaces:** None (locks down the exact current constants in `app/policy/rules.py` as literal Python dictionaries/sets).

- [ ] **Step 1: Write `tests/test_registry_golden.py`** freezing the exact current literals of:
  - `GOLDEN_POLICY_RULES` (all 23 entries: `chat`, `read_clipboard`, `write_clipboard`, `open_browser`, `open_url`, `search_web`, `browser_download`, `browser_automation`, `open_application`, `create_folder`, `read_file`, `list_directory`, `delete_file`, `delete_folder`, `shutdown`, `shutdown_system`, `python_version`, `git_version`, `whoami`, `hostname`, `system_info`, `where`, `unsupported_operation`).
  - `GOLDEN_INTENT_TOOL_BINDING` (all 23 bindings, including `chat -> frozenset({"llm", "chat"})`).
  - `GOLDEN_FILESYSTEM_IMPLEMENTED_INTENTS` (`frozenset({"read_file", "list_directory"})`).
  - `GOLDEN_IMPLEMENTED_INTENTS` (all 14 implemented intents).
  - `GOLDEN_SUPPORTED_FILESYSTEM_PERMISSIONS` (`{"read": True, "write": False, "delete": False}`).
  Assert `app.policy.rules` matches every literal and every key of `POLICY_RULES` has an entry in `INTENT_TOOL_BINDING`.
- [ ] **Step 2: Run** `.\.Senv\Scripts\python.exe -m pytest tests/test_registry_golden.py -v`. Expected: PASS (locks baseline before migration).
- [ ] **Step 3: Commit** `test: add golden snapshot for policy and capability tables`.

---

### Task 2: Strict manifest models & JSON validation (`app/registry/manifest.py`)

**Files:**
- Create: `app/registry/__init__.py`, `app/registry/manifest.py`
- Test: `tests/test_registry_manifest.py`

**Interfaces:**
- `ManifestValidationError(ValueError)` with `.reason: str`.
- `ManifestSource(str, Enum)`: `BUILTIN = "builtin"`, `USER = "user"`, `APP = "app"`, `FOLDER = "folder"`.
- `OperationSpec` (frozen slotted dataclass):
  - `intent: str`, `risk: RiskLevel`, `confirmation: bool`, `allowed: bool = True`, `implemented: bool = False`, `params_schema: Mapping[str, Any]` (`MappingProxyType`), `description: str = ""`, `extra_tools: tuple[str, ...] = ()`.
- `CapabilityManifest` (frozen slotted dataclass):
  - `name: str`, `tool: str`, `operations: tuple[OperationSpec, ...]`, `source: ManifestSource = ManifestSource.BUILTIN`, `version: str = "1.0.0"`, `description: str = ""`, `scopes: tuple[str, ...] = ()`.
- `load_manifest_from_dict(data: Mapping[str, Any], *, source: ManifestSource = ManifestSource.USER) -> CapabilityManifest`
- `load_manifest_file(path: Path, *, source: ManifestSource = ManifestSource.USER) -> CapabilityManifest`
- Strict validation rules: reject unknown keys at manifest and operation levels, require strict `bool` (not string `"false"` or `"true"`), require non-empty `name`/`tool`/`intent`/`operations`, reject duplicate intent names within a manifest, validate `RiskLevel` enum values case-insensitively (`LOW`/`MEDIUM`/`HIGH`/`CRITICAL`), reject non-dict `params_schema`.

- [ ] **Step 1: Write failing tests** in `tests/test_registry_manifest.py`:
  - `test_valid_manifest_roundtrip_from_json`
  - `test_unknown_top_level_field_rejected`
  - `test_unknown_operation_field_rejected`
  - `test_non_boolean_confirmation_or_allowed_rejected` (e.g. `"confirmation": "false"` raises `ManifestValidationError`)
  - `test_duplicate_intent_within_manifest_rejected`
  - `test_invalid_risk_level_rejected`
  - `test_empty_operations_or_tool_rejected`
- [ ] **Step 2: Run** `.\.Senv\Scripts\python.exe -m pytest tests/test_registry_manifest.py -v`. Expected: FAIL (`ModuleNotFoundError: No module named 'app.registry'`).
- [ ] **Step 3:** Implement `app/registry/__init__.py` and `app/registry/manifest.py`.
- [ ] **Step 4: Run** `.\.Senv\Scripts\python.exe -m pytest tests/test_registry_manifest.py -v`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(registry): add strict CapabilityManifest and OperationSpec models`.

---

### Task 3: Built-in manifests for all tool domains (`app/registry/builtins.py`)

**Files:**
- Create: `app/registry/builtins.py`
- Test: `tests/test_registry_builtins.py`

**Interfaces:**
- `build_builtin_manifests() -> tuple[CapabilityManifest, ...]` returning 8 manifests:
  1. `chat` (`tool="llm"`): `chat` (`extra_tools=("chat",)`).
  2. `clipboard` (`tool="clipboard"`): `read_clipboard`, `write_clipboard`.
  3. `filesystem` (`tool="filesystem"`): `read_file`, `list_directory`, `create_folder` (`implemented=False`), `delete_file` (`implemented=False`), `delete_folder` (`implemented=False`).
  4. `application` (`tool="application"`): `open_application`.
  5. `browser` (`tool="browser"`): `open_url`, `search_web`, `open_browser` (`implemented=False`), `browser_download` (`implemented=False`), `browser_automation` (`allowed=False, implemented=False`).
  6. `terminal` (`tool="terminal"`): `python_version`, `git_version`, `whoami`, `hostname`, `system_info`, `where`.
  7. `system` (`tool="system"`): `shutdown` (`implemented=False`), `shutdown_system` (`implemented=False`).
  8. `unknown` (`tool="unknown"`): `unsupported_operation` (`allowed=False, implemented=False`).
- Also cross-check parameter schemas against existing `app/tools/*/capability.py` providers so descriptions/params stay consistent.

- [ ] **Step 1: Write failing tests** in `tests/test_registry_builtins.py`:
  - `test_builtin_manifests_cover_all_eight_domains` (`llm`, `clipboard`, `filesystem`, `application`, `browser`, `terminal`, `system`, `unknown`).
  - `test_builtin_manifests_match_golden_rules_and_bindings` (derived dicts/sets from `build_builtin_manifests()` equal `GOLDEN_POLICY_RULES`, `GOLDEN_INTENT_TOOL_BINDING`, `GOLDEN_IMPLEMENTED_INTENTS`).
  - `test_builtin_implemented_intents_match_capability_providers` (every intent in `app/tools/*/capability.py` exists in `build_builtin_manifests()` with matching `tool_name`).
- [ ] **Step 2: Run.** Expected: FAIL (`ImportError`).
- [ ] **Step 3:** Implement `app/registry/builtins.py`.
- [ ] **Step 4: Run** tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat(registry): add built-in capability manifests for all tool domains`.

---

### Task 4: `ManifestRegistry` with user directory loading, floor enforcement, & quarantine (`app/registry/store.py`)

**Files:**
- Create: `app/registry/store.py`
- Modify: `app/registry/__init__.py`
- Test: `tests/test_registry_store.py`

**Interfaces:**
- `default_capabilities_dir() -> Path` (`Path.home() / ".sentinelai" / "capabilities"`).
- `class ManifestRegistry`:
  - `__init__(self, *, builtins: Iterable[CapabilityManifest] | None = None, user_dir: Path | str | None = ..., load_user_manifests: bool = True)`
  - Query API:
    - `operation(intent: str) -> OperationSpec | None`
    - `tools_for(intent: str) -> frozenset[str]` (unknown intent -> empty `frozenset()`)
    - `is_authorized_pair(intent: str, tool: str) -> bool`
    - `is_implemented(intent: str) -> bool`
    - `manifest_for(name: str) -> CapabilityManifest | None`
    - `all_manifests() -> tuple[CapabilityManifest, ...]`
    - `filesystem_implemented_intents() -> frozenset[str]`
    - `supported_filesystem_permissions() -> dict[str, bool]`
    - `as_policy_rules() -> dict[str, dict[str, Any]]`
    - `as_intent_tool_binding() -> dict[str, frozenset[str]]`
    - `implemented_intents() -> frozenset[str]`
    - `register_manifest(manifest: CapabilityManifest) -> None` (enforcing security invariants!)
- **Security rules enforced on user/external manifests**:
  - **Built-in floor enforcement**: Cannot lower `risk` below built-in floor (`LOW < MEDIUM < HIGH < CRITICAL`), cannot set `confirmation=False` when built-in requires `True`, cannot set `allowed=True` when built-in has `allowed=False`, cannot mark `implemented=True` when built-in is `implemented=False`.
  - **No tool rebinding**: Cannot rebind an already-registered intent to a different `tool`.
  - **Reserved tool guard**: User JSON manifests in `~/.sentinelai/capabilities/` cannot target `"system"` or `"unknown"` or invent new `implemented=True` tools that don't exist in the shipped Python runtime (`VALID_RUNTIME_TOOLS`).
  - **Quarantine on error**: Any JSON file in `user_dir` failing schema validation, JSON parsing, or security checks is renamed to `<filename>.corrupt-<ts>` (atomic/non-partial: zero operations from that file are registered) and one warning is logged.

- [ ] **Step 1: Write failing tests** in `tests/test_registry_store.py`:
  - `test_default_registry_matches_golden_snapshot`
  - `test_unknown_intent_returns_none_and_unauthorized`
  - `test_valid_user_manifest_loaded_cleanly`
  - `test_malformed_json_manifest_quarantined_and_not_partially_loaded`
  - `test_user_manifest_cannot_lower_risk_below_builtin_floor` (e.g. trying to set `write_clipboard` to `LOW` or `confirmation=False` gets rejected & quarantined)
  - `test_user_manifest_cannot_rebind_existing_intent_to_another_tool` (e.g. `read_file` -> `clipboard` rejected & quarantined)
  - `test_user_manifest_cannot_enable_unimplemented_or_disallowed_builtin` (`delete_file` -> `implemented=True` or `browser_automation` -> `allowed=True` rejected & quarantined)
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3:** Implement `app/registry/store.py` and export `ManifestRegistry` from `app/registry/__init__.py`.
- [ ] **Step 4: Run** tests + `tests/test_registry_golden.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(registry): add ManifestRegistry with security floors and quarantine`.

---

### Task 5: Wire `PolicyEngine`, `ToolExecutor`, `FilesystemTool`, `SettingsView`, and `rules.py` wrappers to `ManifestRegistry`

**Files:**
- Modify: `app/policy/rules.py`, `app/policy/engine.py`, `app/tools/executor.py`, `app/tools/filesystem/tool.py`, `app/gui/widgets/settings_view.py`
- Update tests that read raw tables (only after golden equivalence passes): `tests/test_registry_golden.py`, `tests/test_policy.py`, `tests/test_step1_correctness.py`, `tests/test_functional_remediation.py`, `tests/test_security_gate_phase10_3_z.py`
- Test: `tests/test_registry_policy_integration.py`

**Interfaces:**
- `PolicyEngine.__init__(self, registry: ManifestRegistry | None = None)` — evaluates plans via `self._registry.operation(intent)`, `self._registry.is_authorized_pair(intent, tool)`, and `self._registry.is_implemented(intent)`.
- `ToolExecutor.__init__(self, registry: dict[str, Tool], capability_registry: ManifestRegistry | None = None)` — checks `self._capability_registry.is_authorized_pair(plan.intent, plan.tool)` before dispatching.
- `app/policy/rules.py` exposes `get_default_registry() -> ManifestRegistry`, `get_policy_rule(intent)`, `is_authorized_pair(intent, tool)`, `is_implemented(intent)` backed by `ManifestRegistry`.
- Migration rule per roadmap: prove `tests/test_registry_golden.py` passes when `rules.py` functions and exported views read from `ManifestRegistry`, then remove hardcoded literal dictionaries from `app/policy/rules.py` (deriving compatibility views or migrating callers cleanly — any existing test update explicitly preserves the exact assertions through `ManifestRegistry` / `rules.py` wrappers).

- [ ] **Step 1: Write failing tests** in `tests/test_registry_policy_integration.py`:
  - `test_policy_engine_uses_injected_manifest_registry` (custom `ManifestRegistry` with a new operation evaluates according to injected manifest, while unknown intents still fail closed with `CRITICAL` risk).
  - `test_tool_executor_uses_injected_manifest_registry` (executor rejects `(intent, tool)` disallowed by injected `ManifestRegistry`).
  - `test_rules_wrappers_match_golden_snapshot` (`is_authorized_pair`, `is_implemented`, `get_policy_rule` match golden snapshot across all 23 intents).
  - `test_filesystem_tool_and_settings_permissions_read_registry`
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3:** Refactor `PolicyEngine`, `ToolExecutor`, `app/policy/rules.py`, `FilesystemTool`, and `SettingsView` to read `ManifestRegistry`. Verify `tests/test_registry_golden.py` passes against `rules.py` wrappers, then delete the duplicated static rule literals from `app/policy/rules.py` (keeping thin wrapper functions and derived read-only views or updating the 4 test files cleanly as needed so all existing tests stay green with zero weakened assertions).
- [ ] **Step 4: Run** `tests/test_registry_*.py`, `tests/test_policy.py`, `tests/test_step1_correctness.py`, and full suite. Expected: PASS.
- [ ] **Step 5: Commit** `refactor(policy): back PolicyEngine, ToolExecutor, and rules.py with ManifestRegistry`.

---

### Task 6: Unify planner `CapabilityRegistry` / `CapabilityLoader` / `DefaultPromptBuilder` with `ManifestRegistry`

**Files:**
- Modify: `app/planner/capabilities/loader.py`, `app/planner/capabilities/registry.py`, `app/planner/prompt_builder.py`
- Test: `tests/test_registry_planner_unification.py`

**Interfaces:**
- `CapabilityLoader.load_from_manifest_registry(self, manifest_registry: ManifestRegistry, package_name: str = "app.tools") -> CapabilityRegistry`:
  - Discovers rich planner metadata (`ParameterDefinition`, `ExampleDataset`, `CapabilityCategory`, `ArtifactType`) from existing `CapabilityProvider`s AND syncs/filters against `ManifestRegistry`:
    - Only intents with `op.allowed and op.implemented` in `ManifestRegistry` are exposed to the LLM prompt (`DefaultPromptBuilder` / `MarkdownPromptFormatter`).
    - Confirmation requirement (`requires_confirmation`) and `risk_level` on `IntentCapability` are synchronized from `ManifestRegistry` so planner metadata never drifts from `PolicyEngine`.
  - `CapabilityLoader.discover_and_load(...)` accepts optional `manifest_registry: ManifestRegistry | None = None` (defaulting to `get_default_registry()`), keeping existing caller signatures backward-compatible.
  - `DefaultPromptBuilder.__init__` accepts optional `manifest_registry: ManifestRegistry | None = None` and constructs `self._registry` through the unified loader.

- [ ] **Step 1: Write failing tests** in `tests/test_registry_planner_unification.py`:
  - `test_unified_capability_registry_excludes_unimplemented_and_disallowed_intents` (e.g., `delete_file`, `shutdown`, `browser_automation` never appear in `DefaultPromptBuilder().build("...")`).
  - `test_unified_capability_registry_matches_policy_confirmation_and_tool_binding` (for every intent in planner `CapabilityRegistry`, `tool_name` is authorized by `ManifestRegistry.is_authorized_pair` and `requires_confirmation == op.confirmation`).
  - `test_prompt_builder_reflects_custom_manifest_registry` (injecting a `ManifestRegistry` with a subset of tools changes the prompt sections dynamically).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3:** Implement unified loading/synchronization in `CapabilityLoader`, `CapabilityRegistry`, and `DefaultPromptBuilder` while keeping existing `test_capability_*.py` and `test_prompt_*.py` passing.
- [ ] **Step 4: Run** unified tests + `tests/test_capability_*.py` + `tests/test_prompt_*.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(planner): unify CapabilityRegistry and PromptBuilder with ManifestRegistry`.

---

### Task 7: Project user-registered apps and folders into manifest entries (`ApplicationDatabase` & `SandboxConfig`)

**Files:**
- Create: `app/registry/projections.py`
- Modify: `app/tools/application/database.py`, `app/tools/application/registry.py`, `app/tools/registry.py`, `app/registry/store.py`, `app/controller/assistant_controller.py`
- Test: `tests/test_registry_projections.py`

**Interfaces:**
- `default_seed_applications() -> tuple[Application, ...]` (backed by manifest seed data rather than scattered hardcoded logic; `bootstrap_applications()` preserved as a thin wrapper for legacy test compatibility).
- `project_applications_manifest(apps: Iterable[Application]) -> CapabilityManifest | None`:
  - Emits an `APP`-sourced manifest scoped strictly to approved applications (`app.approved is True`), bound to `tool="application"`, `intent="open_application"`, `risk=RiskLevel.LOW`, with `scopes` listing approved app IDs/names. Unapproved discovered apps are **excluded**.
- `project_sandbox_folders_manifest(roots: Iterable[AllowedRoot], manifest_registry: ManifestRegistry) -> CapabilityManifest | None`:
  - Emits a `FOLDER`-sourced manifest bound to `tool="filesystem"` listing user-approved root paths and effective permissions intersected with `manifest_registry.supported_filesystem_permissions()` (so `write`/`delete` cannot be granted via folder projection while unimplemented, and an empty sandbox yields no folder scopes).
- `ManifestRegistry.sync_user_scopes(apps: Iterable[Application], roots: Iterable[AllowedRoot]) -> None` updates/refreshes projected `APP`/`FOLDER` entries cleanly; `create_default_registry()` and `AssistantController` wire `ApplicationRegistry` + `ArchonAuthority` scopes into `ManifestRegistry` without altering `~/.sentinelai/applications.json` or `~/.sentinelai/sandbox.json` persistence formats.

- [ ] **Step 1: Write failing tests** in `tests/test_registry_projections.py`:
  - `test_only_approved_applications_appear_in_projected_manifest` (unapproved scanned apps excluded).
  - `test_projected_folders_respect_empty_sandbox_and_supported_permissions` (empty roots -> `None`; writable/deletable flags on root cannot activate unsupported `write`/`delete` permissions in Phase 1).
  - `test_projected_app_or_folder_cannot_bypass_policy_floor_or_rebind_tool`
  - `test_application_database_remains_authoritative_store` (adding/approving/unapproving via `ApplicationDatabase` updates projected manifest entries cleanly).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3:** Implement `app/registry/projections.py`, integrate `sync_user_scopes` into `ManifestRegistry`, `create_default_registry()`, and `AssistantController` (refreshing folder projection when needed without changing Archon runtime enforcement).
- [ ] **Step 4: Run** projection tests + `tests/test_application_*.py` + `tests/test_archon_*.py` + full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(registry): project approved applications and sandbox folders into ManifestRegistry`.

---

### Task 8: Close out Phase 1

**Files:**
- Modify: `docs/FUNCTIONAL_REMEDIATION.md` (mark `R0-044` capability-registry unification done), `GEMINI.md` (update baseline test count), `docs/superpowers/plans/2026-12-03-sentinelai-roadmap.md`

- [ ] **Step 1:** Run full test suite `QT_QPA_PLATFORM=offscreen .\.Senv\Scripts\python.exe -m pytest tests -q` on Windows and record new passing total.
- [ ] **Step 2:** Verify `docs/FUNCTIONAL_REMEDIATION.md` and `GEMINI.md` reflect the unified `ManifestRegistry` architecture and new test baseline.
- [ ] **Step 3: Commit and tag** `git tag phase1-done`.
