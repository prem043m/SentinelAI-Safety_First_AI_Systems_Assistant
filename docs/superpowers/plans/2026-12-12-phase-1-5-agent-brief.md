# Phase 1.5 — Interaction Layer MVP: Brief for the Coding Agent

Status: waiting for owner approval. Do not write product code until the owner says "approved".
Read first: `CLAUDE.md`/`GEMINI.md`, `docs/superpowers/specs/2026-12-12-interaction-layer-and-gui-design.md` (the addendum), and the mockup `docs/design/interaction-mockup-v1.png` (the owner saves it there). Phase 1 is complete (`phase1-done`, 1120 tests): build on the existing `ManifestRegistry` in `app/registry/`. Do not create another registry.

## Goal
One capability system, three ways to use it, one security boundary:
- `+` menu and `/` commands run deterministically (no LLM planning call).
- Natural language goes to the existing planner (the Phase 2 agent loop plugs in later).
- All three end in the same pipeline: Policy (Aegis) -> Sandbox (Archon) -> WorkflowExecutor/ToolExecutor. UI or command metadata never decides permissions.

## Amendments to the addendum (these override it)
1. **Writes do not exist until Phase 3.** `/create`, `/edit`, `/delete` and "Write" must appear as UNAVAILABLE ("coming with safe write support"), not usable. The mockup shows Write as approved; the real UI must reflect the real state.
2. **Command metadata lives on the registry's own types** (`OperationSpec`/`CapabilityManifest`), not `IntentCapability`: add optional `slash_name`, `ui_group`, `ui_label`, `ui_aliases`. Registry load fails on duplicate `slash_name` or alias collisions.
3. **Rename `/remove`** (mockup: "Remove from workspace") to `/workspace remove` so it cannot be confused with delete.
4. **No hard-coded "Run a command" chip.** Terminal is diagnostics-only. Quick-action chips come from the capability catalog (e.g. "Check system info").
5. **Estimates are never invented.** Show elapsed time and step n of m; show "~Ns remaining" only when measured history for that task and model exists.
6. **Attach files:** a file chosen through the OS file dialog is a one-time, read-only grant (size-capped, treated as an untrusted artifact, never added to approved roots). Needs an ephemeral single-file grant in Archon. Owner decision pending: approve this, or require the folder to be approved first.
7. Phase 1.5 is size L, not M. Four deliverables, each tagged when done.

## Deliverables
**1.5-A GUI reliability (first).** Tests for each: "Approve && Continue" renders correctly; message cards sized from the document at real width; banner collapses to a one-line "Approved" record after approval; workflow view lists all steps and Stop is enabled only while running; internal ids (`ART-001`) never appear in model-visible text (keep ids internal, resolve references in code); parameterized regression tests for read phrasings ("Read X and tell me what it contains", punctuation, relative paths, quoted names); real icon set (e.g. Lucide, check license) replaces text glyphs; top bar reduced to model chip + status dot. Also add a consistency test between `app/registry/builtins.py` and any remaining `capability.py` providers, or remove the duplicates.

**1.5-B Interaction infrastructure** (`app/interaction/`):
- `CommandParser.parse(text, registry) -> ParsedCommand | ParseError` with typed argument schemas (quotes, spaces in names, optional flags, missing/invalid args, path traversal attempts).
- `CapabilityResolver.resolve(parsed, context) -> Plan` using the registry; refuses unavailable capabilities.
- `InteractionRouter.route(text) -> RoutedRequest(mode)` with mode `DIRECT` (slash), `RULE`/`CHAT` (natural language via current planner). The router never executes tools.
- Commands in 1.5: `/ls`, `/read`, `/find`, `/info`, `/app`, `/help`, `/summarize`, `/quiz` (resolve and read deterministically, then call the model for content), and session commands `/recent`, `/reset` (GUI-level, no tool).
- New read-only capabilities `search_files` and `file_info` (use the existing `FileInfo` model), implemented through Archon with caps (result limit, depth limit, no symlink following).
- Security tests: direct commands cannot bypass Aegis or Archon; unauthorized roots stay inaccessible; traversal rejected.

**1.5-C Capability-driven interface:**
- `CapabilityCatalog.build(registry, authority, application_registry) -> list[MenuGroup]` with item states AVAILABLE, NOT_CONFIGURED (needs setup, e.g. no app registered), UNAVAILABLE (with reason). Disabled items cannot be activated from menu or autocomplete.
- `+` menu, `/` autocomplete, mode chip (DIRECT/RULE/CHAT), welcome empty state, quick-action chips, workspace panel.
- Workspace model: `Workspace(name, path)`, `WorkspaceContext(active_workspace, current_dir)`, stored locally. Three separate concepts: approved roots (Archon), active workspace, current directory. Switching workspace never changes roots; if the workspace is outside approved roots show "Access: Not approved" with an "Approve folder" action.
- Bounded, deterministic workspace context for the planner prompt (name, current dir, approved scopes, relevant apps); never dump the registry or file listings.

**1.5-D Product usability:**
- `ChatStore` (SQLite, separate from any future RAG): sessions, messages, rename, delete (real deletion), restore on start; sidebar "New Chat" and "Recent Chats".
- Settings pages: General, Models (editable endpoint and model, Test connection, speed test), Folders & Apps (add/remove roots, per-permission toggles with write/delete disabled until implemented, register applications), Privacy & Security (plain-language permissions, friendly audit-log viewer, delete chat history), Advanced (the current diagnostics).
- Progress card (step n of m, elapsed, Stop). No GUI thread blocking; errors shown in plain language with recovery hints.

## Test requirements (every deliverable)
Phase 0 and Phase 1 suites stay green; parser tests (aliases, duplicates, quoted paths, traversal); direct commands obey confirmation policy; workspace switch cannot expand permissions; Stop works while executing; sessions restore after restart; disabled capabilities cannot be activated; full Windows suite before each tag (`phase1.5-A-done` ... `phase1.5-D-done`).

## Process for the agent
1. Read the documents above and inspect the code.
2. Write `docs/superpowers/plans/<date>-phase-1-5-interaction-layer.md` in the writing-plans format (exact files, signatures, failing test first, one commit per task).
3. STOP and give the plan to the owner for review. Do not code yet.
4. After approval, execute deliverable by deliverable. One task at a time; report test results after each.