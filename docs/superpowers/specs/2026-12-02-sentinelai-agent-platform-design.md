# SentinelAI Agent Platform — Design (Approach B)

Status: DRAFT for approval · Date: 2026-12-02 · Owner: Prem

## 1. Intent and why
A downloadable, private, local-first personal agent that takes over repetitive daily computer work. Users install it, connect their own local LLM, and register their own apps, folders and browser. It should feel like Claude Code for everyday tasks: chat (later voice), plan, act, observe, recover. It must not hallucinate capabilities, and it must stay fast on weak hardware.

Why now: the security core is strong, but the product feels hard-coded. Capabilities live in static Python tables, planning is regex, and the agent plans once without observing results.

## 2. Goals
- G1 Capabilities are data, not code: apps, folders, tools and MCP servers are registered through manifests and the GUI.
- G2 A plan-act-observe loop with schema-constrained LLM output, with the rule planner kept as an instant fast path.
- G3 Persistent personal memory: audit log, history, document RAG (explicitly indexed folders only), reusable recipes.
- G4 Habit detection: find repeated tasks from the persistent log and offer to automate them, only with user consent.
- G5 Core tasks work end to end: read/summarize/quiz/key points; write/edit/code/document; run apps; find files; basic-to-medium automation.
- G6 Works on CPU-only machines (floor: Asus Vivobook 15, CPU only) and scales up on GPU, via any Ollama or OpenAI-compatible endpoint.
- G7 A usable GUI: chat, projects workspace, registry management, trace and confirmation views.
- G8 Free and open source; no running cost per user.

## 3. Non-goals (for now)
- Fine-tuning or training models. "Adaptive learning" means memory plus recipes.
- Cloud sync, accounts, hosted services.
- Non-Windows platforms (kept possible, not targeted).
- Voice in the first releases (planned late).
- Unrestricted shell or arbitrary code execution.
- Running code the agent writes (write-only first; a sandboxed runner is a later phase, see section 11).
- Downloadable plugin code (v1 manifests are data only).

## 4. Anti-goals (failure even if it technically works)
- Any capability reachable without passing policy and sandbox.
- Learning or indexing user data without explicit permission.
- A model or plugin that can widen its own permissions.
- Unusable latency on the CPU floor for common commands.
- A model approving or extending its own confirmations.

## 5. Constraints
- Windows desktop, Python 3.11+, PySide6, Ollama today.
- Keep the 1,053 passing tests green at each step (Windows dev machine is the gate); migrate incrementally.
- Preserve invariants: Aegis (policy), Archon (sandbox), double (intent, tool) authorization, deny-by-default roots, inert planning, untrusted data isolation.
- Models are replaceable; the security boundary is not.

## 6. Approaches considered
- A. Finish the existing roadmap in order. Lowest risk, but static tables remain central, so hard-coding persists.
- B. Keep the security core; replace the middle with a manifest-driven registry and agent loop. Chosen by Prem.
- C. Rebuild on an agent framework (LangGraph or MCP-native). Fast start, but conflicts with the zero-trust model, adds CPU overhead, and discards existing work.

## 7. Design (Approach B)
**Capability registry.** Each capability ships a manifest (name, operations, parameter schemas, risk tier, confirmation rule, required permissions). `PolicyEngine`, `ToolExecutor` and the planner prompt read the registry instead of `POLICY_RULES` / `INTENT_TOOL_BINDING` / `IMPLEMENTED_INTENTS`. User-registered apps, folders and MCP servers become registry entries with user-approved scopes. Unknown capability or operation: denied.

**Agent loop.** Planner emits a schema-valid step; policy gates it; executor runs it; the observation returns to the planner; repeat with a step and time budget. `RulePlanner` handles clear commands without an LLM call. Invalid model output is rejected and retried within a budget, never executed.

**Model layer.** Provider interface (Ollama first, OpenAI-compatible next). First-run benchmark picks a profile (Lite, Standard, Power) controlling model choice, prompt size and loop budget; user can override.

**Persistence.** SQLite: audit log, execution history, memory, recipes, settings. Rotating logs; no plaintext prompt dumps by default.

**Memory and RAG.** Existing `ContextManager` stays for the live conversation. Retrieval is a new context source (`ContextSource.MEMORY`) over explicitly indexed folders, using local embeddings and `sqlite-vec`. All retrieved text passes the existing context policy and is marked untrusted.

**Recipes and habit miner.** A recipe is a named, parameterized workflow stored in SQLite and executed through the same gates. A miner scans the persistent log for repeated sequences and proposes recipes in the GUI; nothing is saved or scheduled without approval.

**Write operations.** `write_file`, `create_folder`, `delete` implemented inside Archon roots with confirmation, diff preview and undo/trash.

**GUI.** Chat, projects workspace (a folder with its own memory and recipes), registry manager (apps, folders, tools), live workflow view, clear confirmation banners, working Stop.

**Later:** Playwright browser automation, UI Automation for desktop apps, MCP client, voice (faster-whisper, Piper), packaging and release.

## 8. Proposed phase order (detail goes in the roadmap)
0. Stabilize: fix known GUI bugs, bind confirmations to a plan hash/nonce, correct requirements and README, retire obsolete `verification_tests`, persistent audit log.
1. Manifest-driven capability registry (migrating the clipboard tool first).
2. Provider interface, hardware profile, schema-constrained planner and agent loop.
3. Write operations with undo.
4. Persistence and RAG.
5. Recipes and habit miner.
6. GUI overhaul and projects workspace.
7. Browser and desktop-app automation.
8. MCP client.
9. Voice.
10. Packaging, signing, release.

## 9. Decisions
Made by Prem: Approach B; open source and free; works on CPU and GPU; core tasks and habit-detecting Personal RAG as listed.
My calls (to be checked): SQLite plus `sqlite-vec` for storage and vectors; Ollama embeddings; Playwright and pywinauto for automation; MIT or Apache-2.0 license; phase order above; Lite/Standard/Power profiles.

## 10. Left to the builder
Manifest file format and schema details, migration steps per phase, embedding model choice, chunking strategy, habit-mining algorithm, test plan per phase.

## 11. Calls made after builder review (my calls, accepted in conversation unless noted)
- **Confirmations in the loop.** Low-risk steps within registered scopes run without asking. Each medium-or-higher-risk step needs its own confirmation bound to that step's hash and a nonce. The model cannot extend an approval.
- **Untrusted content (taint rule).** After the agent has read untrusted content (file, clipboard, retrieved chunk), any later write, delete or app-launch step requires confirmation. The model may summarize such content freely.
- **Manifests are data only in v1.** Tools are a fixed set of shipped Python classes. Users add apps, folders and MCP servers by configuration. No downloaded plugin code.
- **CPU floor.** Target a 1–3B quantized model; clear commands bypass the LLM; the loop has a small step budget and retry cap; first plan step within roughly 10–15 s is a target to tune after measuring on the Vivobook.
- **Roadmap detail.** Task-level detail for phases 0–3, medium for 4–6, outline for 7–10.
- **Testing.** Windows developer machine is the gate; GUI phases add manual checks and a headless seam.
- **Running code the agent writes: NOT YET DECIDED by Prem.** Default assumed: write-only first; a sandboxed command runner is a later phase.
- **Timeline: NOT YET GIVEN by Prem.** Default assumed: self-paced, phases are independently shippable.