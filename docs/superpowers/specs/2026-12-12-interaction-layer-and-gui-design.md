# Interaction Layer and GUI Redesign — Design Addendum

Status: DRAFT for approval · Date: 2026-12-12 · Extends `2026-12-02-sentinelai-agent-platform-design.md`

## 1. Intent
Anyone should be able to use SentinelAI without learning it: pick what they want from a menu, type a short command, or just describe the task. All three paths use the same capability registry, policy, sandbox and executor. The GUI must feel like a product for ordinary users, not an engineering console.

## 2. Findings from the GUI review (video of v1.0 + Phase 0, 2026-12-12)
- Settings is read-only text (endpoint, model, timeout, "Policy Rule Version", "Authorization Spine", context budgets). Nothing can be changed except approved folders.
- One chat session; no session list, no history across restarts, no projects.
- Sidebar and top bar use text glyphs instead of real icons; five status pills use internal jargon.
- Message cards are very tall with large empty areas; replies are plain text (no markdown, code or file cards).
- Confirmation banner now shows target and consequence (Phase 0 fix works) but the button reads "Approve_Continue" (Qt treats `&` as a mnemonic) and the banner stays after approval.
- Workflow view shows only the last step ("step-2") and a red Stop button while idle.
- "Read README.md and tell me what it contains." was refused as Unsupported while "read Rough-ML.md" worked: rule planner brittleness.
- A model answer leaked an internal artifact id ("ART-001").
- Chat replies took 21-77 s on the CPU (activity log); no clear progress or time estimate was visible in the sampled frames.

## 3. Design decisions
**D1. One capability system, three interaction paths, one security boundary.**
- `+` capability menu: generated from the registry; shows only what is registered and available; empty groups explain how to add (e.g. register an app).
- `/` commands: deterministic dispatch with no LLM planning call (`/ls`, `/read`, `/find`, `/info`, `/create`, `/edit`, `/delete` (to trash), `/app`, `/summarize`, `/quiz`, `/help`). Slash commands bypass planning, never policy, sandbox or confirmation. `/summarize` and `/quiz` still call a model for the content.
- Natural language: rule fast path, then agent loop (Phase 2).
- Mode chip on each request: DIRECT, RULE or AGENT, plus an estimated wait for model calls.

**D2. Command metadata lives on the capability.** `IntentCapability` gains optional `slash_name`, `ui_group`, `ui_label`, `ui_aliases`. There is no parallel command registry.

**D3. Workspace is not the security boundary.** The active workspace sets default paths, suggestions and (later) memory/recipes. Archon's approved roots still decide access. Switching workspace never grants permissions.

**D4. Settings are for people.** Pages: General, Models (pick, test speed), Folders & Apps (add, toggle read/write/delete, register apps), Privacy & Security (plain-language permissions, audit log viewer), Automations (Phase 5). Engineering diagnostics move under Advanced.

**D5. Chat is a product surface.** Multiple persisted sessions, markdown rendering, file and action cards ("Read README.md", with Undo when available), progress with time estimate, working Stop, empty state with suggestions derived from capabilities.

**D6. Stack.** Stay on PySide6 (low RAM, single install, fits the CPU-first goal). Use a real icon set and a small design-token module (colors, spacing, type scale). Do not add a web engine for the chat view now.

## 4. Roadmap placement
- Phase 1 plan: add the four metadata fields to `IntentCapability` (Task 2).
- **New Phase 1.5 "Interaction layer MVP"** (size M, after Phase 1): GUI quick fixes; command parser and deterministic dispatcher; `+` menu and `/` autocomplete from the registry; persisted chat sessions; Settings restructure with editable model and folder/app management. This gives immediate reliability on the CPU (no model needed for common tasks).
- Phase 2: agent loop plugs in as the third path.
- Phase 6: projects workspace, onboarding wizard, visual polish, accessibility.

## 5. Quick fixes (first tasks of Phase 1.5, each with a test)
1. Button text "Approve && Continue" (or disable mnemonics) so the label renders correctly.
2. Message card height computed from the document at the card's real width; no empty space.
3. After approval, collapse the banner into a one-line "Approved" record.
4. Workflow view lists every step (including earlier completed ones); Stop enabled only while running.
5. Keep internal artifact ids out of model-visible text; resolve references in code.
6. Add regression cases for "Read X and tell me what it contains" and similar phrasings.
7. Replace text glyphs with a real icon set; simplify the top bar to model chip + status dot.

## 6. Non-goals
Theming marketplace, web-based UI, mobile, voice UI (Phase 9).

## 7. Open question for the owner
Approve adding Phase 1.5 before Phase 2? (Recommended: yes.)