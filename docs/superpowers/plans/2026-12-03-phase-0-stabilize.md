# SentinelAI Phase 0 — Stabilize Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove the known GUI, confirmation, cancellation and logging defects so later phases build on a trustworthy base.

**Architecture:** No new subsystems except a small SQLite `AuditStore`. Every change is a targeted fix inside the existing pipeline (GUI -> AssistantController -> PolicyEngine -> ToolExecutor). Each task is test-first and keeps the full suite green.

**Tech Stack:** Python 3.11+, PySide6, pytest, SQLite (stdlib `sqlite3`), requests.

**Spec:** `docs/superpowers/specs/2026-12-02-sentinelai-agent-platform-design.md` (Phase 0 in section 8). Roadmap: `docs/superpowers/plans/2026-12-03-sentinelai-roadmap.md`.

## Global Constraints
- Full suite `python -m pytest tests -q` must stay at 1053+ passed, 0 failed (Windows dev machine is the gate).
- Invariants unchanged: planners inert; PolicyEngine then ToolExecutor double check; Archon deny-by-default; model can never approve or extend a confirmation.
- Confirmation TTL stays `CONFIRMATION_TTL_SECONDS = 300`.
- No `shell=True`; no new runtime dependency except `requests` listed in `requirements.txt`.
- GUI tests run headless: `QT_QPA_PLATFORM=offscreen`.

## Review Focus
1. Double-click on "Approve & Continue" executes the confirmed action once (nonce is single-use). Pinned in Task 7.
2. Stop pressed while a confirmation is pending or a workflow is mid-step returns the GUI to IDLE with no leaked bubble. Pinned in Task 6.
3. Audit DB path unwritable, locked or corrupt: app still starts and answers, one warning logged. Pinned in Task 8.
4. A 100,000-character or non-ASCII user message does not crash the audit write or logger; it is truncated. Pinned in Task 8.
5. Confirmation expires (300 s) while the banner is on screen: Approve is refused with a clear message and the banner disables. Pinned in Task 7.

---

### Task 1: Packaging and docs hygiene

**Files:**
- Modify: `requirements.txt`, `README.md` (lines ~150-163 claiming BrowserTool is simulated and GUI not wired)
- Test: `tests/test_phase0_packaging.py`

**Interfaces:** Produces nothing for later tasks.

- [ ] **Step 1: Write failing tests** `test_requirements_lists_requests` (a line starting `requests` exists in `requirements.txt`) and `test_readme_has_no_stale_claims` (README text contains neither "simulated" nor "not wired").
- [ ] **Step 2: Run** `pytest tests/test_phase0_packaging.py -v`. Expected: FAIL.
- [ ] **Step 3:** Add `requests` to `requirements.txt`; rewrite the stale README section to state: BrowserTool opens a real browser via `webbrowser.open`, and the PySide6 GUI is the main entry (`python -m app.gui.main`). Do not remove `ollama`/`python-dotenv` unless a grep shows they are unused.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit** `chore: fix requirements and stale README claims`.

### Task 2: Retire `verification_tests/` into regression tests

**Files:**
- Create: `tests/test_regression_fixed_vulns.py`
- Delete: `verification_tests/` (after porting)

**Interfaces:** None.

- [ ] **Step 1:** Port the six failing probes as tests asserting the FIXED behavior, reusing the construction helpers already used in `tests/test_step1_correctness.py`. Names and assertions:
  - `test_unknown_tool_fails_closed`: `ToolExecutor({}).execute(plan(intent="chat", tool="nope")).success is False`
  - `test_second_confirmation_does_not_replace_pending`: a second confirmable request leaves the first `pending_confirmation` intact and outcome `DENIED`
  - `test_delete_file_refused_as_unsupported`: `PolicyEngine().evaluate(delete_plan).unsupported is True`
  - `test_confirmation_expires_after_ttl`: pending with `timestamp = time.time() - 301`, reply "yes" returns a message containing "expired" and executes nothing
  - `test_application_missing_id_quarantined`: corrupt `applications.json` loads without crash and reseeds
  - `test_application_approved_strict_bool`: `Application.from_dict({... "approved": "false"})` is not approved; `"0"` likewise
- [ ] **Step 2: Run** `pytest tests/test_regression_fixed_vulns.py -v`. Expected: PASS (behavior is already fixed).
- [ ] **Step 3:** Delete `verification_tests/`.
- [ ] **Step 4: Run** full suite. Expected: PASS.
- [ ] **Step 5: Commit** `test: port fixed-vulnerability probes to regression suite`.

### Task 3: Fix ghost assistant bubble on confirmation

**Files:**
- Modify: `app/gui/widgets/chat_area.py`, `app/gui/views/main_window.py`
- Test: `tests/test_phase0_gui_confirmation.py`, `tests/conftest.py` (offscreen `qapp` fixture)

**Interfaces:**
- Produces: `ChatArea.discard_active_assistant_card() -> None` (removes the active empty card's row from the layout and sets `_active_assistant_card = None`); `ChatArea.start_streaming_assistant_message()` unchanged.

- [ ] **Step 1: Write failing tests:** `test_confirmation_removes_empty_bubble` (after `start_streaming_assistant_message()` then `MainWindow._on_confirmation_requested(...)`, no empty `AssistantMessageCard` remains above the banner); `test_rejected_submit_leaks_no_bubble` (when `controller.submit_message` returns False, card count is unchanged); `test_approve_starts_new_bubble_below_banner` (after approval the new card index is greater than the banner index).
- [ ] **Step 2: Run** the tests. Expected: FAIL.
- [ ] **Step 3:** Implement `discard_active_assistant_card`. In `MainWindow._handle_user_message`, discard the card if `submit_message` returns False. In `_on_confirmation_requested`, call discard first. Connect `chat_area.approval_submitted` to a new `MainWindow._handle_approval` that calls `start_streaming_assistant_message()` then `controller.approve_confirmation()`, discarding the card if it returns False.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit** `fix(gui): no ghost bubble or misplaced reply around confirmations`.

### Task 4: Confirmation banner shows policy details

**Files:**
- Modify: `app/gui/widgets/confirmation_dialog.py`
- Test: extend `tests/test_phase0_gui_confirmation.py`

**Interfaces:** Consumes the `message` already passed to `ConfirmationBanner.__init__`.

- [ ] **Step 1: Write failing test** `test_banner_renders_target_and_consequence`: build `ConfirmationBanner("write_clipboard","MEDIUM", format_confirmation_message(plan,"MEDIUM"))`; some child `QLabel` text contains `"Target: System Clipboard"` and `"Consequence:"`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3:** Replace the static boilerplate label with a word-wrapped `QLabel` showing `self.prompt_message` with the trailing `Continue? [yes/no]` line removed.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `fix(gui): confirmation banner shows target and consequence`.

### Task 5: Cancelled stream is recorded as CANCELLED

**Files:**
- Modify: `app/controller/assistant_controller.py` (after `result = self.executor.execute(plan)`)
- Test: `tests/test_phase0_cancellation.py`

**Interfaces:** Produces outcome string `"CANCELLED"` with `success=False` for a result whose `data["cancelled"]` is truthy.

- [ ] **Step 1: Write failing test** `test_cancelled_chat_recorded_cancelled`: executor stub returns `ExecutionResult(success=True, message="partial", data={"type":"chat","cancelled":True})`; after `process_message("hello")`, `history.list_records()[-1].outcome == "CANCELLED"` and `.success is False`.
- [ ] **Step 2: Run.** Expected: FAIL (records SUCCEEDED/ANSWERED).
- [ ] **Step 3:** In the controller, when `result.data.get("cancelled")` is truthy set `outcome = "CANCELLED"` and `success = False`; keep the partial text as a notice, not an assistant message.
- [ ] **Step 4: Run** test and full suite. Expected: PASS.
- [ ] **Step 5: Commit** `fix: cancelled streaming chat is recorded as cancelled`.

### Task 6: GUI thread lifecycle (no `terminate()`, no signal shadowing)

**Files:**
- Modify: `app/gui/controllers/gui_controller.py`, `app/gui/views/main_window.py`
- Test: `tests/test_phase0_worker_lifecycle.py`

**Interfaces:**
- Produces: `BackendWorker.completed = Signal(str, object)` (replaces the shadowing `finished`); `GuiController._on_worker_completed(response, record)`; `GuiController.shutdown(timeout_ms: int = 3000) -> bool` (requests stop, waits for the worker, returns True if the thread ended).

- [ ] **Step 1: Write failing tests:** `test_worker_does_not_shadow_qthread_finished` (`BackendWorker.finished` is the inherited `QThread.finished`, and `completed` exists); `test_stuck_worker_is_never_terminated` (a fake worker whose `terminate` raises AssertionError survives `_force_stop_if_stuck`; state stays `CANCEL_REQUESTED` and the GUI shows "Stopping...", then goes `CANCELLED` only when `completed` fires); `test_stop_during_pending_confirmation_returns_idle`; `test_close_waits_for_worker` (`closeEvent` calls `shutdown`).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3:** Rename the signal and update connections. Delete the `terminate()` branch: after 400 ms emit a "Stopping..." state update and keep waiting. `request_stop` while `WAITING_CONFIRMATION` clears the pending confirmation through the controller and returns to IDLE. `closeEvent` calls `shutdown()` before accepting.
- [ ] **Step 4: Run** tests and full suite. Expected: PASS.
- [ ] **Step 5: Commit** `fix(gui): cooperative stop, no QThread.terminate, no signal shadowing`.

### Task 7: Confirmations bound to plan hash and nonce

**Files:**
- Modify: `app/policy/confirmation.py`, `app/context/manager.py` (`PendingConfirmation`), `app/controller/assistant_controller.py`, `app/gui/controllers/gui_controller.py`
- Test: `tests/test_phase0_confirmation_binding.py`

**Interfaces:**
- Produces: `compute_plan_hash(plan_or_steps) -> str` in `app/policy/confirmation.py` (sha256 hex over canonical JSON of each step's `intent`, `tool`, sorted `parameters`); `PendingConfirmation` gains `plan_hash: str` and `nonce: str` (random 128-bit hex, set when created); `AssistantController.resolve_confirmation(nonce: str, approve: bool) -> str` (verifies the pending nonce matches, not expired, hash recomputed equals stored hash, then reuses the existing execute or cancel path); the text replies "yes"/"no" continue to work for the CLI and go through the same verification.
- GUI: `GuiController.approve_confirmation()` and `cancel_confirmation()` call `resolve_confirmation(pending.nonce, ...)` via a worker (`BackendWorker` accepts an optional callable instead of a message) and no longer send the literal text "yes".

- [ ] **Step 1: Write failing tests:** `test_plan_hash_changes_when_parameters_change`; `test_wrong_nonce_refused_and_pending_kept`; `test_nonce_is_single_use` (second `resolve_confirmation` with the same nonce executes nothing); `test_tampered_pending_plan_refused` (mutate stored plan parameters, hash mismatch gives "Blocked", nothing executes); `test_expired_confirmation_refused_with_message` (timestamp 301 s old: response mentions "expired", executor not called); `test_double_approve_executes_once` (call approve twice rapidly: exactly one tool execution); `test_gui_approve_uses_nonce_not_text` (`submit_message` is never called with "yes").
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3:** Implement `compute_plan_hash`; populate `plan_hash` and `nonce` where `PendingConfirmation(...)` is created (single-step and workflow paths in the controller). Factor the "yes" branch into `resolve_confirmation` and call it from both the text path and the GUI path. Policy is still re-evaluated before execution.
- [ ] **Step 4: Run** tests and full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(security): bind confirmations to plan hash and single-use nonce`.

### Task 8: Persistent audit log and rotating file log

**Files:**
- Create: `app/audit/__init__.py`, `app/audit/store.py`
- Modify: `app/controller/assistant_controller.py` (record in `finally`), `app/utils/logger.py` / `app/core/logger.py` (rotation)
- Test: `tests/test_phase0_audit.py`

**Interfaces:**
- Produces: `class AuditStore: __init__(self, db_path: Path | None = None)` (default `~/.sentinelai/audit.db`); `append(self, record: ExecutionRecord) -> None` (never raises; logs one warning on failure); `list_recent(self, limit: int = 100) -> list[dict]`. Columns: `request_id, ts, intent, tool, outcome, risk, policy_version, parent_request_id, duration_ms, message` (message passed through `sanitize_text` and truncated to 500 chars). `AssistantController.__init__` gains `audit: AuditStore | None = None`.
- File log uses `logging.handlers.RotatingFileHandler(maxBytes=5_000_000, backupCount=3)`.

- [ ] **Step 1: Write failing tests:** `test_append_and_list_roundtrip`; `test_secrets_sanitized_in_audit` (a message containing `Bearer abc123` is stored without `abc123`); `test_huge_unicode_message_truncated` (100,000 chars of "é" stored as at most 500 chars, no exception); `test_unwritable_path_does_not_break_controller` (db path inside a nonexistent read-only location; `process_message("hello")` still returns a reply); `test_corrupt_db_is_quarantined_and_recreated`; `test_file_logger_is_rotating`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3:** Implement `AuditStore` with stdlib `sqlite3`, one connection per call guarded by a `threading.Lock`. On `sqlite3.DatabaseError` at open, rename the file to `audit.db.corrupt-<ts>` and recreate. Wire into the controller `finally` block after `history.add_record`.
- [ ] **Step 4: Run** tests and full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat: persistent audit log and rotating logs`.

### Task 9: Private prompt dumps and bounded session stores

**Files:**
- Modify: `app/tools/chat/tool.py` (debug prompt write), `app/core/history.py` (`ExecutionHistory`), `app/artifacts/store.py` (`ArtifactStore`)
- Test: `tests/test_phase0_bounds.py`

**Interfaces:**
- `ExecutionHistory.__init__(self, max_records: int = 200)` evicts oldest first; `ArtifactStore.__init__(self, max_artifacts: int = 50)` evicts oldest first; `last_prompt.txt` is written only when env `SENTINELAI_DEBUG_PROMPT=1`.

- [ ] **Step 1: Write failing tests:** `test_prompt_file_not_written_by_default`; `test_prompt_file_written_when_flag_set`; `test_history_evicts_oldest_beyond_max`; `test_artifact_store_evicts_oldest_beyond_max` (the newest artifact id is always retrievable).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3:** Implement the flag check and eviction; keep the existing `SENTINELAI_DEBUG_PROMPT_PATH` restrictions when the flag is on.
- [ ] **Step 4: Run** tests and full suite. Expected: PASS.
- [ ] **Step 5: Commit** `fix: prompt dumps opt-in, bounded history and artifacts`.

### Task 10: Close out Phase 0

**Files:**
- Modify: `docs/FUNCTIONAL_REMEDIATION.md` (mark R0-009, R0-020, R0-025/026/028, R0-029, R0-043, SEC-LOG-02, R0-018 as done; list what remains), `CLAUDE.md` / `AGENTS.md` baseline count

- [ ] **Step 1:** Run `python -m pytest tests -q` on Windows. Expected: all pass; record the new total.
- [ ] **Step 2:** Manual GUI check: send "write 'hi' to clipboard", press Approve twice quickly, press Stop mid-stream, close during processing. Expected: one write, clean state, clean exit.
- [ ] **Step 3:** Update the docs and baseline numbers.
- [ ] **Step 4: Commit and tag** `git tag phase0-done`.
