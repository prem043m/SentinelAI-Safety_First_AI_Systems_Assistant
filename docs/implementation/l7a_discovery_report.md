# SentinelAI — L7a Discovery Report: Home, Activity & Settings Integration

**Status:** Discovery Updated with Owner Architectural Decisions — **Awaiting Explicit Approval** before Part B Implementation  
**Worktree:** `sentinelai_ui_ux_implementation`  
**Prerequisite Baseline:** L6 (`ExecutionLifecycleRecord`, `ExecutionCheckpointStore`, `RecoveryEngine`) + **Phase 1.5-D Task D1 (`ChatStore`)**

---

## 1. Approved Architectural Decisions (Owner-Mandated)

1. **ChatStore (Phase 1.5-D Acceptance Gap):**
   - The missing `ChatStore` is a **Phase 1.5-D** acceptance gap (`docs/superpowers/plans/2026-12-12-phase-1-5-interaction-layer.md`, Task D1), not an optional L7a feature.
   - Do **not** build a temporary or reduced `ChatStore` inside L7a.
   - Complete Phase 1.5-D Task D1 as a separate prerequisite: SQLite-backed `ChatStore` (`~/.sentinelai/chats.db`), multi-session support, message persistence/restoration, session naming & deletion, Recent Chats, and strict separation from semantic memory / RAG.
2. **Backend-Enforced Model Capability Classification:**
   - The TTS model selection defect is confirmed. GUI filtering alone is insufficient.
   - Capability classification must be enforced in the **backend** (`ModelMetadata`, `OllamaProviderAdapter`, `GeminiProviderAdapter`, `LLMClient.switch_provider()`, and verified before `ChatTool` / `LLMPlanner` execution).
   - Never silently substitute an incompatible model.
3. **Windows Credential Manager Integration:**
   - Include Windows Credential Manager (`advapi32.dll` `CredReadW` / `CredWriteW` / `CredDeleteW`) in L7a.
   - Migrate `.env` / environment-variable credentials safely while preserving `mask_secret()` and `redact_secrets()`. Never display, log, or screenshot existing credential values.
4. **Authoritative Execution & Audit Integration:**
   - Home and Activity must consume the **same** authoritative services:
     - Session executions: `AssistantController.history` (`ExecutionHistory` in `app/core/history.py`).
     - Persisted L6 lifecycle checkpoints: `ExecutionCheckpointStore` (`~/.sentinelai/executions.db` in `app/core/recovery.py`).
     - Persistent audit trail: `AuditStore` (`~/.sentinelai/audit.db` in `app/audit/store.py`).
   - Zero duplicate Home/Activity/Workspace history databases.

---

## 2. Phase 1.5-D Dependency & Gap Analysis

Inspection of `app/` and `docs/superpowers/plans/2026-12-12-phase-1-5-interaction-layer.md` (lines 154–166) confirms:

- **Specified in Phase 1.5-D (Task D1):**
  - `app/core/chat_store.py`: `ChatSession(id, title, created_at, updated_at)`, `ChatMessage(id, session_id, role, content, created_at, metadata_json)`, `ChatStore(db_path)` at `~/.sentinelai/chats.db` (separate from RAG), with `create_session()`, `list_sessions()`, `rename_session()`, `delete_session()`, `append_message()`, `get_messages()`, `clear_all()`.
  - Sidebar `+ New Chat` / `Recent Chats` + `GuiController` startup session restoration + `tests/test_chat_store.py` & `tests/test_gui_sessions.py`.
- **Current Repository State:**
  - `Select-String` across `app/` and file search for `*chat*/*session*/*store*` confirmed **none** of `app/core/chat_store.py`, `tests/test_chat_store.py`, or `tests/test_gui_sessions.py` exist in `sentinelai_ui_ux_implementation`.
- **Proposal:**
  - Implement Phase 1.5-D Task D1 cleanly as its own prerequisite step before wiring HomeView's *Recent Conversations* card to `ChatStore`.

---

## 3. Existing Architecture & Screen-to-Service Analysis

### 3.1 Home (`app/gui/screens/home_view.py`)

| UI Component | Existing Backend | Current Status | Required Change |
|---|---|---|---|
| System & Model card (`health_card`) | `GuiController.warm_up()` via `status_updated` | Shows `provider_name`, `model_name`, `classification`, `ollama_connected`; lacks live `AppState` and incomplete L6 task alert | Bind `GuiController.state_changed` + `get_incomplete_executions()` |
| Approved Workspaces (`workspace_card`) | `LiveWorkspaceAdapter.get_approved_roots()` | Shows root count | Keep backed by `LiveWorkspaceAdapter` |
| Capabilities (`cap_card`) | `LiveCapabilityAdapter.list_capabilities()` | Shows total registered count | Show available vs setup-required counts |
| Session Activity (`activity_card`) | `LiveActivityAdapter.list_executions()` / `ExecutionHistory` | Shows count only; no recent list or Activity navigation | Render recent `ExecutionRecord`s (task, status, timestamp, duration, summary) clickable → Activity details |
| Recent Conversations | **Phase 1.5-D `ChatStore` (missing)** | Missing prerequisite | Wire to `ChatStore.list_sessions()` once Phase 1.5-D Task D1 is completed |
| Suggested Actions | Real backend state (`RecoveryEngine`, `GuiController`, `ArchonAuthority`) | Missing | Derive suggestions strictly from real state (interrupted L6 task, unconfigured/offline provider, empty sandbox) |
| Quick Actions (`actions_card`) | `navigate_requested` → `ShellMainWindow.switch_view()` | Chat, Workspace, Capabilities, Settings | Add Activity navigation button |

### 3.2 Activity (`app/gui/widgets/activity_view.py`)

| UI Component | Existing Backend | Current Status | Required Change |
|---|---|---|---|
| Execution list | `GuiController.get_history_records()` (`ExecutionHistory`) + `ExecutionCheckpointStore` | Lists session `ExecutionRecord`s; does not merge persisted L6 `INTERRUPTED`/`RECOVERING` records | Correlate `ExecutionHistory` + `ExecutionCheckpointStore` via shared service helper (no duplicate DB) |
| Filtering & Search | `search_input`, `outcome_combo` | Filters `All/Succeeded/Failed/Denied/Cancelled` + text | Add `Rejected`/`Interrupted`/`Running`, execution-type (intent/tool), and date range filters |
| Execution Details panel | `ExecutionLifecycleRecord` + `AuditStore` | Only summary card exists; no step/trace/approval detail panel | Add detail view showing ID, request, status, timestamps, duration, L6 steps, redacted approval info, failure explanation, result, and `AuditStore` trace |
| Audit correlation & Redaction | `AuditStore` (`~/.sentinelai/audit.db`), `redact_secrets()` | `AuditStore` is not queried by `ActivityView` | Query `AuditStore` read-only by `request_id` and apply `redact_secrets()` + path sanitization |

### 3.3 Settings (`app/gui/widgets/settings_view.py`)

| UI Component | Existing Backend | Current Status | Required Change |
|---|---|---|---|
| Section layout | Single scroll area with flat cards | 5 flat cards | Organize into 6 sections: **General**, **Models & Providers**, **Appearance**, **Privacy & Security**, **Performance**, **Diagnostics** |
| General & Appearance | `QSettings("SentinelAI", "Desktop")` | Only `chat/execution_details_mode` (`Auto`/`Always`/`Never`) exists | Add General preferences & Appearance controls (supported theme/accent/density via `Theme`/`ColorTokens`) persisted in `QSettings` |
| Models & Providers | `ProviderRegistry`, `OllamaProviderAdapter`, `GeminiProviderAdapter`, `LLMClient` | `OllamaProviderAdapter.list_models()` unconditionally sets `supported_features=("generate", "stream")` on all models (allowing TTS/embedding models) | Backend-enforced capability classification & validation (Section 4) + GUI filtering |
| API Credentials | `app/config/env.py` (`.env` + `os.environ`) | No Windows Credential Manager integration | Integrate Windows Credential Manager (`app/config/credentials.py`) + masked UI + `.env` migration (Section 5) |
| Privacy & Security | `ArchonAuthority`, `PolicyEngine` | Shows sandbox roots + add/remove/clear + policy status | Preserve authoritative Archon/PolicyEngine; group under Privacy & Security |
| Performance & Diagnostics | `status_bar.py` RAM helper, `warm_up()`, logs dir | Only "Open Logs Folder" in Settings | Surface real RAM, CPU, active model/provider, app version, and provider connectivity |

---

## 4. Model Capability Classification Strategy (Backend-Enforced)

1. **Metadata Model (`app/llm/providers.py`):**
   - Extend `ModelMetadata` with `supports_text_generation: bool = True` (or `model_kind: str = "text_generation" | "tts" | "embedding" | "image" | "audio" | "unknown"` and `capabilities: tuple[str, ...] = ()`).
   - Add `is_text_generation_capable(meta: ModelMetadata) -> bool`.
2. **Ollama Classification (`app/llm/ollama_adapter.py`):**
   - Root cause: `list_models()` currently marks every `/api/tags` entry with `supported_features=("generate", "stream")`.
   - Fix:
     - Check `/api/show` (`capabilities` list when returned by Ollama, e.g. `"completion"` vs `"embedding"`).
     - Apply deterministic family/name classification excluding known non-text families/models: TTS (`tts`, `kokoro`, `piper`, `bark`, `xtts`, `orpheus`, `parler`), embeddings (`nomic-bert`, `bert`, `embed`, `embedding`, `bge`, `e5`), audio/ASR (`whisper`), and image-gen (`flux`, `sdxl`, `stable-diffusion`).
     - Models without verified text-generation capability get `supports_text_generation=False` (never silently treated as chat-capable).
3. **Gemini Classification (`app/llm/gemini_adapter.py`):**
   - Require `"generateContent"` in `supportedGenerationMethods` AND exclude non-chat/specialized modalities (`-tts`, `imagen`, `veo`, `embedding`, `aqa`).
4. **Backend Enforcement Points:**
   - `LLMClient.switch_provider()` (`app/llm/client.py`): validate `supports_text_generation` for the requested `(provider_id, model_id)` before switching; raise `LLMProviderError(ProviderErrorCategory.UNSUPPORTED_OPERATION, ...)` and preserve the previous working adapter. Never silently substitute another model.
   - `ChatTool` (`app/tools/chat/tool.py`) and `LLMPlanner` (`app/planner/llm_planner.py`): verify active adapter/model text-generation compatibility before invoking generation; fail closed with an actionable `UNSUPPORTED_OPERATION` error if incompatible.
   - `SettingsView`: filter `model_combo` to verified text-generation models only, while showing a clear count/note if non-text models were excluded.

---

## 5. Credential Migration Plan (`.env` → Windows Credential Manager)

1. **Storage Backend (`app/config/credentials.py`):**
   - Use Windows Credential Manager via `ctypes.windll.advapi32` (`CredReadW`, `CredWriteW`, `CredDeleteW`) with target prefix `SentinelAI/<provider_id>/<env_var>` (e.g., `SentinelAI/gemini/GEMINI_API_KEY`), requiring **zero new pip dependencies**.
   - Provide a clean backend abstraction (`CredentialStore`) so tests can inject an in-memory/mock store without touching real Windows Vault entries.
2. **Read Precedence & Migration (`app/config/env.py`):**
   - Precedence: `Windows Credential Manager` → `os.environ` / `.env`.
   - On startup or explicit user action ("Migrate from .env" / saving a key in Settings): if a credential exists in `.env`/`os.environ` and not yet in Windows Credential Manager, allow writing it to Credential Manager without ever printing, logging, or displaying the plaintext secret.
3. **UI & Logging Guarantees:**
   - `SettingsView` shows only configured status (`Configured in Windows Credential Manager` / `Configured in .env` / `Not configured`), never `mask_secret` with large prefixes or raw values, and provides masked `QLineEdit.Password` input for safe replacement + Delete action.
   - `redact_secrets()` strips any Credential Manager and `.env` secrets from all logs, traces, and error messages.

---

## 6. Dependency Map

```mermaid
flowchart LR
    H[HomeView] --> GC[GuiController]
    H --> CS[ChatStore - Phase 1.5-D Prereq]
    A[ActivityView] --> GC
    A --> L6[ExecutionCheckpointStore / RecoveryEngine]
    A --> AU[AuditStore]
    S[SettingsView] --> GC
    S --> QS[QSettings]
    S --> WCM[CredentialStore - Win Cred Manager]
    S --> PR[ProviderRegistry / Ollama / Gemini]
    GC --> AC[AssistantController]
    AC --> EH[ExecutionHistory]
    AC --> L6
    AC --> AU
    AC --> PE[PolicyEngine]
    AC --> TE[ToolExecutor]
    TE --> AR[ArchonAuthority]
    TE --> CT[ChatTool]
    CT --> LLM[LLMClient / Service]
    AC --> LP[LLMPlanner]
    LP --> LLM
```

---

## 7. Exact Proposed File Changes & Protected Files

### Protected Files (Do NOT Modify)
- `app/archon/*`, `app/tools/filesystem/sandbox.py`, `app/tools/filesystem/config.py`
- `app/policy/*`, `app/registry/builtins.py`, `app/tools/executor.py`

### Phase 1.5-D Prerequisite Files
- **New:** `app/core/chat_store.py`, `tests/test_chat_store.py`, `tests/test_gui_sessions.py`
- **Modified:** `app/gui/widgets/sidebar.py`, `app/gui/controllers/gui_controller.py`, `app/gui/shell/main_window.py`

### L7a Implementation Files
- **New:** `app/config/credentials.py`, `tests/test_l7a_home_activity_settings.py`
- **Modified:**
  - `app/llm/providers.py`, `app/llm/ollama_adapter.py`, `app/llm/gemini_adapter.py`, `app/llm/client.py`
  - `app/tools/chat/tool.py`, `app/planner/llm_planner.py` (fail-closed text-generation check)
  - `app/config/env.py`
  - `app/gui/controllers/gui_controller.py`
  - `app/gui/screens/home_view.py`, `app/gui/widgets/activity_view.py`, `app/gui/widgets/settings_view.py`, `app/gui/shell/main_window.py`

---

## 8. Test Strategy & Regression Risks

- **Test Strategy (`tests/test_l7a_home_activity_settings.py` + Phase 1.5-D tests):**
  - **Model Classification:** Verify TTS (`kokoro`, `piper`, `gemini-2.5-flash-preview-tts`), embedding (`nomic-embed-text`, `mxbai-embed-large`), and image-only models are excluded from text-generation selection and rejected by `LLMClient.switch_provider()`, `ChatTool`, and `LLMPlanner` without silent fallback.
  - **Credentials:** Verify Windows Credential Manager `read`/`write`/`delete` (mocked `advapi32` + isolated store), `.env` migration without secret exposure, masking, and `redact_secrets()`.
  - **Home & Activity:** Verify single authoritative `ExecutionHistory` + `ExecutionCheckpointStore` + `AuditStore` correlation, filtering (status, type, date, text), Home → Activity deep-link, suggested actions from real state, and `ChatStore` session restoration.
  - **Settings & Shared State:** Verify 6-section Settings, `QSettings` persistence, cross-screen provider/model updates, and full regression suite (`python -m pytest`).
- **Regression Risks:**
  1. Existing `test_llm_providers.py` / `test_gui.py` assertions on `OllamaProviderAdapter.list_models()` mocks — ensure mocks without `/api/show` classify standard LLM names (`llama3.2:1b`, `qwen2.5`, etc.) cleanly while rejecting known non-text families/names.
  2. Sandbox in tests (`~/.sentinelai/` read-only) — inject `tmp_path` DB paths in all new tests.
  3. Phase 1.5-D `ChatStore` must stay strictly decoupled from `AuditStore` and `ExecutionHistory`.
