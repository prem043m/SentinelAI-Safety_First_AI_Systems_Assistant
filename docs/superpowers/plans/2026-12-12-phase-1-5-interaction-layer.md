# Phase 1.5 — Interaction Layer MVP Implementation Plan

> **For agentic execution:** Implement deliverable by deliverable, one task at a time, strictly TDD (failing test first -> minimal implementation -> verify -> commit). Run the full Windows suite (`$env:QT_QPA_PLATFORM="offscreen"; .\.Senv\Scripts\python.exe -m pytest tests -q`) before tagging each deliverable (`phase1.5-A-done` .. `phase1.5-D-done`).

**Goal:** Deliver one unified capability system with three entry paths (`+` menu, `/` commands, natural language) routed through one security spine (`PolicyEngine` -> `ArchonAuthority` -> `WorkflowExecutor`/`ToolExecutor`), plus reliable product-grade PySide6 GUI surfaces.

**Spec & Brief:**
- [2026-12-12-interaction-layer-and-gui-design.md](2026-12-12-interaction-layer-and-gui-design.md)
- [2026 12-12-phase1-5-agent-brief.md](2026%2012-12-12-phase1-5-agent-brief.md)
- Foundation: `phase1-done` (`8b0cced`, 1120 passing tests) using `ManifestRegistry` in `app/registry/`.

**Pending Owner Decision (needed before Deliverable 1.5-C Attach Files task):**
- **Attach files (`+` -> Attach file):** Approve an ephemeral, size-capped, read-only single-file grant in `ArchonAuthority` (never persisted to `sandbox.json`, treated as untrusted artifact), **OR** require the parent folder to be approved in Archon first?

---

## Deliverable 1.5-A — GUI Reliability & Consistency (`phase1.5-A-done`)

### Task A1: Fix `"Approve && Continue"` mnemonic & banner collapse-after-approval
- **Files:**
  - Modify: `app/gui/widgets/confirmation_dialog.py` (`ConfirmationBanner`)
  - Modify: `app/gui/widgets/chat_area.py` (`ChatArea._handle_approved`, `_handle_cancelled`)
  - Test: `tests/test_gui_phase15_reliability.py`
- **Changes:**
  - Change `QPushButton("Approve & Continue")` to `QPushButton("Approve && Continue")` so Qt renders `&` literally instead of treating it as a mnemonic.
  - Add `ConfirmationBanner.collapse_as_resolved(status_text: str) -> None` to hide action buttons and details and collapse the banner to a compact one-line record (`"Approved: <intent>"` or `"Cancelled: <intent>"`).
  - Call `self._active_confirmation_banner.collapse_as_resolved(...)` in `ChatArea._handle_approved()` and `_handle_cancelled()`.
- **Commit:** `fix(gui): escape mnemonic ampersand and collapse confirmation banner after resolution`

### Task A2: Size `MessageCard` from `QTextDocument` at real viewport width
- **Files:**
  - Modify: `app/gui/widgets/chat_area.py` (`MessageCard._adjust_height`, `resizeEvent`, `showEvent`)
  - Test: `tests/test_gui_phase15_reliability.py`
- **Changes:**
  - In `MessageCard._adjust_height()`, compute width from `max(160, self.browser.viewport().width())` (falling back to `self.width() - 24` before first show), call `doc.setTextWidth(target_width)`, and set `self.browser.setFixedHeight(max(32, int(doc.size().height()) + 12))`.
  - Override `resizeEvent` and `showEvent` on `MessageCard` to invoke `self._adjust_height()` when laid out at real width, removing tall empty padding.
- **Commit:** `fix(gui): size message cards from document height at real viewport width`

### Task A3: Show all workflow steps and enable Stop only while running
- **Files:**
  - Modify: `app/gui/widgets/workflow_view.py` (`WorkflowView.update_workflow`, `set_running`)
  - Modify: `app/gui/controllers/gui_controller.py` (`workflow_updated` signal / step emissions during execution)
  - Modify: `app/gui/theme.py` (`#StopButton:disabled` muted styling so idle Stop is visibly disabled, not bright red)
  - Test: `tests/test_gui_phase15_reliability.py`
- **Changes:**
  - Ensure `GuiController` emits the full accumulated `WorkflowResult` (`step_results` for all steps `step-1..step-n`, not only the latest step) when updating `WorkflowView`.
  - Ensure `WorkflowView.stop_btn.isEnabled()` is `True` only while `is_running=True`, and `#StopButton:disabled` renders muted in `Theme`.
- **Commit:** `fix(gui): display all workflow steps and mute disabled Stop button`

### Task A4: Keep internal artifact IDs (`ART-001`) out of model-visible prompt text
- **Files:**
  - Modify: `app/context/formatter.py` (`ContextFormatter.build_resolved_context`)
  - Test: `tests/test_context_prompt_redaction.py`
- **Changes:**
  - Remove `Artifact ID: {art.id} | Request ID: {req_id}` from the model-visible `[UNTRUSTED CONTEXT]` header in `ContextFormatter.build_resolved_context()` (`Source: artifact ({art_type}) | Tool: {tool_name}` + `Name: {art.name}`).
  - Keep `art.id` strictly internal inside `ArtifactStore` and `ContextResolver` so explicit user references still resolve in Python without exposing `ART-001` to the model.
- **Commit:** `fix(context): keep internal artifact and request IDs out of model prompts`

### Task A5: Regression tests for natural-language read phrasings
- **Files:**
  - Modify: `app/planner/rule_planner.py` (`_try_file_analysis_plan`, `_extract_path`, `_SYNTHESIS_MARKERS`)
  - Test: `tests/test_rule_planner_read_phrasings.py`
- **Changes:**
  - Add parameterized coverage for `"Read README.md and tell me what it contains."`, `"Read ./notes.txt, then explain it"`, `"read \"My Notes.md\" please!"`, relative paths, punctuation, and quoted filenames.
  - Ensure `"tell me what it contains"` / `"what does it say"` / `"explain what is in it"` after `read <path>` plan deterministically as `step-1: read_file` -> `step-2: chat (synthesis=True)` rather than `unsupported_operation`.
- **Commit:** `fix(planner): handle read-and-explain phrasings, punctuation, and quoted paths`

### Task A6: Real SVG icon set, simplified TopBar, and manifest/provider consistency test
- **Files:**
  - Create: `app/gui/icons.py` (`IconName`, `load_svg_icon(name, color, size)` using bundled Lucide ISC-licensed SVG paths rendered via `PySide6.QtSvg.QSvgRenderer`)
  - Modify: `app/gui/widgets/sidebar.py` (replace text glyphs with `QIcon` from `app/gui/icons.py`)
  - Modify: `app/gui/widgets/top_bar.py` (simplify visible UI to model chip + status dot while preserving compatibility attributes `ollama_status`, `policy_status`, `tools_status`, `workflow_status` hidden for existing API callers)
  - Test: `tests/test_gui_phase15_reliability.py`, `tests/test_registry_builtins.py`
- **Changes:**
  - Add explicit test checking `TopBar` visibly exposes only branding + model chip + status dot (verbose status pills hidden from visible bar).
  - Add consistency test in `tests/test_registry_builtins.py` verifying every `CapabilityProvider` intent in `app/tools/*/capability.py` matches `build_builtin_manifests()` in intent name, tool binding, risk level, and confirmation flag.
- **Commit:** `feat(gui): add SVG icon module, simplify top bar, and enforce manifest-provider parity`

---

## Deliverable 1.5-B — Interaction Infrastructure (`phase1.5-B-done`)

### Task B1: Add optional command & UI metadata to `OperationSpec` and enforce collision checks
- **Files:**
  - Modify: `app/registry/manifest.py` (`OperationSpec`: optional `slash_name: str | None = None`, `ui_group: str | None = None`, `ui_label: str | None = None`, `ui_aliases: tuple[str, ...] = ()`)
  - Modify: `app/registry/store.py` (`ManifestRegistry`: validate unique `slash_name` and `ui_aliases` across all loaded manifests; fail fast with `ManifestValidationError` on collisions)
  - Modify: `app/registry/builtins.py` (annotate built-in operations with `slash_name`, `ui_group`, `ui_label`, `ui_aliases`)
  - Test: `tests/test_registry_manifest.py`, `tests/test_registry_store.py`
- **Commit:** `feat(registry): add slash and UI metadata fields to OperationSpec with collision checks`

### Task B2: Add read-only `search_files` and `file_info` capabilities through Archon
- **Files:**
  - Modify: `app/registry/builtins.py` (add `search_files` and `file_info` as `implemented=True, allowed=True, risk=RiskLevel.LOW, confirmation=False` on `filesystem`)
  - Modify: `app/tools/filesystem/tool.py` (implement `search_files(path, pattern, max_results=50, max_depth=5)` and `file_info(path)` returning `FileInfo` dicts without following symlinks/reparse points, enforcing Archon `FileOperation.READ`)
  - Modify: `app/tools/filesystem/capability.py` (add metadata/examples matching `builtins.py`)
  - Modify: `app/registry/projections.py` (include `search_files` and `file_info` for readable Archon roots)
  - Test: `tests/test_filesystem_search_and_info.py`, `tests/test_registry_golden.py` (update golden snapshot explicitly for the 2 new read-only intents)
- **Commit:** `feat(filesystem): implement bounded read-only search_files and file_info through Archon`

### Task B3: Implement `app/interaction/` parser, resolver, and router
- **Files:**
  - Create: `app/interaction/__init__.py`
  - Create: `app/interaction/parser.py`:
    - `ParsedCommand(name: str, args: dict[str, Any], raw: str, flags: dict[str, Any])`
    - `ParseError(message: str, code: str)`
    - `CommandParser.parse(text: str, registry: ManifestRegistry) -> ParsedCommand | ParseError`
    - Typed argument schemas for `/ls`, `/read`, `/find`, `/info`, `/app`, `/help`, `/summarize`, `/quiz`, `/recent`, `/reset`, `/workspace`, and unavailable write placeholders (`/create`, `/edit`, `/delete` returning deterministic unavailable/planned error or routed blocked spec). Handles quotes, spaces in filenames, optional flags (`--depth`, `--limit`), missing/invalid args, and path traversal tokens (`..`, null bytes).
  - Create: `app/interaction/resolver.py`:
    - `CapabilityResolver.resolve(parsed: ParsedCommand, registry: ManifestRegistry, context: dict[str, Any] | None = None) -> Plan | ParseError`
    - Resolves `/ls` -> `list_directory`, `/read` -> `read_file`, `/find` -> `search_files`, `/info` -> `file_info`, `/app` -> `open_application`, `/summarize` & `/quiz` -> 2-step `read_file` + `chat (synthesis=True)` plan. Refuses unavailable/unimplemented capabilities cleanly.
  - Create: `app/interaction/router.py`:
    - `InteractionMode` (`DIRECT`, `RULE`, `CHAT`, `SESSION`)
    - `RoutedRequest(mode: InteractionMode, raw: str, parsed: ParsedCommand | None = None, plan: Plan | None = None, session_action: str | None = None)`
    - `InteractionRouter.route(text: str, registry: ManifestRegistry) -> RoutedRequest` (routes only; never executes tools).
  - Modify: `app/controller/assistant_controller.py` (integrate `InteractionRouter` so `DIRECT` commands skip LLM planning and enter `PolicyEngine -> ToolExecutor`/`WorkflowExecutor` directly; track last `execution_mode`).
  - Test: `tests/test_interaction_parser.py`, `tests/test_interaction_router.py`, `tests/test_interaction_security.py` (direct commands cannot bypass Aegis/Archon, unauthorized roots remain denied, traversal rejected).
- **Commit:** `feat(interaction): add CommandParser, CapabilityResolver, and InteractionRouter`

---

## Deliverable 1.5-C — Capability-Driven Interface & Workspaces (`phase1.5-C-done`)

### Task C1: Implement `CapabilityCatalog` & `WorkspaceContext`
- **Files:**
  - Create: `app/interaction/catalog.py`:
    - `CapabilityState` (`AVAILABLE`, `NOT_CONFIGURED`, `UNAVAILABLE`)
    - `CatalogItem(intent, slash_name, label, group, state, reason, shortcut_hint)`
    - `MenuGroup(name, items)`
    - `CapabilityCatalog.build(registry: ManifestRegistry, authority: ArchonAuthority, application_registry: ApplicationRegistry) -> list[MenuGroup]`
    - Marks write/delete operations as `UNAVAILABLE` ("coming with safe write support"), `open_application` as `NOT_CONFIGURED` if no approved apps, filesystem read/find/info as `NOT_CONFIGURED` if sandbox has no approved roots.
  - Create: `app/interaction/workspace.py`:
    - `Workspace(name: str, path: Path)`
    - `WorkspaceContext(active_workspace: Workspace | None, current_dir: Path | None)` persisted locally in `~/.sentinelai/workspaces.json`
    - Helper `is_workspace_approved(workspace, authority) -> bool` and `/workspace remove` handling.
    - Bounded prompt context formatter `format_workspace_prompt_context(ctx, authority, app_registry) -> str` (active workspace name, current dir, approved root count/names, up to N relevant app names; never dumps full lists or file listings).
  - Test: `tests/test_capability_catalog.py`, `tests/test_workspace_context.py`
- **Commit:** `feat(interaction): add CapabilityCatalog and bounded WorkspaceContext`

### Task C2: Build `+` capability menu, `/` autocomplete popup, mode chip, empty state, and workspace panel
- **Files:**
  - Create: `app/gui/widgets/capability_menu.py` (`+` popup menu rendered from `CapabilityCatalog`, disabled items non-clickable with reason tooltip)
  - Create: `app/gui/widgets/slash_popup.py` (`/` autocomplete popup filtered live as user types, preventing activation of disabled items)
  - Create: `app/gui/widgets/welcome_view.py` (empty state with capability-derived quick-action chips such as `"Check system info"`, `"List approved files"`, `"Search files"`, `"Open app"` — zero hard-coded `"Run a command"` chip)
  - Create: `app/gui/widgets/workspace_panel.py` (active workspace selector, `"Access: Approved"` / `"Access: Not approved"` badge with one-click `"Approve folder"` button invoking `ArchonAuthority`/`SandboxConfig`)
  - Modify: `app/gui/widgets/composer.py` (`+` button, `/` autocomplete trigger, `DIRECT`/`RULE`/`CHAT` mode chip)
  - Modify: `app/gui/views/main_window.py` & `app/gui/controllers/gui_controller.py`
  - Test: `tests/test_gui_phase15_catalog_ui.py`
- **Commit:** `feat(gui): add capability menu, slash autocomplete, welcome chips, and workspace panel`

*(Note: Attach-file action waits on owner's decision above before implementation — either ephemeral read-only single-file grant in `ArchonAuthority` or prompt to approve parent folder first.)*

---

## Deliverable 1.5-D — Product Usability (`phase1.5-D-done`)

### Task D1: Persistent SQLite `ChatStore` & sidebar session management
- **Files:**
  - Create: `app/core/chat_store.py`:
    - `ChatSession(id, title, created_at, updated_at)`
    - `ChatMessage(id, session_id, role, content, created_at, metadata_json)`
    - `ChatStore(db_path: Path | None = None)` using `~/.sentinelai/chats.db` (separate from any future RAG DB): `create_session()`, `list_sessions()`, `rename_session()`, `delete_session()` (hard delete), `append_message()`, `get_messages()`, `clear_all()`.
  - Modify: `app/gui/widgets/sidebar.py` (`+ New Chat` button + `Recent Chats` list with rename/delete context actions)
  - Modify: `app/gui/controllers/gui_controller.py` (load/restore most recent session on startup, wire `/recent` and `/reset`, persist messages)
  - Test: `tests/test_chat_store.py`, `tests/test_gui_sessions.py`
- **Commit:** `feat(gui): add SQLite ChatStore and persistent sidebar chat sessions`

### Task D2: Multi-page Settings restructure (General, Models, Folders & Apps, Privacy & Security, Advanced)
- **Files:**
  - Modify: `app/config/settings.py` (add `RuntimeSettingsStore` backed by `~/.sentinelai/settings.json` for editable Ollama endpoint, active model, timeout without breaking existing module constants)
  - Modify: `app/gui/widgets/settings_view.py` (tabbed/stacked pages: General, Models with editable endpoint/model + Test Connection + Speed Benchmark worker, Folders & Apps with root add/remove + permission toggles with Write/Delete disabled until Phase 3 + Register Application dialog, Privacy & Security with plain-language permissions + friendly `AuditStore` viewer + Delete Chat History button, Advanced with existing engineering diagnostics)
  - Test: `tests/test_gui_settings_pages.py`
- **Commit:** `feat(gui): restructure Settings into General, Models, Folders & Apps, Privacy, and Advanced`

### Task D3: Non-blocking progress card (step `n` of `m`, elapsed, Stop) & plain-language errors
- **Files:**
  - Create: `app/gui/widgets/progress_card.py` (`ProgressCard` showing step `n` of `m`, live `QTimer` elapsed seconds, cooperative `Stop` button, and measured `~Ns remaining` only when historical timing for that task+model exists)
  - Modify: `app/gui/widgets/chat_area.py`, `app/gui/controllers/gui_controller.py` (ensure all connection tests, benchmarks, and model calls run off the GUI thread; sanitize technical tracebacks into plain-language errors with recovery hints)
  - Test: `tests/test_gui_progress_and_errors.py`
- **Commit:** `feat(gui): add live progress card and plain-language error recovery`

---

## Verification & Closeout Checklist (Per Deliverable)
1. Run targeted deliverable tests (`tests/test_gui_*.py`, `tests/test_interaction_*.py`, etc.).
2. Run full Windows suite: `$env:QT_QPA_PLATFORM="offscreen"; .\.Senv\Scripts\python.exe -m pytest tests -q` (must be green with 0 failures).
3. Update `docs/FUNCTIONAL_REMEDIATION.md` and `GEMINI.md` baseline test count.
4. Tag `phase1.5-A-done`, `phase1.5-B-done`, `phase1.5-C-done`, `phase1.5-D-done` after each deliverable's full green run.
