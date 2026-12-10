# SentinelAI End-to-End Roadmap

Spec: `docs/superpowers/specs/2026-12-02-sentinelai-agent-platform-design.md` (approved 2026-12-03).
Sizes are relative effort at a part-time student pace: S (a few sessions), M (1-2 weeks), L (3-4 weeks), XL (a month or more). They are estimates, not promises; re-estimate after Phase 0.

## How to work (every phase)
1. Branch per task. Copy `CLAUDE.md` to the repo root (and as `AGENTS.md`).
2. Give the coding agent ONE task from the phase plan. Test first, code second.
3. You run the full suite on Windows. No green, no merge.
4. Commit, tag at the end of the phase (`phase0-done`, ...). Each phase must leave a working app.
5. Before starting a phase, write its task-level plan (ask me; I read the then-current code). Phase 0 is already written.

## Day-one checklist (before Phase 0 Task 1)
- [ ] `git init`/commit current code; create branch `phase0`.
- [ ] Run the suite; confirm 1053 passed (this is your baseline).
- [ ] Put `CLAUDE.md` + the spec + the plans in the repo (`docs/superpowers/...`).
- [ ] Measure your CPU speed: `ollama run llama3.2:1b "write 5 lines about cats" --verbose` and note `eval rate` (tokens/s). Repeat with a 3B model. These two numbers set the Lite profile in Phase 2.

## Phase map

| # | Phase | Size | Depends on | Done when |
|---|---|---|---|---|
| 0 | Stabilize | M | - | See `2026-12-03-phase-0-stabilize.md`; 10 tasks green; `phase0-done` tag |
| 1 | Manifest-driven capability registry | L | 0 | Adding a tool/app = a manifest, no edits to `rules.py`; derived tables equal the old ones |
| 2 | Providers, profiles, agent loop | XL | 1 | Multi-step goal solved by plan-act-observe on a 1-3B model; invalid output never executes |
| 3 | Write operations with undo | M | 1 | write/create/delete work inside approved roots, diff preview, trash + undo |
| 4 | Persistence and RAG | L | 0, 2 | Index a folder, ask questions with cited sources; nothing indexed without consent |
| 5 | Recipes and habit miner | L | 0, 2, 4 | "You did X 4 times, automate?" -> saved recipe runs through the same gates |
| 6 | GUI overhaul and projects | L | 1-3 | Registry manager, projects workspace, live workflow view, onboarding wizard |
| 7 | Browser and desktop automation | XL | 1, 2 | Playwright and UI Automation capabilities, each with scoped permissions |
| 8 | MCP client | M | 1, 2 | A registered MCP server's tools appear as capabilities under policy |
| 9 | Voice | M | 2, 6 | Push-to-talk in, spoken reply out, fully local |
| 10 | Package, sign, release | M | all | Installer, auto-model setup, docs site, GitHub release |

Order tip: 0 -> 1 -> 2 gives the biggest jump. Do 3 before 4 so the agent can already do useful work while RAG is built. Phases 6-10 can swap order by what you value.

## Phase 1 — Manifest-driven capability registry (task list)
Migration rule: never delete the old tables until a golden test proves the derived ones are identical.
1. **Golden snapshot test** (`tests/test_registry_golden.py`): freeze current `POLICY_RULES`, `INTENT_TOOL_BINDING`, `IMPLEMENTED_INTENTS` as literals.
2. **Manifest models** (`app/registry/manifest.py`): `OperationSpec(intent, risk, confirmation, allowed, implemented, params_schema)`, `CapabilityManifest(name, tool, operations, source)`; JSON load/validate; unknown fields rejected.
3. **Built-in manifests** (one per tool, from the existing `app/tools/*/capability.py` providers): chat, clipboard, filesystem, application, browser, terminal, system.
4. **`ManifestRegistry`** (`app/registry/store.py`): loads built-ins + user JSON in `~/.sentinelai/capabilities/`; `operation(intent)`, `tools_for(intent)`, `is_implemented(intent)`; unknown -> denied. Derived tables must equal the golden snapshot.
5. **PolicyEngine and ToolExecutor read the registry** (injected, default built-ins). `rules.py` functions become thin wrappers; delete constants only after the golden test passes through the wrappers.
6. **Unify with the planner's `CapabilityRegistry`/`CapabilityLoader`** so the planner prompt and the policy read one source.
7. **User-registered apps and folders become manifest entries** with user-approved scopes (replaces hard-coded app seeds; `ApplicationDatabase` stays the store).
Security tests per task: user manifest cannot raise its own risk below the built-in floor; cannot rebind an existing intent to a new tool; malformed manifest is quarantined, never partially loaded.

## Phase 2 — Providers, profiles, agent loop (task list)
1. `LLMProvider` protocol (`generate`, `generate_json(schema)`, `embed`, `health`) + `OllamaProvider` wrapping `LLMClient`; `OpenAICompatProvider` second.
2. `HardwareProfile` (Lite/Standard/Power) from a first-run benchmark (tokens/s, RAM); user override; stored in settings.
3. Schema-constrained step output: Ollama `format` JSON schema; `parse_step(raw, registry) -> PlanStep | StepError`; invalid output retried within budget, never executed.
4. `AgentLoop.run(goal) -> LoopResult` with step/time/token budgets and cooperative cancel; observation fed back through `ContextManager`.
5. Taint tracking: after untrusted content is read, later write/delete/launch steps force confirmation (spec section 11).
6. Per-step confirmation inside the loop using Phase 0 nonce binding.
7. Wire `PlannerOrchestrator`: rule fast path first, loop second; keep `RulePlanner` as guaranteed fallback.
8. Evaluation harness: 30 golden tasks (from your real weekly tasks), measure success rate and latency per profile using the existing `app/evaluation` module.

## Phase 3 — Write operations with undo (task list)
1. `write_file` with unified-diff preview in the confirmation text.
2. `create_folder` (inside approved roots only).
3. Trash/undo journal: moves go to `<root>/.sentinel_trash/<id>/` with a JSON journal; `undo(operation_id)`.
4. `delete_file`/`delete_folder` via trash; confirmation shows what will move.
5. GUI: diff and undo buttons in the trace; enable Write/Delete in Settings.
6. Archon tests: no write outside root, reparse-point and TOCTOU cases (pin handles where the OS allows).

## Phases 4-10 (outline; task-level plans written when you reach them)
- **4 Persistence and RAG:** SQLite store, `sqlite-vec`, Ollama embeddings, explicit "index this folder" consent, chunking, citations in answers, `ContextSource.MEMORY`, delete-my-data button. Eval: retrieval hit-rate on your own notes.
- **5 Recipes and habit miner:** recipe format (name, parameters, steps as plans), run-through-gates, miner over the audit log (repeat sequences with similar parameters), suggestion list in the GUI, approve/dismiss/never-ask-again.
- **6 GUI:** onboarding wizard (pick model, test speed, add folders/apps), registry manager, projects workspace (folder + memory + recipes), live workflow view, accessible themes, error states. Visual companion mockups before building.
- **7 Automation:** Playwright with per-site allowlist and no credential access; UI Automation (pywinauto) limited to registered apps; screenshots only on request.
- **8 MCP client:** stdio servers registered by the user, tools imported as manifests with user-set risk, all calls through policy and taint rules.
- **9 Voice:** `faster-whisper` (small, CPU) for input, Piper for output, push-to-talk first, wake word last.
- **10 Release:** PyInstaller + Inno Setup, signed if possible, model setup helper, docs site (GitHub Pages), license, contribution guide, threat-model doc.

## Open decisions (revisit at the named phase)
- Running code the agent writes: decide before Phase 3 ends (default: not yet).
- License choice (MIT or Apache-2.0): before Phase 10.
- Timeline/deadline: tell me when known and I will cut scope.
