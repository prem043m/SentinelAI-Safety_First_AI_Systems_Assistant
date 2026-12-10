# SentinelAI

SentinelAI is a local-first, security-oriented Windows desktop assistant.
It converts a natural-language request into a structured plan, checks that
plan against policy, and dispatches approved work to narrowly scoped tools.
The project is an early-stage prototype focused on making the execution
boundary explicit and testable.

## How it works

```text
User input
  -> AssistantController
  -> Planner
  -> Plan
  -> PolicyEngine
  -> ToolExecutor
  -> Tool
  -> Result
```

`AssistantController` coordinates the flow but does not perform operating
system actions itself. The active `RulePlanner` recognizes supported commands;
all other input becomes a chat request for the local Ollama model. The policy
engine evaluates the requested intent before the executor routes it to a tool.
Tools independently validate their inputs, providing a second security
boundary.

## Launching SentinelAI

### 1. Sentinel Command Center (Desktop GUI)
The primary user-facing interface is the native PySide6 desktop Command Center:

```powershell
python -m app.gui.main
```

Features:
- Real-time Sentinel Status: Local status, Ollama connection, Policy Engine active, Tool readiness, Workflow state.
- Dynamic Execution Control: Real cooperative STOP for streaming LLM responses and multi-step workflows.
- Collapsible Execution Trace & "Explain What Happened": Instant latency breakdown (Planning, Policy, Tool, LLM) and intent/risk transparency.
- Native Confirmation Lifecycle: In-line security approval cards for operations requiring confirmation (e.g. clipboard write).
- Artifact Repository: Rich artifact inspection cards with 1-click View and Copy.
- Activity Audit Log: Chronological execution traces with correlation IDs.

Keyboard shortcuts:
- `Enter`: Send message
- `Shift+Enter`: Newline in composer
- `Esc`: Stop active generation/workflow
- `Ctrl+L`: Focus composer input
- `Ctrl+K`: Clear session
- `Ctrl+,`: Open Settings
- `Ctrl+Shift+A`: Open Artifacts

### 2. Engineering / Debugging CLI
The existing terminal CLI remains fully intact for direct engineering diagnostics:

```powershell
python -m app.launcher.main
```

The active application supports these request paths:

| Request type | Example | Current behavior |
| --- | --- | --- |
| Launch an allowed app | `open calculator` | Launches Calculator, Notepad, Google Chrome, or Visual Studio Code using `subprocess.Popen(..., shell=False)`. |
| Chat | `What is a vector database?` | Sends the message to a locally running Ollama server. |
| Open URL / search | `open https://example.com`, `search for Python` | Validates the URL or search query via `URLValidator` and opens it in the default browser via `webbrowser.open()`. |
| Read file / list directory | `read notes.txt` | Validates paths through the Archon sandbox (`ArchonAuthority` / `PathValidator`) and safely reads UTF-8 text files or lists directory contents. |

### Security controls

- Application launches are restricted to approved entries in the application registry.
- Process creation always uses `shell=False`.
- Unknown or unimplemented intents are denied by the policy engine, and `ToolExecutor` re-checks `(intent, tool)` bindings before execution.
- Filesystem paths are canonicalized and denied by default until roots are explicitly approved in `~/.sentinelai/sandbox.json` via Settings.
- Filesystem validation blocks traversal, protected directory names, credential/secret files, escaping Windows reparse points, and unpermitted operations.
- Text-file reads are limited to 10 MB and reject non-UTF-8 files.

## Project structure

```text
app/
  launcher/       CLI entry point
  controller/     Request orchestration
  planner/        Rule-based and in-progress LLM planning
  policy/         Intent/risk rules and policy decisions
  tools/          Application, browser, and filesystem tools
  llm/            Ollama client abstraction
  evaluation/     Planner comparison and JSONL observation utilities
  context/        Session-only conversation and tool-result context
  models/         Plan, policy, and result data models
tests/            pytest suite
docs/             Design notes and roadmap
```

## Setup

Requirements: Windows, Python 3.11 or newer, and Ollama for chat support.

```powershell
git clone <repository-url>
cd SentinelAi
python -m venv .Senv
.\.Senv\Scripts\Activate.ps1
pip install -r requirements.txt
```

For chat, install and run Ollama, pull the configured model, and launch the PySide6 GUI (main entry point) or diagnostic CLI:

```powershell
ollama pull llama3.2:1b
ollama serve
python -m app.gui.main
```

The default endpoint, model, and timeout are configured in
`app/config/settings.py` (`http://localhost:11434`, `llama3.2:1b`, and 120
seconds).

Type `exit` to leave the CLI (`python -m app.launcher.main`).

## Development and tests

```powershell
.\.Senv\Scripts\python.exe -m pytest tests -q
```

Run headless GUI tests on Windows or CI with `QT_QPA_PLATFORM=offscreen`.

## Session context

Phase 8 adds a session-only Context Engine. It records bounded, policy-filtered
user messages, assistant replies, and successful tool summaries so a follow-up
chat request can refer to work performed earlier in the same process. It does
not persist data or learn automatically. See [Context Engine](docs/context_engine.md)
for architecture, safety controls, and extension points.

## Work in progress and limitations

- The PySide6 Command Center GUI (`python -m app.gui.main`) is the main user entry point, alongside the engineering CLI (`python -m app.launcher.main`).
- `BrowserTool` opens validated URLs and search queries in the real system browser via `webbrowser.open()`.
- The production controller currently constructs `Planner()` with `RulePlanner`; `LLMPlanner` and `PlannerOrchestrator` multi-strategy routing exist in `app/planner/` but are not yet wired into runtime execution.
- `app/evaluation` contains offline benchmark and JSONL-backed comparison utilities between rule and LLM plans, not invoked by the runtime controller.
- Filesystem write/delete operations (`create_folder`, `delete_file`, `delete_folder`) and `shutdown*` remain unimplemented and are refused by `PolicyEngine` until later milestones.

## Documentation

The `docs/` directory describes the architecture, planner, policy engine,
tool framework, filesystem security model, testing approach, and roadmap.
Some documents describe planned milestones, so prefer this README and the
source code for the current runtime state.
