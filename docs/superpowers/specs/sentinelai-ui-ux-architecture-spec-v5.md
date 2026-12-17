# SentinelAI Desktop Product: UI/UX Architecture & Implementation Specification (v5.1 — Final Baseline)

**Target Stack:** Python 3.11+ / PySide6 (Qt 6) for Windows Desktop  
**Architecture Pattern:** Presentation-Layer MVVM + Typed Adapter Ports inside existing `app/`  
**Target Repository Path:** `docs/design/sentinelai_ui_ux_architecture_spec_v5.md`  
**Audience:** Engineering & AI Coding Agents (Antigravity)  

---

## 1. Product Vision & Core Architectural Constraints

SentinelAI is a local AI agent operating environment—not a Python utility with a bolted-on chat box, and not a generic chatbot with a sidebar. Its UI is designed around future backend capabilities across Phases 1–10 (personal memory and RAG, background jobs and multi-step workflows, recipes and automation suggestions, browser and desktop automation, MCP integrations, voice interactions, project workspaces, and audit history) without pretending those capabilities already exist.

Its UX combines:
* **VS Code:** Workspace and file navigation
* **Linear:** Clean hierarchy and task presentation
* **Raycast:** Fast command interaction (`Ctrl+K`, `/`, `+`)
* **ChatGPT:** Compact, content-driven conversational layout
* **Enterprise monitoring dashboards:** Execution visibility, auditability, and explicit permissions

> **Core Design Principle:** Complexity lives in the engineering, never in the user's experience.

### User-Facing Language Translation (Zero Internal Jargon)

Ordinary users must never see internal system names (`Aegis`, `Archon`, `authorization spine`, `policy version`, `execution internals`, or raw request/artifact IDs). Translate all internal events into clear, human-readable UI copy:

| Internal Operation | User-Facing UI Copy |
| :--- | :--- |
| Aegis policy evaluation | `Checking permissions` |
| Archon authorization | `Checking folder access` |
| Tool execution | `Reading README.md` (or specific active verb) |
| Workflow execution | `Working through your request` |
| Policy denial | `This folder hasn't been approved` |
| Model inference | `Thinking` |
| Artifact creation | `File created` |

### Non-Negotiable Security Boundary

1. **The GUI is strictly a presentation layer—never an authority layer.** `app/gui/` only presents capabilities, captures user intent, renders real execution events, and forwards user approval choices.
2. **Existing `app/policy/`, `app/security/`, and `app/executor/`** remain the sole enforcers of folder scopes, application permissions, and action approvals. The GUI must never independently decide that an operation is safe.
3. **Strict Demo vs. Live Separation:** While building UI-first against mock adapters, every screen consuming mock data must visibly surface a persistent `DEMO MODE` indicator.

### Windows Desktop Icon & Identity Integration

Packaging and startup initialization must configure all five Windows icon surfaces:

| Windows Surface | Controlling Mechanism | Implementation Requirement |
| :--- | :--- | :--- |
| **Window Title Bar** | `QApplication.setWindowIcon()` | Load multi-resolution `.ico` (`16, 24, 32, 48, 256px`) in `main.py` before `QMainWindow` instantiation. |
| **Taskbar & Grouping** | Windows `AppUserModelID` + `.exe` icon | Call `ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SentinelAI.Desktop.App.1")` before creating the Qt app. |
| **Alt+Tab Switcher** | Native HWND large/small icon | Inherited from `QApplication.setWindowIcon()` + `.exe` resource when `AppUserModelID` is set. |
| **Desktop / Start Shortcut** | `.lnk` shortcut icon resource | Configured in Windows installer (Inno Setup / WiX / MSIX) pointing to the packaged `.exe`. |
| **Installed App & Explorer** | Executable PE resource | Embedded via PyInstaller / Nuitka `--icon=assets/sentinelai.ico` and version manifest. |

### Absolute Backend Ownership and Security Integrity

The existing SentinelAI backend is authoritative. The frontend redesign must never create alternative implementations of existing backend responsibilities.

**Strictly prohibited:**
* A second capability registry.
* A second policy engine.
* A second authorization system.
* A second filesystem security boundary.
* A second workflow executor.
* A second tool execution pipeline.
* A parallel model client.
* A separate application permission system.
* A fake audit or execution history presented as real.

**The frontend may contain:** ViewModels, Presentation DTOs, Adapter interfaces, UI state reducers, Mock presentation fixtures, and Rendering/interaction logic.

#### Security Event Integrity

The frontend cannot declare an operation: **Approved**, **Authorized**, **Executed**, **Completed**, **Successfully written**, or **Successfully deleted**. These states must be derived from authoritative backend responses or execution events. A user clicking **Approve** only submits an approval decision request; the UI must wait for the backend to confirm the resulting state. If the backend is unavailable or the result is unknown, display an explicit pending or unknown state—never convert a missing response into successful authorization. Existing Aegis, Archon, `WorkflowExecutor`, and `ToolExecutor` remain authoritative.

---

## 2. Four-Layer Shell & 7-Section Information Architecture

SentinelAI is structured into **four structural layers**:

1. **Global Navigation** — Left sidebar (`7` grouped sections) + Global Top Bar (`Workspace switcher`, `Ctrl+K` Global Search, `Local` status, `Settings ⚙`) + Footer Status Bar (`System operational`, `Model`, `CPU`, `RAM`, `Version`).
2. **Workspace Canvas** — Central stage where each of the 7 sections has its own distinct layout.
3. **Contextual Inspector** — Right-hand panel (`Ctrl+I` to toggle) that adapts to the active screen and selection.
4. **Command Composer** — Adaptive multiline input anchored at the bottom of Chat (and available in Home/Workspace).

```text
┌──────────────────────────────────────────────────────────────────────┐
│ SENTINELAI   [Workspace ▾]  [Search Ctrl+K]       ● LOCAL    Settings │
├──────────────┬──────────────────────────────────────┬────────────────┤
│ MAIN         │                                      │                │
│  ◈ Home      │                                      │  CONTEXT       │
│  ▦ Workspace │             MAIN CANVAS              │  INSPECTOR     │
│  ⌘ Chat      │                                      │                │
│              │        Unique layout per page        │  Dynamic       │
│ MANAGEMENT   │                                      │  content       │
│  ◇ Capabil.  │                                      │                │
│  ⚡ Automate  │                                      │  (Collapsible, │
│  ◷ Activity  │                                      │   remembers    │
│  ▤ Artifacts │                                      │   width)       │
│              ├──────────────────────────────────────┤                │
│              │  +   Ask SentinelAI...          ↑    │                │
├──────────────┴──────────────────────────────────────┴────────────────┤
│ ● System operational    Model: llama3.2:1b    CPU    RAM    v0.x     │
└──────────────────────────────────────────────────────────────────────┘
```

### Concrete Screen-Level Layouts & Required States

Do **not** make Home and Chat two versions of the same screen. Every screen below must implement **Empty state, Loading state, Normal state, Error state, Interaction behavior, and Responsive behavior**:

| Screen | Required Structural Layout | Screen-Specific States & Behavior |
| :--- | :--- | :--- |
| **Home** (`MAIN`) | Welcome header, workspace overview, 3-card status strip (capabilities, recent tasks, model health), quick actions, recent tasks/artifacts list, bottom quick prompt. | **Empty:** Onboarding prompt + quick actions. **Loading:** 3-card skeleton. **Normal:** Live/mock KPIs + 1-click quick action dispatch to Chat. **Error:** Offline model banner with retry. |
| **Workspace** (`MAIN`) | 3-pane desktop file environment: left folder tree, center file browser, right selected-file inspector, bottom contextual composer. | **Empty:** "No approved folders" + `Configure Folders` CTA. **Loading:** Tree skeleton. **Normal:** Select file -> preview in inspector or send to Chat. **Error:** Access denied / missing path banner. |
| **Chat** (`MAIN`) | ChatHeader, centered (`900–1000px`) scrollable ConversationView, adaptive `UserMessage` / `AssistantMessage` / inline cards, bottom `ChatComposer`, contextual inspector. | **Empty:** Centered prompt + 4 starter chips. **Loading:** `THINKING` / `DOING` event cards. **Normal:** Streaming prose + collapsed `Execution details ▾`. **Error:** Embedded `ErrorCard` with recovery CTA. |
| **Capabilities** (`MGMT`) | Search bar, category & readiness filters (`All / Available / Needs setup / Coming later`), grouped capability cards. | **Empty:** "No matching capabilities" + clear filter. **Loading:** Grid skeleton. **Normal:** Select card -> details in inspector; `COMING_LATER` non-executable. **Error:** Registry unavailable banner. |
| **Automations** (`MGMT`) | Segmented tabs (`Saved Recipes`, `Suggestions`, `Schedules`), recipe cards, unavailability/Phase 5 status indicators. | **Empty:** "Automations arrive in Phase 5" + preview cards. **Loading:** List skeleton. **Normal:** Read-only preview / `UNAVAILABLE` state until Phase 5. **Error:** Service error banner. |
| **Activity** (`MGMT`) | Status filters (`Running`, `Completed`, `Audit`), execution timeline list, step-by-step trace in right inspector. | **Empty:** "No activity recorded yet". **Loading:** Timeline skeleton. **Normal:** Live spinner for running tasks; click row -> timeline in inspector. **Error:** Log load failure + retry. |
| **Artifacts** (`MGMT`) | Filterable file/output grid or list, inline preview, metadata, originating task link in right inspector. | **Empty:** "No artifacts generated yet". **Loading:** Card skeleton. **Normal:** Select artifact -> preview + `Open Location`. **Error:** Missing file on disk warning. |

> **Settings & Security:** `Settings` opens from the global top bar (`⚙`) and houses `General`, `Models & Performance`, `Folders & Apps`, **`Privacy & Security`** (Approved Folders `R/W/D`, Registered Apps, Approval Rules, Recent Access Audit, Revoke Controls), and `Advanced`.

### Contextual Right Inspector Behavior

The right inspector supports **collapse/expand (`Ctrl+I`)**, **a user-resizable splitter with persisted width across sessions**, **smooth slide transition (`180–220ms`)**, **overlay mode on smaller windows (`< 900px`)**, and **independent scrolling**:

| Active Context | Inspector Contents |
| :--- | :--- |
| **Home** | Workspace overview and system health |
| **Workspace** | Selected file details, size, and access scope (`Read-only` / `Read-Write`) |
| **Chat** | Current request details, step-by-step execution trace, and attached files |
| **Capabilities** | Required permissions, availability status, and configuration |
| **Automations** | Recipe details, triggers, schedules, and required permissions |
| **Activity** | Execution timeline, timings, and security decisions |
| **Artifacts** | File preview, metadata, and originating task link |

### Responsive Application Layout

| Breakpoint | Shell & Panel Behavior |
| :--- | :--- |
| **Wide Desktop (`>= 1440px`)** | Persistent expanded left navigation, main canvas, persistent resizable right inspector, full top/footer bars, centered Chat (`900–1000px` max). |
| **Standard Desktop (`1200–1439px`)** | Left navigation expanded, narrower inspector, main canvas prioritized, Chat adapts to available width. |
| **Compact Desktop (`900–1199px`)** | Left navigation collapses to icon rail, inspector collapsible, inspector never shrinks main canvas below minimum usable width, composer anchored at bottom. |
| **Narrow Window (`< 900px`)** | Inspector switches to overlay drawer, navigation becomes compact collapsible panel, main content receives full width, panels never permanently consume canvas space. |

**Layout Constraints:** Zero horizontal application-level overflow; zero overlapping navigation, composer, or inspector; independent scrolling for navigation, canvas, and inspector; preserve scroll position on panel toggle; respect Windows DPI scaling; persist user-selected panel widths; test at intermediate widths as well as breakpoint boundaries.

---

## 3. Design System & Visual Tokens (Dark Enterprise Desktop)

### Color Tokens

| Token Name | Hex Value | Usage |
| :--- | :--- | :--- |
| `bg.app` | `#0B0F17` | Main application & chat canvas background |
| `bg.sidebar` | `#101722` | Left navigation rail, top bar, footer status bar |
| `bg.surface` | `#151E2B` | Cards, right inspector, assistant contextual cards |
| `bg.elevated` | `#1B2635` | User message bubbles, composer box, popovers, modals |
| `border.default` | `#263344` | Default 1px container, card, and input borders |
| `border.subtle` | `#1D2938` | Hairline dividers and table row separators |
| `text.primary` | `#E8EDF5` | Primary headings and body copy (WCAG >= 4.5:1) |
| `text.secondary` | `#94A3B8` | Descriptions, timestamps, metadata |
| `text.muted` | `#64748B` | Placeholders, disabled labels, `Coming later` tags, shortcuts |
| `accent.primary` | `#3B82F6` | Sentinel Electric Blue (primary CTAs, active nav, focus rings) |
| `accent.secondary` | `#22D3EE` | Restrained Cyan (execution mode badges, subtle telemetry highlights) |
| `status.success` | `#22C55E` | Muted Green (completed steps, operational indicator) |
| `status.warning` | `#F59E0B` | Amber (approval required, `Needs setup` state) |
| `status.error` | `#EF4444` | Muted Red (policy denied, execution failure, revoke actions) |

### Typography, Radii & Visual Restraint

* **Fonts:** `Inter` (primary UI, bundled in `assets/fonts/`), `Segoe UI Variable` (Windows fallback), `JetBrains Mono` (paths, slash commands, code blocks, trace output).
* **Type Scale:** Page Title `18px SemiBold`, Section Header `13px SemiBold`, Card Title `13px Medium`, Body `13px Regular` (`line-height: 1.45`), Caption/Badge `11px Medium`.
* **Corner Radii:** `12px` for composer and user bubbles; `8px` for contextual cards and popovers; `6px` for buttons and list items; `4px` for status pills.
* **Icons:** Consistent **Lucide SVG** icon set (`16px` nav/inline, `18px` cards, `1.5px` stroke width), tinted dynamically.
* **Visual Restraint:** Subtle `1px` borders instead of glowing outlines; no excessive rounded corners; restrained gradients; no oversized empty cards; keep brand symbol small and recognizable.

---

## 4. UI-First Integration Contract & Repository Architecture

**Critical Rule:** Do **not** create a parallel registry, policy engine, executor, or security implementation outside `app/`. Build `app/gui/` strictly as a presentation layer communicating through typed adapter interfaces:

```text
             PySide6 FRONTEND (app/gui/)
                    |
             Presentation Layer (screens/, widgets/, components/)
                    |
               ViewModels (Qt Signals & Slots)
                    |
             Adapter Interfaces (app/gui/adapters/ports.py)
                    |
       +------------+------------+
       |            |            |
  Mock Adapters  Live Adapters  Unavailable Adapters
  (DEMO MODE)    (Existing)     (Future Phases)
                    |
       Existing Services (app/)
```

### Concrete Adapter Interface Signatures (`app/gui/adapters/ports.py`)

These are frontend-facing `Protocol` interfaces, not new execution implementations. Live adapters delegate to existing `app/` services; mock adapters return presentation fixtures only.

```python
from typing import Protocol

class CapabilityAdapter(Protocol):
    def list_capabilities(self) -> list[CapabilityPresentationDTO]: ...
    def get_capability(self, capability_id: str) -> CapabilityPresentationDTO | None: ...

class ExecutionAdapter(Protocol):
    def submit(self, request: UserRequest) -> SubmissionResult: ...
    def cancel(self, execution_id: str) -> CancelResult: ...
    def subscribe(self, execution_id: str) -> None: ...

class ApprovalAdapter(Protocol):
    def submit_decision(self, approval_reference: str, decision: str) -> ApprovalAck: ...

class WorkspaceAdapter(Protocol):
    def list_workspaces(self) -> list[WorkspacePresentationDTO]: ...
    def list_directory(self, path: str) -> list[FileNodePresentationDTO]: ...
    def get_approved_roots(self) -> list[ApprovedRootPresentationDTO]: ...

class ActivityAdapter(Protocol):
    def list_executions(self, filter_state: str | None = None) -> list[ExecutionPresentationDTO]: ...
    def get_timeline(self, execution_id: str) -> list[TimelineStepDTO]: ...

class ArtifactAdapter(Protocol):
    def list_artifacts(self) -> list[ArtifactPresentationDTO]: ...
    def get_artifact_preview(self, artifact_id: str) -> ArtifactPreviewDTO | None: ...
```

### Authoritative Frontend-to-Backend Integration Mapping

| Frontend Responsibility | Existing Backend Authority |
| :--- | :--- |
| Capability discovery | `ManifestRegistry` |
| Chat requests | `ChatController` |
| Execution | `WorkflowExecutor` |
| Tool execution | `ToolExecutor` |
| Folder permissions | `Archon` |
| Policy decisions | `Aegis` |
| Artifact retrieval | Existing artifact service |
| Workflow progress | Existing workflow events |
| Future Phase 2–10 features (no backend yet) | `UNAVAILABLE` adapter (never build a parallel backend) |

### Target `app/gui/` Directory Structure & Compatibility Rules

```text
app/
├── gui/
│   ├── theme.py        # Existing theme module (extend; do not shadow with theme/)
│   ├── icons.py        # Existing icons module (extend; do not shadow with icons/)
│   ├── widgets/        # Existing widgets (sidebar.py, top_bar.py, chat_area.py, etc.)
│   ├── shell/          # main_window.py, inspector.py, status_bar.py
│   ├── screens/        # home/, workspace/, chat/, capabilities/, automations/, activity/, artifacts/, settings/
│   ├── components/     # Reusable cards, popovers, ChatComposer
│   ├── animations/     # Lightweight QPropertyAnimation + QPainter helpers
│   ├── viewmodels/     # Qt Signal/Slot state controllers per screen
│   └── adapters/       # ports.py, mock/, live/, unavailable/
├── interaction/        # Existing command & interaction routing
├── registry/           # Existing ManifestRegistry
├── policy/             # Existing Aegis policy engine
├── security/           # Existing Archon authority
├── tools/              # Existing tools
├── executor/           # Existing WorkflowExecutor
└── controller/         # Existing ChatController
```

**Repository Compatibility & Migration Rules:**
1. Existing modules (`theme.py`, `icons.py`, `widgets/sidebar.py`, `widgets/top_bar.py`, `widgets/chat_area.py`) are authoritative until a migration is explicitly approved.
2. Do not create `theme/` or `icons/` packages that conflict with `theme.py` or `icons.py`.
3. Extend existing modules when responsibilities remain appropriate; introduce new packages only with clear architectural benefit.
4. Preserve existing public interfaces and imports; if migration is necessary, update imports, tests, and initialization atomically.
5. Never maintain two implementations of the same UI responsibility.
6. At **U0**, produce: existing tree, proposed tree, old-to-new mapping, unchanged files, modified files, new files, and import compatibility risks. **Do not modify product code until U0 is approved.**

### Frontend Capability Contract

The frontend consumes an immutable presentation projection of `ManifestRegistry`—**never a second registry**:

* **`CapabilityPresentationDTO`**: `capability_id`, `display_name`, `description`, `icon_name`, `category`, `readiness` (`AVAILABLE | NEEDS_SETUP | COMING_LATER`), `unavailable_reason`, `configuration_required`, `supported_entry_points`, `input_schema`.
* **`ExecutionPresentationDTO`**: `execution_id`, `capability_id`, `state`, `current_operation`, `completed_steps`, `total_steps`, `elapsed_ms`, `result_summary`, `error`.
* **`ApprovalPresentationDTO`**: `approval_reference` (opaque), `target_description`, `operation_description`, `reason`, `scope_description`, `consequences`, `allowed_decisions`, `status` (`PENDING | APPROVED | DENIED | EXPIRED`).

**Contract Rules:** DTOs are immutable snapshots; updates arrive via typed signals/events; missing backend info remains unknown; unknown capability states default to non-executable; frontend never derives permissions from labels/icons; DTOs/events are validated before rendering; reuse backend models via mapping adapters without duplicating domain models.

### Adapter Modes, Data Provenance & No Parallel Backend

Every adapter declares `MOCK`, `LIVE`, or `UNAVAILABLE`:
* **`MOCK`:** Deterministic sample data only. Never accesses real files, executes real tools, grants permissions, creates real approvals, writes real artifacts, or emits fake audit records. Persistent `DEMO MODE` indicator required.
* **`LIVE`:** Delegates exclusively to existing `app/` services, preserving the security pipeline.
* **`UNAVAILABLE`:** Displays planned feature, `Coming Later`/`Unavailable` state, disabled controls, and missing dependency—never fabricated results.
* **Selection Rules:** Explicit mode selection; live failure must never silently fall back to mock; mock and live data never mixed without source labels; switching modes never alters approved roots or permissions; no parallel backend services may be created.

---

## 5. Chat Interface Redesign & Measurable Acceptance Tests

**Objective:** Replace oversized message cards and black header strips with a ChatGPT-style conversational layout where **content determines container size**, while preserving SentinelAI branding and execution transparency.

### Adaptive Sizing Rules

| Element | Required Behavior |
| :--- | :--- |
| **User message** | Right-aligned compact bubble; width grows with content up to `72%` of conversation width; height calculated via `QTextDocument` against actual width. |
| **Assistant response** | Left-aligned natural document flow using available conversation width (`900–1000px` centered max width); no permanent outer card or black header strip. |
| **Long text** | Wraps naturally; recalculates height cleanly on window resize with zero clipping. |
| **Code blocks** | Horizontal scrolling when necessary; bounded vertical height with internal scroll + Copy action. |
| **Tables** | Fit available width or scroll horizontally without breaking conversation layout. |
| **Composer** | Anchored at bottom; grows vertically as user types (`48–56px` 1 line up to **`200–240px`** configurable max height based on window size), then scrolls internally. |
| **Attachments** | Compact inline attachment preview cards displayed directly above the composer. |

### `ChatPage` Component Decomposition

```text
ChatPage
├── ChatHeader (New Chat, History dropdown, Model & Local status)
├── ConversationView (Vertically scrollable, centered 900–1000px max width)
│   ├── UserMessage (Compact right-aligned adaptive bubble)
│   ├── AssistantMessage (Left-aligned natural prose flow)
│   │   ├── MarkdownRenderer, CodeBlock, FileCard, ArtifactCard
│   │   ├── ApprovalCard, ProgressCard, ExecutionSummary (collapsed by default), ErrorCard
└── ChatComposer (Anchored at bottom, max height 200–240px)
    ├── AttachmentButton & AttachmentPreviewStrip
    ├── CapabilityButton ("+" grouped menu)
    ├── MultilineInput (Auto-expanding QTextEdit)
    ├── CommandAutocomplete ("/" floating popup)
    └── SendStopButton (Morphs Send ↑ <-> Stop ■)
```

### Measurable UI Acceptance Tests (Given / When / Then)

| Area | Given | When | Then |
| :--- | :--- | :--- | :--- |
| **Composer Sizing** | A composer containing a 2,000-character prompt | The user continues typing | 1. Expands vertically; 2. Never exceeds configured max (`200–240px`); 3. Excess content scrolls internally; 4. Send button stays visible; 5. Conversation viewport never overlaps composer. |
| **Message Sizing** | A 2-word user message and a 400-word prompt | Both render in `ConversationView` | 2-word bubble stays compact (`< 200px` wide); 400-word bubble wraps at `<= 72%` width with zero clipping or fixed-height whitespace. |
| **Inspector Resize** | Main window at `1440px` width | User drags inspector splitter and restarts app | Inspector resizes smoothly within min/max bounds, canvas never clips, and width persists across restart. |
| **Sidebar Collapse** | Window resized from `1440px` to `950px` | Width crosses `< 1200px` and `< 900px` | Sidebar collapses to icon rail (`900–1199px`) and inspector switches to overlay drawer (`< 900px`) with zero horizontal overflow. |
| **Keyboard Nav** | Mouse disconnected | User presses `Ctrl+K`, `Tab`, `Ctrl+I`, `Esc` | All controls reachable with visible focus rings; `Esc` closes only the topmost popup and restores focus to trigger. |
| **Autocomplete Guard** | `/` autocomplete popup is open | User presses `Enter` to select `/read` | Command inserts into composer; message is **not** prematurely sent. |
| **Backend Disconnect** | Live execution in `DOING` state | Backend connection drops | Spinners stop; `ErrorCard` shows connection-lost recovery CTA; UI does **not** fall back to `MOCK` or claim success. |
| **Cancellation** | Execution in `THINKING` or `DOING` state | User clicks Stop (`■`) | All animations stop immediately; neutral `Stopped by user` record appears. |
| **Duplicate Events** | Active `execution_id` | Backend emits duplicate step event | Existing card updates idempotently; no duplicate messages or cards created. |
| **DPI Scaling** | Windows display scaling at `150%` or `200%` | Application launches and resizes | Text, icons, and buttons scale crisply with zero clipped labels. |

---

## 6. Feature Readiness & Approval Contract

* **Readiness Gating:** Capabilities, slash commands, and Phase 2–10 placeholders carry `AVAILABLE`, `NEEDS_SETUP` (Amber CTA), or `COMING_LATER` (`50%` opacity, disabled).
* **Approval Card Contract:** Renders strictly from `ApprovalPresentationDTO` (`target_description`, `operation_description`, `reason`, `scope_description`, `consequences`, `allowed_decisions`). Never hardcodes choices unsupported by `Aegis`/`Archon`.

---

## 7. Execution State Machine, Interaction & Performance

### Execution State Machine and Animation Contract

The frontend renders actual backend execution states. `DIRECT` commands route `ROUTING -> DOING` without forcing a model-thinking animation.

#### Supported States & Distinct Outcomes
* **Active States:** `IDLE`, `SUBMITTING`, `ROUTING`, `THINKING` (model inference), `AWAITING_APPROVAL`, `DOING` (tool execution), `STREAMING` (response generation).
* **Terminal Outcomes (Explicitly Distinguished):**
  * `COMPLETED` — Execution finished cleanly; stop all animations; collapse `Execution details ▾`.
  * `CANCELLED` *(User Cancelled)* — User clicked Stop; stop animations immediately; show neutral `"Stopped by user"` record.
  * `CANCELLED` *(User Denied Approval)* — User declined `ApprovalCard`; stop animations; show `"Approval declined by user"` record.
  * `FAILED` *(Backend Policy/Execution Rejection)* — Backend rejected or tool failed; stop animations; show `ErrorCard` with plain-English reason (e.g., `"This folder hasn't been approved"`) and recovery CTA.
  * `FAILED` *(Backend Connection Lost)* — Service disconnected; stop animations; show `"Connection to local service lost"` with `Retry` / `Check Settings` CTA (never silent mock fallback).

#### Valid Transition Rules
* `IDLE -> SUBMITTING -> ROUTING | FAILED | CANCELLED`
* `ROUTING -> THINKING` (`RULE`/`CHAT`) | `DOING` (`DIRECT`) | `STREAMING` | `FAILED`
* `THINKING -> AWAITING_APPROVAL | DOING | STREAMING | FAILED | CANCELLED`
* `AWAITING_APPROVAL -> DOING` (approved) | `CANCELLED` (denied/cancelled) | `FAILED` (expired/failed auth)
* `DOING -> AWAITING_APPROVAL | DOING | STREAMING | COMPLETED | FAILED | CANCELLED`
* `STREAMING -> COMPLETED | FAILED | CANCELLED`

#### Animation Constraints & Visual Timings
* Originate strictly from authoritative backend events; reject/log invalid transitions; ignore stale/duplicate events; stop immediately on terminal states; support reduced-motion preferences; never block the GUI thread.
* **Timings:** Button state `120–160ms`; Sidebar collapse `160–200ms`; Inspector slide `180–220ms`; Composer expansion `120–180ms`; Message appearance `120–160ms`; Spinner rotation `900–1200ms`.

### Performance & Non-Functional Requirements (Low-RAM / CPU-Only Laptops)

1. All model calls and filesystem operations execute outside the Qt GUI thread.
2. All UI updates flow via Qt signals and slots.
3. Batch streaming token updates (`30–50ms`) instead of refreshing the entire chat per token.
4. Incremental message rendering—avoid unnecessary widget recreation.
5. Lazy-load large conversation histories and file trees.
6. Stop animations immediately on finish/cancel; avoid expensive blur and glassmorphism effects; respect Windows DPI scaling.

### Keyboard Interaction Contract

| Shortcut | Behavior |
| :--- | :--- |
| `Enter` | Send message (unless an autocomplete suggestion is currently selected) |
| `Shift + Enter` | Insert newline |
| `Ctrl + Enter` | Send when multiline editing mode requires it |
| `Escape` | Close active autocomplete / popup / topmost overlay and restore focus |
| `Ctrl + K` | Open global search |
| `Ctrl + N` | Start new conversation |
| `Ctrl + I` | Toggle contextual inspector |
| `Ctrl + L` | Focus composer |
| `Up / Down` | Navigate autocomplete results |
| `Tab / Shift + Tab` | Move through focusable controls |

### Accessibility & Error Recovery Contracts

* **Accessibility:** Accessible names/descriptions on all controls and icon-only buttons; visible high-contrast focus rings; color never sole status indicator; screen-reader announcements without flooding; text scaling without clipping; respects Windows DPI and reduced-motion settings.
* **Error & Recovery:** Every screen implements Empty, Loading, Offline model, Backend unavailable, Permission denied, Invalid input, Execution failure, Timeout, Cancellation, and Recovery states. Every error states what happened, why (if known), whether any action occurred, and what the user can do next—never fabricating success or duplicating non-idempotent retries.

---

## 8. Incremental Design Approval Gates (`U0`–`U8`)

Enforce strict linear dependency order:
`U0 (Audit & Mapping) -> U1 (Design System) -> U2 (Shell) -> U3 (Chat & Composer) -> U4 (Capabilities & Commands) -> U5 (Execution & Approvals) -> U6 (Secondary Screens) -> U7 (Responsive & Accessibility) -> U8 (Live Integration)`

| Stage | Required Output | Approval Requirement |
| :--- | :--- | :--- |
| **`U0`** | Repository audit, existing module mapping, adapter contracts | Architecture approved |
| **`U1`** | Design tokens, typography, icons, component library | Visual language approved |
| **`U2`** | Four-layer application shell | Main layout approved |
| **`U3`** | ChatGPT-style chat and adaptive composer | Chat approved |
| **`U4`** | Capability menu, slash commands, readiness states | Interaction approved |
| **`U5`** | Execution state machine, animations, approval cards | Workflow UX approved |
| **`U6`** | Home, Workspace, Capabilities, Automations, Activity, Artifacts, Settings | All screens approved |
| **`U7`** | Responsive design, keyboard, accessibility, error states | Usability approved |
| **`U8`** | Mock/live/unavailable integration and regression tests | Integration approved |

**Mandatory Stage Verification Loop:** At each stage, Antigravity implements **only** the approved stage, provides changed files, architectural decisions, screenshots of the running Windows app, test results, known limitations, and any spec deviations. You inspect the running app, compare against the mockup, verify tests, and approve before proceeding. **Never implement multiple unapproved stages in one massive change.**

---

## 9. Implementation Scope and Phase Boundaries

This specification governs the presentation architecture and UI/UX implementation; **it does not authorize implementation of future backend phases.**

* **Allowed during UI-First Development:** Design system, reusable Qt components, application shell, screen layouts, ViewModels, typed presentation contracts, mock/unavailable adapters, integration with existing `app/` services, keyboard/accessibility, and visual/interaction tests.
* **Not allowed without separate phase approval:** New execution backends, new filesystem permissions, new authorization mechanisms, new workflow engines, Phase 2 agent loop, Phase 3 write/delete, Phase 4 RAG, Phase 5 recipe execution, Phase 7 browser automation, Phase 8 MCP, or Phase 9 voice implementation.