# SentinelAI — L7 Integration Fixes Report

**Date:** 2026-12-15  
**Worktree:** `C:\Users\premk\.gemini\antigravity\worktrees\SentinelAi\l7a1_home`  
**Branch:** `l7a1-home` (base `145db3c`)  
**Main Repository:** `D:\043mk\projects\SentinelAi` (`phase1.5` at `145db3c`, untouched)  

---

## 1. Executive Summary

All five findings (**F-01** through **F-05**) from `docs/design/l7_integration_review/L7_INTEGRATION_REVIEW_REPORT.md` have been investigated, resolved, and verified against both targeted regression tests (**76 passed**) and the full `.Senv` test suite (**1,277 passed, 0 failed**), plus live Windows runtime screenshots.

| Finding | Summary | Status |
|---|---|---|
| **F-01** | Active workspace & TopBar synchronization | **Fixed and verified** |
| **F-02** | Artifact direct-load path authorization consistency | **Fixed and verified** |
| **F-03** | Artifact preview authorization & cached-content exposure | **Fixed and verified** |
| **F-04** | ArtifactStore lifecycle during context hydration | **Fixed and verified** |
| **F-05** | Responsive layout clipping (Settings, Workspace, Artifacts) | **Fixed and verified** |

---

## 2. Initial Repository & Branch State

- Worktree `l7a1_home` on `l7a1-home` at `145db3c` with accumulated L7a.1–L7b.3 changes.
- Main repository `D:\043mk\projects\SentinelAi` on `phase1.5` at `145db3c` (untouched).

---

## 3. Root Cause & Exact Corrections (F-01 through F-05)

### F-01 — Active Workspace State Synchronization
- **Root Cause:** `LiveWorkspaceAdapter.list_workspaces()` hardcoded `is_active=(idx == 0)` without consulting `GuiController.get_active_workspace_state()`, `ShellTopBar.set_workspaces()` did not select the active item or show a neutral `"Select workspace..."` state when none was active, and `ShellMainWindow._handle_workspace_selected("")` did not clear the active workspace.
- **Correction:**
  - `LiveWorkspaceAdapter.__init__()` now accepts `gui_controller` (wired in `app/gui/adapters/registry.py`) and `list_workspaces()` marks `is_active=True` only on the validated active root or inserts an `Active Folder` entry when a subfolder is active; when no workspace is active or the saved workspace is invalid, zero entries are marked `is_active`.
  - `ShellTopBar.set_workspaces()` selects the `is_active` entry or prepends `"Select workspace..."` (`""`) when none is active.
  - `ShellMainWindow._handle_workspace_selected("")` calls `self.controller.clear_active_workspace()`.

### F-02 — Artifact Direct-Load Path Authorization
- **Root Cause:** `ArtifactView.load_artifacts()` only checked `metadata["path"]` and `metadata["file_path"]` (omitting `target_path`) and set `disk_accessible=bool(raw_path)` without `ArchonAuthority` validation.
- **Correction:**
  - Updated `ArtifactView.load_artifacts()` (`app/gui/widgets/artifact_view.py`) to inspect `path`, `file_path`, and `target_path` consistently, validate via `ArchonAuthority.check_authorization(..., FileOperation.READ)` when `controller` is present, fail closed (`disk_accessible=False`, `access_status="unavailable"`) in standalone mode without authority, and suppress cached previews on `access_denied`.

### F-03 — Artifact Preview Authorization & Cached-Content Exposure
- **Root Cause & Severity Reassessment:** Inspection of `ContextManager.record_artifact()` (`app/context/manager.py:155-183`) confirmed that for `filesystem` (`read_file` / `list_directory`), `art.content` stores the actual file content or directory listing from `metadata["path"]`. `LiveArtifactAdapter.get_artifact_preview()` previously returned cached `art.content` on `access_denied` when non-empty, creating a **Medium** authorization inconsistency with `LiveSearchAdapter`.
- **Correction:**
  - `LiveArtifactAdapter.get_artifact_preview()` now returns `preview_available=False, content_preview="", disk_path=None, access_status="access_denied"` whenever `access_status == "access_denied"`, even if cached `art.content` is non-empty.
  - `LiveArtifactAdapter.list_artifacts()` redacts `summary=""` and `size_bytes=0` when `access_status == "access_denied"`.
  - Genuinely in-memory artifacts (`access_status == "in_memory"`) preserve normal preview and summary behavior.

### F-04 — ArtifactStore Lifecycle During Context Hydration
- **Root Cause:** `GuiController._hydrate_context_from_session()` unconditionally called `ctx.clear()` (which wipes `ArtifactStore`), even when wrapping/hydrating the same active session on startup or re-selecting the already-active session. Clearing `ArtifactStore` when switching to a **genuinely different** session is intentional to prevent cross-session artifact leakage.
- **Correction:**
  - Added `_hydrated_session_id` tracking on `GuiController` (`app/gui/controllers/gui_controller.py`) and `preserve_artifacts: bool = False` on `_hydrate_context_from_session()`.
  - Startup hydration and same-session re-selection clear only `ctx._entries` (`preserve_artifacts=True`), preserving `ArtifactStore`; switching to a different session (`switch_session`, `create_new_session`) continues to call `ctx.clear()`.

### F-05 — Responsive Layout Clipping
- **Root Cause:** `SandboxRootRow` in `SettingsView` had `minimumHeight(40)` which clipped path labels vertically, and `WorkspaceView` / `ArtifactView` placed `details_card` directly in a `QSplitter` that clipped vertically at `860x620` with Context Inspector open.
- **Correction:**
  - `SettingsView`: increased `SandboxRootRow` minimum height to `48px` with `path_lbl.setMinimumHeight(20)`.
  - `WorkspaceView` & `ArtifactView`: wrapped `details_card` in a frameless `QScrollArea(widgetResizable=True)` (`details_scroll`) so normal sizes (`1024x768`, `1280x800`) show no scrollbars while narrow sizes (`860x620`, `480x400`) remain scrollable and unclipped.

---

## 4. Files Modified & Created

- **Modified:**
  - `app/gui/adapters/live/adapters.py`
  - `app/gui/adapters/registry.py`
  - `app/gui/shell/top_bar.py`
  - `app/gui/shell/main_window.py`
  - `app/gui/widgets/artifact_view.py`
  - `app/gui/controllers/gui_controller.py`
  - `app/gui/widgets/settings_view.py`
  - `app/gui/screens/workspace_view.py`
- **Created:**
  - `tests/test_l7_integration_fixes.py`
  - `docs/design/l7_integration_fixes/` (10 runtime screenshots + `L7_INTEGRATION_FIXES_REPORT.md`)

---

## 5. Verification Results

- **Targeted L7 Fixes + L7 + GUI + Security Suite:**
  ```powershell
  D:\043mk\projects\SentinelAi\.Senv\Scripts\python.exe -m pytest tests/test_l7_integration_fixes.py tests/test_l7a1_home.py tests/test_l7a2_activity.py tests/test_l7a3_settings.py tests/test_l7b1_workspace.py tests/test_l7b2_artifacts.py tests/test_l7b3_global_search.py tests/test_gui.py tests/test_archon_gui.py tests/test_archon_security.py -q
  ```
  - **Result:** `76 passed in 11.28s` (exit code `0`).

- **Full `.Senv` Regression Suite (after all edits):**
  ```powershell
  D:\043mk\projects\SentinelAi\.Senv\Scripts\python.exe -m pytest -q
  ```
  - **Result:** `1277 passed in 271.58s (0:04:31)` (exit code `0`, `0` failed, `0` skipped).

---

## 6. Windows Runtime Screenshots (`docs/design/l7_integration_fixes/`)
- `01_restored_workspace.png`
- `02_workspace_switched.png`
- `03_workspace_cleared.png`
- `04_authorized_artifact_preview.png`
- `05_denied_artifact_preview.png`
- `06_global_search_artifact_auth.png`
- `07_settings_860x620.png`
- `08_workspace_860x620.png`
- `09_artifacts_860x620.png`
- `10_narrow_480x400.png`

---

## 7. Remaining Limitations & Next Step
- `ExecutionHistory` and `ArtifactStore` remain intentionally session-scoped in memory.
- Main repository `D:\043mk\projects\SentinelAi` remains untouched on `phase1.5` at `145db3c`.
- **Next step:** Awaiting explicit approval for final L7 integration review / merge into `phase1.5`.
