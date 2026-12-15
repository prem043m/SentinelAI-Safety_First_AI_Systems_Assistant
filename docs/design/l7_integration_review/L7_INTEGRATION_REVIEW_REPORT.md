# SentinelAI — L7 Integration Review & Merge Readiness Report

**Date:** 2026-12-15  
**Reviewer:** Antigravity Engineering Audit  
**Worktree:** `C:\Users\premk\.gemini\antigravity\worktrees\SentinelAi\l7a1_home`  
**Branch:** `l7a1-home` (base `145db3c`)  
**Main Repository:** `D:\043mk\projects\SentinelAi` (`phase1.5` at `145db3c`, untouched)  
**Final Decision:** **READY AFTER FIXES**

---

## 1. Executive Summary

The accumulated L7 implementation (L7a.1 Home, L7a.2 Activity, L7a.3 Settings, L7b.1 Workspace, L7b.2 Artifacts, L7b.3 Global Search) forms a cohesive, architecture-compliant desktop experience built on SentinelAI's existing `GuiController`, presentation adapters (`ports.py`, `Live*Adapter`), `ArchonAuthority`, `PolicyEngine`, `AuditStore`, `ExecutionHistory`, `ArtifactStore`, and `ChatStore`.

All **72 targeted L7/GUI/Archon security tests** and **1,273 / 1,273 tests in the full `.Senv` regression suite** passed during this review. **No Critical or High security or functional defects were found.** Five non-blocking Medium/Low integration and visual consistency findings were identified (listed in Section 13 & Section 15) and should be resolved either prior to merge or as an immediate pre-merge polish pass.

---

## 2. Repository and Branch State

- **Active Review Worktree:** `C:\Users\premk\.gemini\antigravity\worktrees\SentinelAi\l7a1_home`
  - Branch: `l7a1-home`
  - HEAD: `145db3c` (`feat(chat): implement Phase 1.5-D SQLite ChatStore and Recent Chats`)
  - Accumulated diff vs `145db3c`: `22 files changed, 4874 insertions(+), 560 deletions(-)` plus untracked `app/config/credentials.py`, `app/gui/widgets/global_search_dialog.py`, `tests/test_l7*.py`, and `docs/design/l7*_evidence/` / `docs/design/l7_integration_review/`.
- **Main Repository:** `D:\043mk\projects\SentinelAi`
  - Branch: `phase1.5`
  - HEAD: `145db3c` (completely untouched by L7 work; only pre-existing untracked docs in `docs/`).

---

## 3. Reviewed Milestones

| Milestone | Scope | Implementation Files | Test Suite |
|---|---|---|---|
| **L7a.1** | Home Operational Dashboard | `app/gui/screens/home_view.py`, `app/gui/shell/main_window.py` | `tests/test_l7a1_home.py` |
| **L7a.2** | Activity & Audit Correlation | `app/gui/widgets/activity_view.py`, `app/audit/store.py`, `app/gui/controllers/gui_controller.py` | `tests/test_l7a2_activity.py` |
| **L7a.3** | 6-Section Settings, Model Classification & WCM | `app/gui/widgets/settings_view.py`, `app/config/credentials.py`, `app/config/env.py`, `app/llm/*.py`, `app/planner/llm_planner.py`, `app/tools/chat/tool.py` | `tests/test_l7a3_settings.py` |
| **L7b.1** | Workspace Explorer & Persistence | `app/gui/screens/workspace_view.py`, `app/gui/adapters/live/adapters.py`, `app/gui/controllers/gui_controller.py` | `tests/test_l7b1_workspace.py` |
| **L7b.2** | Artifact Repository & Archon Reveal/Open | `app/gui/widgets/artifact_view.py`, `app/gui/adapters/live/adapters.py`, `app/gui/controllers/gui_controller.py` | `tests/test_l7b2_artifacts.py` |
| **L7b.3** | Global Search (`Ctrl+K`) | `app/gui/widgets/global_search_dialog.py`, `app/gui/adapters/live/adapters.py`, `app/gui/adapters/registry.py`, `app/gui/shell/main_window.py` | `tests/test_l7b3_global_search.py` |

---

## 4. Architecture Compliance

- **Single authoritative sources preserved:**
  - Execution history: `ExecutionHistory` + `ExecutionCheckpointStore` (no duplicate history DB).
  - Audit logs: `AuditStore` with `list_for_execution()` and secret redaction.
  - Conversations: `ChatStore` (`~/.sentinelai/chats.db`).
  - Filesystem boundary: `ArchonAuthority` / `SandboxConfig` / `PathValidator`.
  - LLM & capability enforcement: `LLMClient`, `OllamaProviderAdapter`, `GeminiProviderAdapter`, `ChatTool`, `LLMPlanner`.
- **Clean separation:** UI screens and widgets delegate to `AdapterBundle` / `GuiController` rather than bypassing security layers or writing to backend stores directly.

---

## 5. Cross-Screen Integration Results

Verified via automated tests and live `ShellMainWindow(adapter_mode=AdapterMode.LIVE)`:
- **Home:** Accurately surfaces provider offline/ready state, `ExecutionState`, `ChatStore` sessions, `ExecutionHistory` records, and `Interrupted` execution banner; Home → Activity deep link (`_open_activity_execution`) opens `ActivityView` with the target record selected.
- **Activity:** Displays real `ExecutionRecord` entries, L6 lifecycle timelines when present, and correlated redacted `AuditStore` events; combined filters work cleanly.
- **Settings:** 6 sections (`General`, `Models & Providers`, `Appearance`, `Privacy & Security`, `Performance`, `Diagnostics`) persist `QSettings`, enforce text-generation capability filtering (`kokoro-tts` / `nomic-embed-text` rejected in backend & filtered in UI), and integrate Windows Credential Manager (`advapi32.dll`) without exposing secrets.
- **Workspace:** Displays approved roots, lazy directory listings with size/mtime, clickable breadcrumbs, `Up`/`Root`/`Active` navigation, and active workspace persistence via `QSettings` revalidated on startup.
- **Artifacts:** Lists `ArtifactStore` items with `ExecutionHistory` correlation, bounded text preview, Archon-authorized `Open File`/`Reveal`, and explicit unavailable/access-denied states.
- **Global Search:** Searches `conversations`, `activity`, `artifacts`, and `capabilities` via `TopBar` (`Ctrl+K` + Enter), groups results by source, explicitly marks `workspace_files` as unindexed/unavailable, handles partial source errors, and navigates to originating resources (handling deleted/stale targets cleanly).

---

## 6. Security Review

- **Archon / PathValidator:** `LiveWorkspaceAdapter`, `GuiController.validate_workspace_path()`, `LiveArtifactAdapter`, and `LiveSearchAdapter` all delegate path validation to `ArchonAuthority.check_authorization(path, FileOperation.READ)` before filesystem access or action authorization. `..` traversal, unauthorized absolute paths, and symlink/reparse-point escapes are rejected.
- **Sandbox Root Isolation:** Selecting an active workspace never modifies `SandboxConfig`.
- **Secret & Audit Redaction:** `redact_secrets()` covers both `.env` and Windows Credential Manager credentials across `GuiController`, `AuditStore`, `SettingsView`, and `LiveSearchAdapter`. Unauthorized artifact paths are redacted (`"Unauthorized path (blocked by Archon)"`).
- **No LIVE → MOCK Silent Fallback:** `AdapterBundle` modes remain strictly separated.

---

## 7. Artifact Authorization Consistency Findings

Comparison of **L7b.2 (`LiveArtifactAdapter`, `ArtifactView`, `GuiController`)** and **L7b.3 (`LiveSearchAdapter`)**:
1. Both `LiveArtifactAdapter._validate_disk_path()` (`app/gui/adapters/live/adapters.py`) and `LiveSearchAdapter._search_artifacts()` check the same three metadata keys: `metadata["path"]`, `metadata["file_path"]`, `metadata["target_path"]`, and both call `ArchonAuthority.check_authorization(..., FileOperation.READ)`.
2. **Inconsistency 1 (`F-02`, Medium):** `ArtifactView.load_artifacts()` (`app/gui/widgets/artifact_view.py:432`) only checks `meta.get("path") or meta.get("file_path")` (omits `target_path`) and marks `disk_accessible=bool(raw_path)` without calling `ArchonAuthority`. (Note: `ShellMainWindow` uses `ArtifactView.refresh()` via `LiveArtifactAdapter`, and `GuiController.open_artifact_file()`/`reveal_artifact_file()` still enforce Archon before OS launch.)
3. **Inconsistency 2 (`F-03`, Low):** When `access_status == "access_denied"` and `art.content` is non-empty, `LiveArtifactAdapter.get_artifact_preview()` returns cached `art.content` (while hiding `disk_path`), whereas `LiveSearchAdapter._search_artifacts()` excludes the artifact completely whenever `not auth.allowed`.

---

## 8. State and Persistence Review

- `ChatStore` persists sessions and messages to `~/.sentinelai/chats.db` across restarts.
- `SettingsView` persists `execution_details_mode`, `app/default_landing_page`, `appearance/accent_color`, and `appearance/density` via `QSettings`.
- `GuiController` persists `workspace/active_path` via `QSettings` and revalidates it on startup without silent fallback.
- `ExecutionHistory` and `ArtifactStore` remain intentionally session-scoped in memory.
- **Observation (`F-04`, Low):** `GuiController._hydrate_context_from_session()` calls `context_manager.clear()`, which clears in-memory `ArtifactStore` when restoring or switching `ChatStore` sessions.

---

## 9. UI/UX Consistency Findings

- All L7 screens follow the Mercury Dark palette (`#090D14`, `#101B2D`, `#AAB8C8`, `#42D9FF`, `#B5F3FF`), `SentinelCard`, `SentinelBadge`, `SentinelButton`, and `TypeScale` tokens.
- **TopBar Workspace Sync (`F-01`, Medium):** `LiveWorkspaceAdapter.list_workspaces()` (`app/gui/adapters/live/adapters.py:527`) hardcodes `is_active=(idx == 0)`, and `TopBar.set_workspaces()` does not select the active workspace item or display active subfolders selected in `WorkspaceView`.
- **Visual Clipping (`F-05`, Low):**
  - `SandboxRootRow` in `SettingsView` (`Privacy & Security`) clips text vertically at `40px` minimum height.
  - At `860x620` with both Sidebar and Context Inspector open (`~320px` center width), `WorkspaceView` and `ArtifactView` clip their lower vertical splitter pane because they are not wrapped in a top-level `QScrollArea`.

---

## 10. Test Commands and Exact Results

1. **Targeted L7 + GUI + Security Suite:**
   ```powershell
   D:\043mk\projects\SentinelAi\.Senv\Scripts\python.exe -m pytest tests/test_l7a1_home.py tests/test_l7a2_activity.py tests/test_l7a3_settings.py tests/test_l7b1_workspace.py tests/test_l7b2_artifacts.py tests/test_l7b3_global_search.py tests/test_gui.py tests/test_archon_gui.py tests/test_archon_security.py -q
   ```
   - **Result:** `72 passed in 10.06s` (exit code `0`).

2. **Full `.Senv` Regression Suite:**
   ```powershell
   D:\043mk\projects\SentinelAi\.Senv\Scripts\python.exe -m pytest -q
   ```
   - **Result:** `1273 passed in 255.88s (0:04:15)` (exit code `0`, `0` failed, `0` skipped).
   - *(Note on `test_confirmation_re_evaluates_policy_and_prevents_replay`: passed in this full run; its pre-existing ~20% nondeterminism when live `llama3.2:1b` echoes history was separately proven on baseline `145db3c`.)*

---

## 11. Windows Runtime Validation & 12. Screenshot Inventory

Launched `ShellMainWindow(adapter_mode=AdapterMode.LIVE)` and captured 8 screenshots under `docs/design/l7_integration_review/`:
- `docs/design/l7_integration_review/01_home.png`
- `docs/design/l7_integration_review/02_activity.png`
- `docs/design/l7_integration_review/03_settings.png`
- `docs/design/l7_integration_review/04_workspace.png`
- `docs/design/l7_integration_review/05_artifacts.png`
- `docs/design/l7_integration_review/06_global_search.png`
- `docs/design/l7_integration_review/07_cross_screen_home_to_activity.png`
- `docs/design/l7_integration_review/08_narrow_home_860x620.png`

---

## 13. Findings by Severity

| ID | Severity | Component | Summary |
|---|---|---|---|
| **F-01** | **Medium** | `LiveWorkspaceAdapter.list_workspaces`, `ShellTopBar.set_workspaces` | `is_active` hardcoded to `idx == 0`; TopBar dropdown does not reflect persisted active workspace root/subfolder. |
| **F-02** | **Medium** | `ArtifactView.load_artifacts` | Direct-load fallback omits `target_path` and sets `disk_accessible` without Archon check (GUI actions still gated by `GuiController`). |
| **F-03** | **Low** | `LiveArtifactAdapter.get_artifact_preview` vs `LiveSearchAdapter` | Preview returns cached `art.content` on `access_denied` when non-empty, whereas Global Search excludes denied file-backed artifacts completely. |
| **F-04** | **Low** | `GuiController._hydrate_context_from_session` | `context_manager.clear()` clears in-memory `ArtifactStore` on startup/session switch. |
| **F-05** | **Low** | `SettingsView` (`SandboxRootRow`), `WorkspaceView`, `ArtifactView` | Minor vertical clipping in `SandboxRootRow` and in `860x620` narrow mode with Context Inspector open. |

---

## 14. Known Limitations

- Workspace file-content indexing is not implemented (explicitly marked unavailable in Global Search).
- `ExecutionHistory` and `ArtifactStore` are session-scoped in memory (only `ChatStore` persists across restarts).
- Light/System themes in `Settings → Appearance` remain explicitly disabled until L8.

---

## 15. Required Fixes Before Merge (Priority Order)

1. **[F-01]** Update `LiveWorkspaceAdapter.list_workspaces()` (or `ShellMainWindow._refresh_workspaces()`) and `ShellTopBar.set_workspaces()` so the TopBar workspace selector highlights the actual active workspace from `GuiController.get_active_workspace_state()`.
2. **[F-02]** Route `ArtifactView.load_artifacts()` path inspection through the same `target_path` + `ArchonAuthority` check (or mark `disk_accessible=False` when no adapter/authority is attached).
3. **[F-03 / F-05]** Align `get_artifact_preview()` denial policy with `LiveSearchAdapter` if cached content should also be suppressed on `access_denied`, and polish `SandboxRootRow` height / narrow-window `QScrollArea` wrapping.

---

## 16. Merge-Readiness Decision

**Status:** **READY AFTER FIXES**

No critical or high security/functional defects exist, and the full 1,273-test suite passes. Resolving **F-01** and **F-02** (small, localized fixes) is recommended before merging `l7a1-home` into `phase1.5`.
