# SentinelAI End-to-End Roadmap

Spec: `docs/superpowers/specs/2026-12-02-sentinelai-agent-platform-design.md` (approved 2026-12-03).
Sizes are relative effort at a part-time student pace: S (a few sessions), M (1-2 weeks), L (3-4 weeks), XL (a month or more). They are estimates, not promises; re-estimate after each phase.
Status: Phase 0 DONE (tag `phase0-done`, 1088 tests). Phase 1 plan written: `2026-12-11-phase-1-capability-registry.md` (the project copy is canonical).

## Positioning (decided 2026-12-12)
SentinelAI is "the safest local agent for ordinary laptops", not "everything for everyone". Differentiators: security gates the model cannot bypass, works on CPU-only machines, private by default, learns your repeated tasks and proposes automations with consent. Every phase is judged against these four.

## Release milestones
- **v0.5 (after Phases 1-3):** capability registry, agent loop with provider layer, safe write operations with undo. Usable by you for daily file/read/write tasks.
- **v1.0 (after Phases 4-6):** adds Personal RAG, recipes + habit suggestions, and the GUI overhaul with onboarding and projects. This is the first version worth giving to other people.
- **v1.x (Phases 7-9):** browser/desktop automation, MCP client, voice. Each ships independently.
- **v1.0 release work (Phase 10)** can be done in parallel with Phase 6 once packaging basics exist.

## How to work (every phase)
1. Branch per task. `CLAUDE.md`/`GEMINI.md`/`AGENTS.md` in the repo root carry the rules.
2. Give the coding agent ONE task from the phase plan. Test first, code second.
3. You run the full suite on Windows. No green, no merge.
4. Commit, tag at the end of the phase (`phase0-done`, ...). Each phase must leave a working app.
5. Before starting a phase, write its task-level plan from the then-current code. The project copy of a plan is canonical; if an agent edits a plan locally, reconcile before continuing.

## Phase map

| # | Phase | Size | Depends on | Done when |
|---|---|---|---|---|
| 0 | Stabilize | M | - | DONE |
| 1 | Capability registry as single source of truth | M | 0 | Adding a tool = a capability provider, no edits to `rules.py`; derived tables equal the golden snapshot |
| 2 | Providers, profiles, agent loop, job queue | XL | 1 | Multi-step goal solved by plan-act-observe on a 1-3B model; invalid output never executes; long jobs run in the background |
| 3 | Write operations with undo | M | 1 | write/create/delete work inside approved roots, diff preview, trash + undo |
| 4 | Persistence and RAG | L | 0, 2 | Index a folder, ask questions with cited sources; nothing indexed without consent |
| 5 | Recipes and habit miner | L | 0, 2, 4 | "You did X 4 times, automate?" -> saved recipe runs through the same gates |
| 6 | GUI overhaul and projects | L | 1-3 | Onboarding wizard, registry manager, projects workspace, live workflow view |
| 7 | Browser and desktop automation | XL | 1, 2 | Playwright and UI Automation capabilities, each with scoped permissions |
| 8 | MCP client | M | 1, 2 | A registered MCP server's tools appear as capabilities under policy |
| 9 | Voice | M | 2, 6 | Push-to-talk in, spoken reply out, fully local |
| 10 | Package, sign, release | M | all | Installer, model setup helper, docs site, GitHub release |

## Phase 1 — Capability registry (see the dedicated plan)
Extend the existing `IntentCapability`/`CapabilityRegistry` (do not create a parallel registry); derive `POLICY_RULES`, `INTENT_TOOL_BINDING`, `IMPLEMENTED_INTENTS` from it; golden snapshot first. Borrowed ideas to apply during the plan: parse boolean flags strictly (never `bool("false")`), and expose approved apps/folders to the planner as bounded, deterministic prompt context. User JSON manifests move to Phase 8.

## Phase 2 — Providers, profiles, agent loop, job queue (task list)
1. `LLMProvider` protocol (`generate`, `generate_json(schema)`, `embed`, `health`) + `OllamaProvider` wrapping the existing `LLMClient`/`service.py`; `OpenAICompatProvider` second; optional opt-in Cloud assist provider (off by default; see spec decisions) with redaction, per-request consent and audit entries.
2. `HardwareProfile` (Lite/Standard/Power) from a first-run benchmark; budgets in `2026-12-10-cpu-performance-budgets.md` (prompts under ~400 tokens in Lite, stable prompt prefix, keep-alive, 1B router + optional larger model).
3. Schema-constrained step output (Ollama `format` JSON schema); `parse_step(raw, registry) -> PlanStep | StepError`; invalid output retried within a budget, never executed.
4. `AgentLoop.run(goal) -> LoopResult` with step/time/token budgets and cooperative cancel. **It uses `WorkflowExecutor` as its step runner** (policy check, confirmation, cancellation already live there); it does not build a second runner. Fixed multi-step plans for recipes keep using the DAG path.
5. Taint tracking: after untrusted content is read, later write/delete/launch steps force confirmation.
6. Per-step confirmation inside the loop using the Phase 0 nonce binding.
7. **Background job queue:** `JobQueue.submit(job) -> job_id`, status/progress/cancel, results delivered as artifacts; used for long summaries and indexing; GUI shows progress and an estimate.
8. Wire `PlannerOrchestrator`: rule fast path first (frozen: no new regex rules for new features), loop second.
9. Evaluation harness: build the golden task set from every capability's `ExampleCommand` plus 30 of your real weekly tasks; report success rate and latency per model/profile.

## Phase 3 — Write operations with undo (task list)
1. `write_file` with unified-diff preview in the confirmation text.
2. `create_folder` (inside approved roots only).
3. Trash/undo journal: moves go to `<root>/.sentinel_trash/<id>/` with a JSON journal; `undo(operation_id)`.
4. `delete_file`/`delete_folder` via trash; confirmation shows what will move.
5. GUI: diff and undo buttons in the trace; enable Write/Delete in Settings.
6. Archon tests: no write outside root, reparse-point and TOCTOU cases (pin handles where the OS allows).

## Phases 4-10 (outline; task-level plans written when you reach them)
- **4 Persistence and RAG:** SQLite store, `sqlite-vec`, Ollama embeddings, explicit "index this folder" consent, chunking, citations in answers, `ContextSource.MEMORY`, delete-my-data button, indexing as background jobs. Eval: retrieval hit-rate on your own notes.
- **5 Recipes and habit miner:** recipe format (name, parameters, steps as plans), run-through-gates, miner over the audit log (repeat sequences with similar parameters), suggestion list in the GUI, approve/dismiss/never-ask-again.
- **6 GUI:** onboarding wizard (pick model, test speed, add folders/apps), registry manager, projects workspace (folder + memory + recipes), live workflow view, error states. Mockups before building.
- **7 Automation:** Playwright with per-site allowlist and no credential access; UI Automation (pywinauto) limited to registered apps; screenshots only on request.
- **8 MCP client:** stdio servers registered by the user, tools imported as capabilities with user-set risk, all calls through policy and taint rules; user JSON manifests land here.
- **9 Voice:** `faster-whisper` (small, CPU) for input, Piper for output, push-to-talk first.
- **10 Release:** PyInstaller + Inno Setup, signing if possible, docs site (GitHub Pages), license, threat-model doc, contribution guide.

## Standing security backlog (schedule inside the phases above)
App launch integrity (hash re-check, tighter resolver: R0-005/006); terminal tool absolute paths (R0-031); filesystem TOCTOU (handle pinning); artifact admission and delimiter escaping (R0-007/008); role-separated prompts (R0-017); prompt-injection tests for files, clipboard and retrieved chunks; a threat-model document before v1.0.

## Open decisions (revisit at the named phase)
- Running code the agent writes: decide before Phase 3 ends (default: not yet).
- Cloud assist: opt-in provider in Phase 2 (pending your confirmation).
- License choice (MIT or Apache-2.0): before Phase 10.
- Timeline/deadline: tell me when known and I will cut scope.