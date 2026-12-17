# SentinelAI Desktop — UI/UX Implementation Plan & Baseline Audit (Milestone I0)

**Date:** 2026-12-13  
**Worktree:** `C:\Users\premk\.gemini\antigravity\worktrees\SentinelAi\sentinelai_ui_ux_implementation`  
**Branch:** `sentinelai_ui_ux_implementation` (branched from `phase1.5` at `a4920a1`)  
**Canonical Specification:** `docs/design/sentinelai_ui_ux_architecture_spec_v5.md` *(copied verbatim from `D:\043mk\projects\SentinelAi\docs\superpowers\specs\sentinelai_ui_ux_architecture_spec_v5 (1).md`; SHA256 `A8808299C5371B2A5C6F5DAC6B647356886B9B70ACCCF122019DE83CF52613C6`; original untouched)*  
**Status:** Milestone I0 Final Review — Awaiting Approval for I1

---

## 1. Existing Repository Tree

```text
SentinelAi/
├── GEMINI.md
├── README.md
├── pyproject.toml                  # Python >=3.11, pytest testpaths=["tests"]
├── requirements.txt                # PySide6, requests, pytest
├── packaging/
│   └── sentinelai.spec             # PyInstaller spec (entry: app/gui/main.py, icon: sentinelai.ico)
├── docs/
│   ├── 01-system-overview.md ... 12-future-roadmap.md
│   ├── design/
│   │   ├── brand/                  # SentinelAI SVG/PNG monogram & wordmark assets
│   │   ├── sentinelai_ui_ux_architecture_spec_v5.md
│   │   └── sentinelai_ui_ux_implementation_plan.md
│   └── superpowers/
│       ├── plans/                  # Phase 0, Phase 1, Phase 1.5 plans
│       └── specs/                  # 2026-12-02-sentinelai-agent-platform-design.md
├── app/
│   ├── archon/                     # ArchonAuthority filesystem boundary facade
│   ├── artifacts/                  # Artifact models, types, session ArtifactStore
│   ├── audit/                      # SQLite-backed AuditStore (~/.sentinelai/audit.db)
│   ├── config/                     # settings.py (OLLAMA_URL, MODEL_NAME, context budgets)
│   ├── context/                    # ContextManager, formatter, policy, resolver, window
│   ├── controller/                 # AssistantController (authoritative pipeline coordinator)
│   ├── core/                       # ExecutionHistory, ExecutionOutcome, logger, request_context, timing
│   ├── evaluation/                 # Benchmark, comparator, observer, reporter, storage
│   ├── gui/
│   │   ├── main.py                 # Entry point: python -m app.gui.main
│   │   ├── branding.py             # AppUserModelID, load_app_icon(), asset resolution
│   │   ├── state.py                # AppState, ViewMode
│   │   ├── theme.py                # Theme palette & COMMAND_CENTER_STYLESHEET
│   │   ├── icons.py                # Lucide-compatible inline SVG renderer (IconName, load_svg_icon)
│   │   ├── assets/branding/        # sentinelai.ico, sentinelai.png, sentinelai.svg
│   │   ├── controllers/
│   │   │   └── gui_controller.py   # BackendWorker (QThread) + GuiController (QObject)
│   │   ├── views/
│   │   │   └── main_window.py      # MainWindow (TopBar + Sidebar + QStackedWidget)
│   │   └── widgets/
│   │       ├── activity_view.py    # ActivityCard, ActivityView
│   │       ├── artifact_view.py    # ArtifactDetailDialog, ArtifactView
│   │       ├── chat_area.py        # MessageCard (QTextBrowser), ChatArea (QScrollArea)
│   │       ├── composer.py         # ComposerInput (QPlainTextEdit), Composer
│   │       ├── confirmation_dialog.py # ConfirmationBanner
│   │       ├── settings_view.py    # AddSandboxRootDialog, SettingsView
│   │       ├── sidebar.py          # Sidebar (5 nav buttons + Clear Session + Collapse)
│   │       ├── top_bar.py          # TopBar (brand + status dot + model chip + refresh)
│   │       ├── trace_widget.py     # TraceWidget (collapsible trace + Explain What Happened)
│   │       └── workflow_view.py    # WorkflowStepCard, WorkflowView
│   ├── interaction/                # CommandParser, CapabilityResolver, InteractionRouter
│   ├── launcher/                   # CLI launcher (app/launcher/main.py)
│   ├── llm/                        # LLMService ABC (service.py), Ollama LLMClient (client.py)
│   ├── models/                     # Plan, PlanStep, PlanOutcome, PolicyDecision, FileInfo
│   ├── planner/                    # Planner, RulePlanner, LLMPlanner, PlannerOrchestrator, capabilities/
│   ├── policy/                     # PolicyEngine (Aegis), RiskLevel, confirmation, rules, version
│   ├── registry/                   # ManifestRegistry, builtins, manifest, projections, store
│   ├── tools/                      # ToolExecutor, base, result, registry + application/browser/chat/clipboard/filesystem/terminal
│   ├── utils/                      # error_sanitizer.py, logger.py
│   └── workflows/                  # WorkflowExecutor, WorkflowStepResult, WorkflowResult
└── tests/                          # 1,162 tests across unit, security, registry, interaction, and GUI suites
```

---

## 2. Existing GUI Architecture

- **Entry point (`app/gui/main.py`):** Calls `setup_logger()`, `configure_windows_app_id(APP_USER_MODEL_ID)`, creates `QApplication`, sets `app.setWindowIcon(load_app_icon())`, instantiates `MainWindow()`, and runs `app.exec()`.
- **State (`app/gui/state.py`):**
  - `AppState`: `IDLE`, `PROCESSING`, `STREAMING`, `WAITING_CONFIRMATION`, `CANCEL_REQUESTED`, `CANCELLED`, `COMPLETED`, `FAILED`.
  - `ViewMode`: `CHAT`, `WORKFLOWS`, `ARTIFACTS`, `ACTIVITY`, `SETTINGS`.
- **Controller & Threading (`app/gui/controllers/gui_controller.py`):**
  - `BackendWorker(QThread)` executes `AssistantController.process_message()` (or a callable action like `approve_confirmation`) off the GUI thread and emits `token_emitted`, `completed`, `error_occurred`.
  - `GuiController(QObject)` owns an `AssistantController`, tracks `_state`, enforces single-flight submission, handles cooperative cancellation (`request_stop()` -> `AssistantController.request_cancellation()`), and exposes `get_artifacts()`, `get_history_records()`, `clear_session()`, and sandbox root management (`get_sandbox_roots`, `add_sandbox_root`, `remove_sandbox_root`, `clear_sandbox_roots`).
- **Window & Views (`app/gui/views/main_window.py`):**
  - `MainWindow(QMainWindow)` uses `QVBoxLayout` (`TopBar` + body `QHBoxLayout(Sidebar, QStackedWidget)`).
  - 5 stacked views: `ChatArea + Composer`, `WorkflowView`, `ArtifactView`, `ActivityView`, `SettingsView`.
  - Missing: footer status bar, right contextual inspector, `Home`, `Workspace`, `Capabilities`, `Automations` screens.
- **Chat & Composer (`app/gui/widgets/chat_area.py`, `composer.py`):**
  - `MessageCard(QFrame)` wraps `QTextBrowser` with a "You"/"SentinelAI" header and stretch ratios (`row_layout.addWidget(card, 3)` / `4`).
  - `Composer` has a fixed-height `ComposerInput` (`56px`), no auto-expansion, no attachments, no `+` capability menu, and no `/` autocomplete.
- **Theme & Icons (`app/gui/theme.py`, `icons.py`):**
  - `Theme` defines dark palette and `COMMAND_CENTER_STYLESHEET`.
  - `icons.py` renders Lucide-compatible inline SVG paths via `QSvgRenderer` with `lru_cache`.

---

## 3. Repository Architecture Preservation & Backend Service Mapping

This plan **preserves the actual SentinelAI repository architecture** rather than blindly copying the illustrative module names in `sentinelai_ui_ux_architecture_spec_v5.md` Section 4 (`app/security/`, `app/executor/`, `ChatController`):

| Spec Reference (Illustrative) | Actual Authoritative Module / Class | Preserved Role |
| :--- | :--- | :--- |
| `ChatController` | `app/controller/assistant_controller.py` (`AssistantController`) + `app/gui/controllers/gui_controller.py` (`GuiController`) | Single request pipeline coordinator & QThread worker owner |
| `ManifestRegistry` | `app/registry/store.py` (`ManifestRegistry`), `app/policy/rules.py` (`get_default_registry`) | Single source of truth for capabilities, operations, and tool bindings |
| `Aegis` (`app/policy/`) | `app/policy/engine.py` (`PolicyEngine`), `confirmation.py`, `risk.py` | Sole policy evaluator and confirmation hash/nonce authority |
| `Archon` (`app/security/`) | `app/archon/authority.py` (`ArchonAuthority`), `app/tools/filesystem/sandbox.py` (`SandboxConfig`), `validator.py` (`PathValidator`) | Sole filesystem security boundary and approved-root store |
| `WorkflowExecutor` (`app/executor/`) | `app/workflows/workflow_executor.py` (`WorkflowExecutor`) | Multi-step workflow execution and step status reporting |
| `ToolExecutor` (`app/executor/`) | `app/tools/executor.py` (`ToolExecutor`) | Double-checked `(intent, tool)` dispatch |
| `app/interaction/` | `app/interaction/router.py` (`InteractionRouter`), `parser.py`, `resolver.py` | Slash-command parsing and deterministic plan resolution |
| Artifact service | `app/artifacts/store.py` (`ArtifactStore`), `models.py` | Session-scoped artifact storage owned by `ContextManager` |
| Activity / Audit | `app/core/history.py` (`ExecutionHistory`, `ExecutionRecord`, `ExecutionOutcome`), `app/audit/store.py` (`AuditStore`) | Session execution traces and SQLite audit persistence (`~/.sentinelai/audit.db`) |
| Model provider | `app/llm/service.py` (`LLMService`), `app/llm/client.py` (`LLMClient`) | Local Ollama provider interface |

---

## 4. Security-Flow Mapping

```text
User Input (GUI Composer / Command)
  └─> ViewModel -> ExecutionAdapter -> GuiController.submit_message() -> BackendWorker (QThread)
        └─> AssistantController.process_message()
              ├─> InteractionRouter.route() [DIRECT / RULE / CHAT / SESSION]
              │     └─> Planner (inert Plan/PlanStep only; never touches OS/tools)
              ├─> PolicyEngine.evaluate(plan) [Aegis: ManifestRegistry lookup, fail-closed]
              │     ├─> Denied -> ExecutionOutcome.DENIED (no tool runs)
              │     └─> Confirmation Required -> PendingConfirmation (bound to plan_hash + nonce + TTL)
              │           └─> GUI renders ApprovalCard / ConfirmationBanner
              │                 └─> User clicks Approve -> ApprovalAdapter -> GuiController.approve_confirmation()
              │                       └─> AssistantController.resolve_confirmation()
              └─> WorkflowExecutor / ToolExecutor.execute(plan)
                    ├─> Re-checks ManifestRegistry.is_authorized_pair(intent, tool)
                    └─> FilesystemTool -> ArchonAuthority / PathValidator (canonicalization, containment, no symlinks)
                          └─> ExecutionRecord -> ExecutionHistory + AuditStore (SQLite)
```

---

## 5. Proposed GUI Architecture & Existing-to-Proposed Module Mapping

```text
app/gui/
├── main.py                     # Entry point (DPI + Windows AppUserModelID + MainWindow)
├── branding.py                 # Existing branding & icon loader (preserved)
├── theme.py                    # Extended design tokens (v5.1 hex palette, type scale, radii, QSS)
├── icons.py                    # Extended Lucide SVG icon set (16px/18px, dynamic tinting)
├── state.py                    # Extended ExecutionState + ViewMode (7 sections + Settings) + AppState alias
├── adapters/
│   ├── ports.py                # Typed Protocol interfaces, immutable Presentation DTOs, AdapterMode
│   ├── registry.py             # AdapterBundle / AdapterFactory (explicit MOCK vs LIVE selection)
│   ├── mock/                   # Deterministic DEMO MODE adapters (zero real FS/tool side effects)
│   ├── live/                   # Adapters delegating exclusively to existing app/ services
│   └── unavailable/            # Honest UNAVAILABLE / Coming Later adapters
├── viewmodels/                 # QObject ViewModels per screen + ShellViewModel
├── components/                 # Reusable Design System primitives (Button, Badge, Card, Skeleton, EmptyState, ErrorCard, ChatComposer)
├── animations/                 # Lightweight QPropertyAnimation helpers + reduced-motion support
├── shell/                      # 4-layer MainWindow shell, TopBar, Sidebar, ContextualInspector, StatusBar
├── screens/                    # home/, workspace/, chat/, capabilities/, automations/, activity/, artifacts/, settings/
├── controllers/                # Preserved GuiController (wrapped by Live adapters)
├── views/                      # Preserved MainWindow compatibility shim during migration
└── widgets/                    # Preserved legacy widgets until replaced/migrated atomically
```

| Existing Module | Proposed Role / Target | Migration Strategy |
| :--- | :--- | :--- |
| `app/gui/main.py` | Entry point | Update in I3 to initialize fonts, theme, and new shell |
| `app/gui/branding.py` | Preserved | Reuse `APP_USER_MODEL_ID`, `load_app_icon()`, `configure_windows_app_id()` |
| `app/gui/theme.py` | Extended in place (I2) | Add v5.1 tokens while preserving existing `Theme.*` constants |
| `app/gui/icons.py` | Extended in place (I2) | Add Lucide SVG icons; do not create `icons/` package |
| `app/gui/state.py` | Extended in place (I1) | Add `ExecutionState` and 7-section `ViewMode` values while keeping `AppState` |
| `app/gui/controllers/gui_controller.py` | Preserved & wrapped (I1) | `LiveExecutionAdapter` / `LiveWorkspaceAdapter` delegate to `GuiController` |
| `app/gui/views/main_window.py` | Migrated to `app/gui/shell/main_window.py` (I3) | Keep compatibility re-export in `app/gui/views/main_window.py` |
| `app/gui/widgets/sidebar.py` | Replaced by `app/gui/shell/sidebar.py` (I3) | 7-section grouped navigation + collapsible rail |
| `app/gui/widgets/top_bar.py` | Replaced by `app/gui/shell/top_bar.py` (I3) | Workspace switcher, `Ctrl+K` Global Search, Local status, Settings |
| `app/gui/widgets/chat_area.py` | Replaced by `app/gui/screens/chat/` (I4) | Content-sized `UserMessage` (`<= 72%`), cardless `AssistantMessage` |
| `app/gui/widgets/composer.py` | Replaced by `app/gui/components/chat_composer.py` (I4) | Auto-expanding (`48-240px`), attachments, `+` menu, `/` autocomplete |
| `app/gui/widgets/confirmation_dialog.py` | Replaced by `ApprovalCard` (I6) | Bound strictly to `ApprovalPresentationDTO` |
| `app/gui/widgets/trace_widget.py` | Integrated into `ExecutionSummary` & Inspector (I6) | Collapsible trace + right inspector timeline |
| `app/gui/widgets/activity_view.py` | Replaced by `app/gui/screens/activity/` (I7) | Filterable timeline + inspector trace |
| `app/gui/widgets/artifact_view.py` | Replaced by `app/gui/screens/artifacts/` (I7) | Filterable list/grid + inspector preview + Open Location |
| `app/gui/widgets/settings_view.py` | Replaced by `app/gui/screens/settings/` (I7) | Tabbed Settings (`Privacy & Security` wired to `ArchonAuthority`) |
| `app/gui/widgets/workflow_view.py` | Absorbed into Chat `ProgressCard` + Activity (I6/I7) | Keep until I6/I7 migration is verified |

---

## 6. Milestone I1 — Detailed Technical Specification (Architecture & Integration Foundation)

### 6.1 Exact Existing Files to Modify
1. `app/gui/state.py` — Add `ExecutionState(str, Enum)` (`IDLE`, `SUBMITTING`, `ROUTING`, `THINKING`, `AWAITING_APPROVAL`, `DOING`, `STREAMING`, `COMPLETED`, `CANCELLED`, `FAILED`) and `VALID_EXECUTION_TRANSITIONS` mapping, plus extend `ViewMode` with `HOME`, `WORKSPACE`, `CAPABILITIES`, `AUTOMATIONS` while preserving all existing `AppState` and `ViewMode` (`CHAT`, `WORKFLOWS`, `ARTIFACTS`, `ACTIVITY`, `SETTINGS`) members so existing tests do not break.

### 6.2 Exact New Files to Create
- `app/gui/adapters/__init__.py` — Exports `AdapterMode`, `AdapterBundle`, DTOs, and `Protocol` ports.
- `app/gui/adapters/ports.py` — `AdapterMode` (`MOCK`, `LIVE`, `UNAVAILABLE`), `UIErrorDTO`, `SubmissionResult`, `CancelResult`, `ApprovalAck`, `CapabilityPresentationDTO`, `ExecutionPresentationDTO`, `ApprovalPresentationDTO`, `WorkspacePresentationDTO`, `FileNodePresentationDTO`, `ApprovedRootPresentationDTO`, `TimelineStepDTO`, `ArtifactPresentationDTO`, `ArtifactPreviewDTO`, `AutomationRecipeDTO`, and all `Protocol` interfaces.
- `app/gui/adapters/mock/__init__.py` and `app/gui/adapters/mock/adapters.py` — Deterministic `DEMO MODE` implementations (`MockCapabilityAdapter`, `MockExecutionAdapter`, `MockApprovalAdapter`, `MockWorkspaceAdapter`, `MockActivityAdapter`, `MockArtifactAdapter`, `MockAutomationAdapter`) with zero real filesystem/tool/network side effects.
- `app/gui/adapters/live/__init__.py` and `app/gui/adapters/live/adapters.py` — `LiveCapabilityAdapter` (`ManifestRegistry`), `LiveExecutionAdapter` (`GuiController` / `AssistantController`), `LiveApprovalAdapter` (`GuiController` / `AssistantController`), `LiveWorkspaceAdapter` (`ArchonAuthority`), `LiveActivityAdapter` (`ExecutionHistory` / `AuditStore`), `LiveArtifactAdapter` (`ArtifactStore`).
- `app/gui/adapters/unavailable/__init__.py` and `app/gui/adapters/unavailable/adapters.py` — `UnavailableAutomationAdapter` (Phase 5 recipes/schedules), `UnavailableCapabilityAdapter` / fallback stubs for unimplemented features.
- `app/gui/adapters/registry.py` — `AdapterBundle` dataclass & `create_adapter_bundle(mode: AdapterMode, controller: GuiController | None = None)` factory.
- `app/gui/viewmodels/__init__.py`
- `app/gui/viewmodels/base.py` — `BaseViewModel(QObject)` with `loading_changed`, `error_occurred`, `demo_mode_changed`, subscription tracking, and `dispose()` cleanup.
- `app/gui/viewmodels/shell_viewmodel.py` — `ShellViewModel` (active `ViewMode`, inspector open/width state, adapter mode / `DEMO MODE` indicator, system status summary).
- `app/gui/viewmodels/chat_viewmodel.py` — `ChatViewModel` (execution state machine, single-flight submit/cancel, streaming token/completion/approval signals, subscription cleanup).
- `app/gui/viewmodels/capabilities_viewmodel.py` — `CapabilitiesViewModel` (category/readiness filtering over `CapabilityAdapter`).
- `app/gui/viewmodels/secondary_viewmodels.py` — `WorkspaceViewModel`, `ActivityViewModel`, `ArtifactsViewModel`, `AutomationsViewModel` (thin presentation state over their respective ports).
- `tests/test_gui_adapters.py` — Unit & integration tests for `MOCK`, `LIVE`, and `UNAVAILABLE` adapters, DTO immutability, no-fallback rule, and security boundaries.
- `tests/test_gui_viewmodels.py` — Unit tests for `BaseViewModel`, `ShellViewModel`, `ChatViewModel`, `CapabilitiesViewModel`, state transitions, duplicate/stale event rejection, and subscription cleanup.

### 6.3 Existing Interfaces Reused
- `app.gui.controllers.gui_controller.GuiController` & `BackendWorker` (reused for non-blocking `QThread` execution and signal bridging).
- `app.controller.assistant_controller.AssistantController` (authoritative pipeline, `process_message`, `resolve_confirmation`, `request_cancellation`, `warm_up`, `history`, `context_manager`, `authority`, `audit`).
- `app.registry.store.ManifestRegistry` & `app.policy.rules.get_default_registry` (authoritative capability & operation specs).
- `app.archon.authority.ArchonAuthority` & `app.tools.filesystem.config.AllowedRoot` (authoritative filesystem roots & validation).
- `app.core.history.ExecutionRecord`, `ExecutionOutcome`, `describe_record`.
- `app.artifacts.models.Artifact` & `app.artifacts.store.ArtifactStore`.

### 6.4 Adapter Contracts & Method Signatures (`app/gui/adapters/ports.py`)

```python
class AdapterMode(str, Enum):
    MOCK = "MOCK"
    LIVE = "LIVE"
    UNAVAILABLE = "UNAVAILABLE"

class CapabilityAdapter(Protocol):
    mode: AdapterMode
    def list_capabilities(self) -> list[CapabilityPresentationDTO]: ...
    def get_capability(self, capability_id: str) -> CapabilityPresentationDTO | None: ...

class ExecutionAdapter(Protocol):
    mode: AdapterMode
    def submit(self, request_text: str, workspace_id: str | None = None) -> SubmissionResult: ...
    def cancel(self, execution_id: str) -> CancelResult: ...
    def subscribe(self, execution_id: str, listener: ExecutionEventListener) -> SubscriptionHandle: ...

class ApprovalAdapter(Protocol):
    mode: AdapterMode
    def submit_decision(self, approval_reference: str, decision: str) -> ApprovalAck: ...

class WorkspaceAdapter(Protocol):
    mode: AdapterMode
    def list_workspaces(self) -> list[WorkspacePresentationDTO]: ...
    def list_directory(self, path: str) -> list[FileNodePresentationDTO]: ...
    def get_approved_roots(self) -> list[ApprovedRootPresentationDTO]: ...

class ActivityAdapter(Protocol):
    mode: AdapterMode
    def list_executions(self, filter_state: str | None = None) -> list[ExecutionPresentationDTO]: ...
    def get_timeline(self, execution_id: str) -> list[TimelineStepDTO]: ...

class ArtifactAdapter(Protocol):
    mode: AdapterMode
    def list_artifacts(self) -> list[ArtifactPresentationDTO]: ...
    def get_artifact_preview(self, artifact_id: str) -> ArtifactPreviewDTO | None: ...

class AutomationAdapter(Protocol):
    mode: AdapterMode
    def list_recipes(self) -> list[AutomationRecipeDTO]: ...
    def unavailable_reason(self) -> str | None: ...
```

### 6.5 ViewModel Responsibilities
- Hold immutable presentation DTO snapshots and expose Qt `Signal`s for view binding.
- Never import `ToolExecutor`, `PolicyEngine`, `PathValidator`, or `LLMClient` directly.
- Validate state transitions against `VALID_EXECUTION_TRANSITIONS` before updating `ExecutionState`.
- Track `is_demo_mode` from `AdapterBundle.mode == AdapterMode.MOCK`.

### 6.6 Qt Threading & Signal/Slot Strategy
- All `LIVE` execution and warm-up calls run through `GuiController` / `BackendWorker(QThread)` (or a lightweight `AdapterWorker(QThread)` for `WorkspaceAdapter.list_directory` / `ActivityAdapter` I/O) so the Qt GUI thread never blocks on model inference, SQLite queries, or filesystem traversal.
- Cross-thread notifications use Qt signals/slots (`Qt.QueuedConnection` across thread boundaries).
- `ChatViewModel` enforces single-flight submission and delegates cooperative cancellation to `ExecutionAdapter.cancel()`, never marking `CANCELLED` until confirmed by backend completion/cancellation outcome.

### 6.7 Event Subscription & Cleanup Strategy
- `ExecutionAdapter.subscribe()` returns a `SubscriptionHandle` with an explicit `unsubscribe()` method.
- `BaseViewModel` maintains a list of active `SubscriptionHandle`s and Qt signal connections; `dispose()` (also wired to `QObject.destroyed`) unsubscribes all handles and stops any owned timers/workers cleanly.
- `LiveExecutionAdapter` bridges `GuiController` signals (`token_received`, `response_completed`, `confirmation_requested`, `error_occurred`, `state_changed`) to registered listeners and disconnects cleanly on `unsubscribe()`.

### 6.8 Mock, Live, and Unavailable Adapter Boundaries
- **Explicit mode selection:** `create_adapter_bundle(mode=...)` configures `MOCK` or `LIVE` explicitly; `LIVE` never silently falls back to `MOCK` on error or offline model.
- **`MOCK`:** Returns deterministic frozen DTO fixtures; never touches disk, clipboard, network, or `AssistantController`; surfaces `is_demo_mode = True`.
- **`LIVE`:** Delegates exclusively to existing `app/` services; unimplemented Phase 2–10 domains (e.g., `Automations`) use `UnavailableAutomationAdapter` (`mode = AdapterMode.UNAVAILABLE`) even in `LIVE` mode.
- **`UNAVAILABLE`:** Returns empty lists / `None` with explicit `unavailable_reason` so the UI renders honest `Coming Later` / disabled states.

### 6.9 Unit & Integration Tests to Introduce in I1
- `tests/test_gui_adapters.py`:
  - DTO immutability (`frozen=True`).
  - `Mock*Adapter` determinism and zero filesystem/tool side effects.
  - `LiveCapabilityAdapter` reads real `ManifestRegistry` and maps `allowed`/`implemented` to `AVAILABLE` / `NEEDS_SETUP` / `COMING_LATER`.
  - `LiveWorkspaceAdapter` delegates to `ArchonAuthority` and denies unapproved paths.
  - `LiveExecutionAdapter` & `LiveApprovalAdapter` delegate to `GuiController` / `AssistantController` without bypassing `PolicyEngine`, and never fall back to `MOCK` on failure.
  - `UnavailableAutomationAdapter` reports `AdapterMode.UNAVAILABLE` and `unavailable_reason()`.
- `tests/test_gui_viewmodels.py`:
  - `ChatViewModel` valid/invalid `ExecutionState` transitions, duplicate-submit rejection, stale event rejection, and `dispose()` subscription cleanup.
  - `ShellViewModel` `DEMO MODE` flag propagation and `ViewMode` switching.
  - `CapabilitiesViewModel` search/category/readiness filtering.

### 6.10 Existing Security Modules Remaining Untouched
All of `app/archon/`, `app/policy/`, `app/registry/`, `app/tools/executor.py`, `app/tools/filesystem/`, `app/workflows/`, `app/interaction/`, `app/controller/`, and `app/audit/` remain **100% untouched** in I1. I1 introduces **no** second capability registry, **no** second policy engine, **no** second authorization system, **no** second executor, **no** second model client, and **no** second filesystem security boundary.

---

## 7. Complete I1–I9 Implementation Roadmap

| Milestone | Scope & Deliverables | Key Acceptance Criteria |
| :--- | :--- | :--- |
| **I1: Architecture & Integration Foundation** | `app/gui/state.py` extensions, `app/gui/adapters/` (`ports.py`, `registry.py`, `mock/`, `live/`, `unavailable/`), `app/gui/viewmodels/`, `tests/test_gui_adapters.py`, `tests/test_gui_viewmodels.py`. | Existing backend imports intact; 1,162+ baseline tests pass; new adapter/viewmodel tests pass; GUI starts with controlled mock or explicit live adapter; zero security logic in GUI. |
| **I2: Design System** | Extend `app/gui/theme.py` (v5.1 hex tokens, type scale, radii) & `app/gui/icons.py` (Lucide SVGs); create `app/gui/components/` (buttons, inputs, cards, badges, dividers, tooltips, dialogs, empty states, skeletons, error cards). | All components consume centralized tokens; high-contrast readable text; visible focus rings; zero shadowing of `theme.py` / `icons.py`. |
| **I3: Four-Layer Application Shell** | Create `app/gui/shell/` (`main_window.py`, `top_bar.py`, `sidebar.py`, `inspector.py`, `status_bar.py`) + `app/gui/animations/`; 7 nav sections (`Home`, `Workspace`, `Chat`, `Capabilities`, `Automations`, `Activity`, `Artifacts`) + `Settings` in top bar; `Ctrl+I` resizable persisted inspector; compatibility shim in `app/gui/views/main_window.py`. | All 7 sections navigable; single navigation implementation; inspector scrolls & resizes independently and persists width; no overlapping panels. |
| **I4: Chat & Composer** | `app/gui/screens/chat/` (`ChatHeader`, centered `900–1000px` `ConversationView`, compact `<=72%` right-aligned `UserMessage`, cardless left-aligned `AssistantMessage`, markdown/code/tables, file/artifact/error cards) + `app/gui/components/chat_composer.py` (multiline `48–240px` auto-expand, attachments, `+` menu, `/` popup, Send/Stop morphing). | Short messages compact; long text wraps cleanly; horizontal scroll on code blocks; streaming batched (`30–50ms`) without freezing UI; Stop works truthfully. |
| **I5: Capabilities & Command Interface** | `app/gui/screens/capabilities/` (search, category & readiness filters `AVAILABLE` / `NEEDS_SETUP` / `COMING_LATER`, cards, inspector details) + `+` capability menu + `/` autocomplete popup with `Enter` guard, backed by `ManifestRegistry`. | Capability cards match `ManifestRegistry`; `COMING_LATER` non-executable; commands route through `InteractionRouter` / `PolicyEngine`; Enter selects autocomplete without premature send. |
| **I6: Execution & Approval UX** | Execution state machine (`IDLE`..`COMPLETED`/`CANCELLED`/`FAILED`), `ProgressCard`, `ApprovalCard` (strictly `ApprovalPresentationDTO`), collapsed `ExecutionSummary`, `ErrorCard`, duplicate/stale event rejection, backend disconnect & cancellation handling. | No fabricated completion; no duplicate progress cards; animations stop immediately on terminal states; approval outcomes confirmed by backend only. |
| **I7: Secondary Screens** | `app/gui/screens/home/`, `workspace/` (Archon-scoped), `automations/` (`UNAVAILABLE` Phase 5), `activity/`, `artifacts/`, `settings/` (`General`, `Models & Performance`, `Folders & Apps`, `Privacy & Security`, `Advanced`). | Every screen implements Empty, Loading, Normal, Error, Interaction, and Responsive states; unavailable features never simulated as implemented; security settings delegate to `ArchonAuthority`. |
| **I8: Responsive Design, Accessibility & Performance** | Breakpoints (`>=1440`, `1200–1439`, `900–1199` icon rail, `<900` overlay inspector), keyboard navigation (`Ctrl+K`, `Ctrl+N`, `Ctrl+I`, `Ctrl+L`, `Esc`, `Tab`), focus rings, reduced-motion, screen-reader labels, 100%/150%/200% DPI scaling, streaming batching & lazy loading. | Zero horizontal overflow, zero clipped labels, zero overlapping panels at all breakpoints and DPI scales; smooth on CPU-only/low-RAM hardware. |
| **I9: Live Integration & Final Regression** | End-to-end live verification (`AssistantController`, `ManifestRegistry`, `PolicyEngine`, `ArchonAuthority`, `WorkflowExecutor`, `ToolExecutor`), `packaging/sentinelai.spec` check, full unit/integration/UI/security regression, Windows screenshots of all screens, final report. | All 1,162+ tests + new UI/adapter/integration tests pass; security invariants verified; Windows app visually verified across all 7 screens + Settings. |

---

## 8. Baseline Protection Strategy (1,162 Tests)

1. **Compatibility shims during migration:** Keep `app/gui/views/main_window.py` re-exporting `MainWindow`, keep `AppState` and existing `ViewMode` members in `app/gui/state.py`, and keep `GuiController` public methods intact so all 37 existing GUI tests remain green at every milestone.
2. **Atomic widget retirement:** Legacy `app/gui/widgets/*` modules are only retired after their replacement screen/component passes all equivalent tests and existing test imports are updated atomically in the same milestone.
3. **Full-suite gate on every milestone:** Run `D:\043mk\projects\SentinelAi\.Senv\Scripts\python.exe -m pytest tests -q` (with `BypassSandbox: true` for `~/.sentinelai/` access) after every milestone before requesting approval. Zero test deletions or weakened assertions permitted without explicit justification.

---

## 9. Baseline Test Report & Open Decisions for Approval

- **Baseline Test Result:** `1162 passed in 131.05s` (`D:\043mk\projects\SentinelAi\.Senv\Scripts\python.exe -m pytest tests -q`).
- **GUI Subset Result:** `37 passed in 51.19s`.
- **Outstanding Decisions Requiring User Approval Before I1:**
  1. **Shortcut `Ctrl+K` migration:** Reassign `Ctrl+K` from Clear Session to Global Search (per v5.1), using `Ctrl+N` for New Chat and a dedicated button/shortcut for Clear Session (updating any affected GUI test if needed in I3).
  2. **`AppUserModelID` value:** Keep existing `"Prem.SentinelAI.Desktop"` in `app/gui/branding.py` (tested by `test_gui_branding.py`) rather than changing to `"SentinelAI.Desktop.App.1"` from v5.1.
  3. **Canonical Spec Copy:** Confirm keeping the verbatim copy at `docs/design/sentinelai_ui_ux_architecture_spec_v5.md` (SHA256-verified against `docs/superpowers/specs/sentinelai_ui_ux_architecture_spec_v5 (1).md`).
  4. **Commit I0 docs:** Confirm committing `docs/design/sentinelai_ui_ux_architecture_spec_v5.md` and `docs/design/sentinelai_ui_ux_implementation_plan.md` on branch `sentinelai_ui_ux_implementation` before starting I1.
