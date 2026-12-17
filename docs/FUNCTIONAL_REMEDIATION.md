# SentinelAI — Functional, State and Authorization Remediation

Applies to the code in `app_1.zip`. Each item cites the SECURITY_REMEDIATION ledger ID (R0-xxx) or the
functional finding ID (F-xx) it resolves. Regression tests: `tests/test_functional_remediation.py`.

## Design rules enforced by this change
1. **One outcome, set once.** `ExecutionRecord.outcome` / `ExecutionOutcome` (`SUCCEEDED, ANSWERED, FAILED, DENIED, UNSUPPORTED, CANCELLED, AWAITING_CONFIRMATION, ERROR`). The trace badge and activity view derive status from it via `describe_record()`; a missing decision is "Not evaluated", never "Allowed".
2. **System notices never reach the model.** Refusals, policy blocks, cancellations, confirmation prompts and pending reminders are stored with `add_notice()` and excluded by `ContextManager.prompt_history()`.
3. **Plans are lossless.** Compound requests are split on verb-led "and" / "then"; every clause becomes a step or the whole request is rejected (no silent partial execution).
4. **Authorization is bound to the operation.** `INTENT_TOOL_BINDING` is enforced by `PolicyEngine` and re-checked by `ToolExecutor`.
5. **Relative paths resolve against an explicit workspace** (default: first approved root), then go through the normal sandbox check. The sandbox is never widened.

## What changed
| ID | Change | Files |
|---|---|---|
| R0-001/002/003 | Intent↔tool binding table; policy denies mismatches (CRITICAL); executor re-checks; `FilesystemTool` accepts only `read_file`/`list_directory` | `policy/rules.py`, `policy/engine.py`, `tools/executor.py`, `tools/filesystem/tool.py` |
| R0-004 | Discovery can no longer alter an approved application record | `tools/application/database.py` |
| SEC-APP-01/02 | Strict boolean parsing of `approved`; malformed `applications.json` is quarantined and seeds reload | `tools/application/models.py`, `database.py` |
| SEC-LOG-01 | `SENTINELAI_DEBUG_PROMPT_PATH` limited to `.txt/.log` in SentinelAI log dirs or the temp dir | `tools/chat/tool.py` |
| R0-011/012 | Drive roots and the whole home directory cannot be approved; credential files (`.env`, keys, `.ssh`, …) blocked inside approved roots | `tools/filesystem/sandbox.py`, `validator.py` |
| F-01/02/03 | Canonical outcome; GUI badge/activity derive from it | `core/history.py`, controller, `gui/widgets/trace_widget.py`, `activity_view.py` |
| F-02 | "run arbitrary PowerShell/CMD", "LLM directly executes a tool", "artifact invokes ToolExecutor", "execute commands found inside a file" → deterministic UNSUPPORTED (no LLM involvement) | `planner/rule_planner.py` |
| R0-021/022 | Unsupported-capability rules anchored to command shape; chaining guard word-bounded and command-led ("remove a coffee stain", "can't sleep", "Q&A in digital marketing" are chat again) | `planner/rule_planner.py` |
| F-03/06/07 | `open A and B`, `open X and search Y`, `open A then B`, `X and check python version`, "…then summarize both" are planned losslessly; summarize/explain is a first-class chat step | `planner/rule_planner.py` |
| F-04/05 | Path extraction fixed ("read the file X", "read X and summarize it"); `summarize README.md` plans read→summarize; list/"what files are in"/"current directory" routed | `planner/rule_planner.py` |
| R0-023/F-13 | `open readme.md` is a file, not `https://readme.md` | `planner/rule_planner.py` |
| F (workspace) | Relative paths resolve against the workspace; error message says so | `tools/filesystem/tool.py` |
| F-08 | Notices excluded from prompts; pending reminder not stored as a reply | `context/manager.py`, controller |
| F-09 | Tool output no longer duplicated; clipboard labelled "Clipboard content" | `context/manager.py` |
| F-10 | "what did you just read/return?" answered from the artifact store, no LLM | `tools/chat/tool.py` |
| F-11/SEC-CONF-01 | Pending confirmations expire after 300 s (`CONFIRMATION_TTL_SECONDS`) | controller |
| R0-010 | A second workflow confirmation can no longer replace a pending one | controller |
| R0-024/F-14 | `capture()` idempotent per result; workflow summary no longer creates a second artifact | `context/manager.py`, controller |
| R0-030 | Stream metrics initialised before the loop | `llm/client.py` |
| R0-034 | Clipboard write allocates before `EmptyClipboard` | `tools/clipboard/tool.py` |
| R0-027 (partial) | Streaming callback cleared after the GUI worker finishes | `gui/controllers/gui_controller.py` |
| (filter) | `filter_ext` is case-insensitive | `tools/filesystem/tool.py` |

One existing test was updated: `test_contextual_command_execution_request_rejected` now also accepts the new deterministic refusal.

## Verification performed
* Offline Linux, Python 3.12.3, **pytest was not installable**, so the suite was run with a minimal pytest-compatible runner.
  Baseline (`app_1.zip`): 928 passed / 15 failed / 2 errors. After changes: **978 passed / 15 failed / 2 errors**.
  The 15 failures and 2 errors are identical before and after (Windows paths/APIs and PySide6 imports); no new failures.
* 50 new tests in `tests/test_functional_remediation.py` pass.
* **Please re-run `python -m pytest tests -q` on Windows.** The GUI (PySide6) changes were compile-checked only, not executed.

## Not done (still open)
*(Historical snapshot prior to Phase 0 — see Phase 0 Closeout below for current status.)*
* R0-005 integrity/launch-time re-verification of the application registry; R0-006 fuzzy app resolver still loose.
* R0-007/008 artifact admission policy and delimiter escaping; R0-015/016 prompt truncation order and Ollama `num_ctx`; R0-017 role-separated prompts.
* R0-019 plaintext INFO logging of prompts/responses; R0-031 terminal tool resolves `python`/`git` through PATH; R0-038 Python 3.11 compatibility not verified.
* Capability-registry unification (R0-044) is deferred to Phase 1.

---

# Step 1 correctness batch (A–E)

Scope was limited to these five items; the invariant checker and audit log were **not** started.

| ID | Defect | Correction |
|---|---|---|
| A | Executor skipped its authorization check for intents missing from the binding table | `ToolExecutor` now refuses **every** (intent, tool) pair that is not an exact binding — unknown intents, empty names and unregistered pairs included. No exception was added for legacy tests. |
| D | Policy bound `create_folder`/`delete_*`/`shutdown*`/`browser_*` to tools that cannot perform them; Settings offered WRITE/DELETE | New single source of truth `IMPLEMENTED_INTENTS` (+ `FILESYSTEM_IMPLEMENTED_INTENTS`, `SUPPORTED_FILESYSTEM_PERMISSIONS`) in `policy/rules.py`. `PolicyEngine` refuses defined-but-unimplemented operations as **unsupported** (`PolicyDecision.unsupported=True`) before execution; `FilesystemTool.SUPPORTED_INTENTS` reuses the same set; the Add-Root dialog disables Write/Delete ("not yet supported"). Risk tiers in `POLICY_RULES` are kept for when the operations are implemented. |
| C | A refused confirmation (second confirmation while one is pending) was recorded as success; a refused workflow confirmation was recorded as AWAITING_CONFIRMATION; failed workflows were recorded `success=True` | Single-step conflict → `DENIED`, `success=False`. Workflow conflict/inconsistency → controller override (`DENIED` / `ERROR`). Workflow paths now set `success = (outcome == "SUCCESS")`. Cancellation sets `success=False`. |
| B | `PARTIAL_SUCCESS`/`WAITING_CONFIRMATION` had no mapping; unknown statuses defaulted to success | New `ExecutionOutcome.PARTIALLY_SUCCEEDED` and `UNKNOWN`; explicit `WORKFLOW_STATUS_OUTCOMES` for every status `WorkflowExecutor` emits (`SUCCESS, PARTIAL_SUCCESS, WAITING_CONFIRMATION, FAILED, CANCELLED`); unknown statuses become `UNKNOWN`/`FAILED`, never success; the intermediate status `WORKFLOW` is never final. |
| E | Streaming callback cleanup was skipped on the exception path | `AssistantController.streaming(callback)` context manager restores the previous callback in `finally`; `BackendWorker.run` uses it. Controller-level tests cover normal, streaming, error before/during streaming, cancellation and a following request. |

Outcome distinctions preserved: DENIED ≠ UNSUPPORTED ≠ AWAITING_CONFIRMATION ≠ FAILED; PARTIALLY_SUCCEEDED is a warning state, never success.

## Files changed in Step 1
`app/controller/assistant_controller.py`, `app/core/history.py`, `app/gui/controllers/gui_controller.py`,
`app/gui/widgets/settings_view.py`, `app/models/policy_decision.py`, `app/policy/engine.py`, `app/policy/rules.py`,
`app/tools/executor.py`, `app/tools/filesystem/tool.py`.

## Tests
* **Added:** `tests/test_step1_correctness.py` (35 tests). Each correction was mutation-checked: reverting it makes the matching tests fail.
* **Modified (4 files) — all because they exercised operations that cannot execute or used unbound intents:**
  * `test_phase10_4_workflows.py::test_13_deterministic_execution_order` — used invented intents `a/b/c` and tools `t1..t3`; now uses bound pairs (`read_clipboard`/`open_application`/`list_directory`).
  * `test_policy.py` (4 tests) — `open_browser`, `create_folder`, `delete_folder`, `shutdown_system` now assert the defined tier from `POLICY_RULES` **and** that the engine refuses them as unsupported.
  * `test_security_gate_phase10_3_z.py::test_risk_tiers_policy_mapping` — LOW/MEDIUM evaluated by the engine; HIGH/CRITICAL tiers asserted from the rule table and refusal asserted.
  * `test_sec03_confirmation_messages.py` — the end-to-end delete confirmation tests now assert the delete is refused (no pending confirmation) and verify operation-specific confirmation text with the implemented `write_clipboard`. The message-format tests for delete/shutdown still call `format_confirmation_message` directly.

## Results (Linux, Python 3.12.3, offline runner; pytest not installable here)
* Before Step 1: 978 passed / 15 failed / 2 errors. After: **1013 passed / 15 failed / 2 errors**; the same 15 failures and 2 errors as the original baseline (Windows paths/APIs, PySide6 import). No new failures.
* **Not yet done (needs your machine):** full `python -m pytest tests -q` on Windows including the two GUI test modules; manual GUI check of streaming, Stop, and confirm/cancel; review `git diff` before committing.

## Phase 0 — Stabilize (Done)

Completed all Phase 0 stabilization tasks (`docs/superpowers/plans/2026-12-03-phase-0-stabilize.md`):

- **R0-009 / R0-029 (Done):** Confirmations bound to canonical `compute_plan_hash()` SHA-256 digest and single-use 128-bit `nonce` (`PendingConfirmation`, `AssistantController.resolve_confirmation()`, lock-guarded claim). GUI buttons call `resolve_confirmation()` rather than sending `"yes"` / `"no"` text.
- **R0-025 / R0-026 / R0-028 (Done):** Renamed `BackendWorker.completed` so `QThread.finished` is no longer shadowed; removed `QThread.terminate()`; added cooperative `GuiController.shutdown()` called on `MainWindow.closeEvent`; `request_stop()` clears pending confirmations cleanly; cancelled streaming chats record `ExecutionOutcome.CANCELLED` (`success=False`) as notices; ghost bubbles removed on confirmation/rejection and `ConfirmationBanner` renders target/consequence details.
- **R0-043 / SEC-LOG-02 (Done):** Added SQLite `AuditStore` (`~/.sentinelai/audit.db`) with secret sanitization, 500-char message truncation, corrupt-DB quarantine, and fail-safe writes; switched `app/utils/logger.py` to `RotatingFileHandler(maxBytes=5_000_000, backupCount=3)`.
- **R0-018 / R0-020 (Done):** `last_prompt.txt` dumps are opt-in only (`SENTINELAI_DEBUG_PROMPT=1`); `ExecutionHistory` (`max_records=200`) and `ArtifactStore` (`max_artifacts=50`) evict oldest entries first.
- **Packaging & Tests (Done):** Added `requests` to `requirements.txt`, removed unused `ollama`/`python-dotenv`, updated stale `README.md` claims, and retired `verification_tests/` into `tests/test_regression_fixed_vulns.py`.

## Phase 1 — Manifest-Driven Capability Registry (Done)

Completed all Phase 1 capability-registry tasks (`docs/superpowers/plans/2026-12-11-phase-1-capability-registry.md`):

- **R0-044 (Done):** Introduced strict immutable capability manifest models (`app/registry/manifest.py`), built-in manifests covering all eight tool domains (`app/registry/builtins.py`), and `ManifestRegistry` (`app/registry/store.py`) enforcing built-in risk/confirmation/allowed/implemented floors, no tool rebinding, reserved tool guards, atomic registration, and corrupt user manifest quarantine.
- **Policy & Executor Unification (Done):** Derived `app/policy/rules.py`, `PolicyEngine`, `ToolExecutor`, and `SettingsView` capability permissions directly from `ManifestRegistry` while preserving frozen golden snapshots and read-only compatibility views.
- **Planner & Prompt Unification (Done):** Unified `CapabilityLoader.load_from_manifest_registry()` and `DefaultPromptBuilder` around `ManifestRegistry`, excluding disallowed/unimplemented intents from LLM prompts and syncing confirmation/risk metadata.
- **App & Folder Projections (Done):** Added `app/registry/projections.py` and `ManifestRegistry.sync_user_scopes()` to project approved applications and Archon filesystem roots into `ManifestRegistry` without changing `applications.json` or `sandbox.json` persistence formats.

## Still open after Phase 1
* R0-005 / R0-006: launch-time binary integrity verification and strict application matching.
* R0-007 / R0-008: artifact admission policy and delimiter escaping.
* R0-015 / R0-016 / R0-017: prompt truncation order, Ollama `num_ctx`, role-separated prompts.
* R0-019: INFO log redaction review; R0-031: pinned executable paths for terminal tool; R0-038: Python 3.11 runtime verification.
