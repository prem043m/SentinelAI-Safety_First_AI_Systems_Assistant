from typing import Any

from app.config.env import (
    get_active_model_name,
    get_active_provider_id,
    get_ollama_base_url,
    load_environment,
)

load_environment()

ACTIVE_PROVIDER = get_active_provider_id()
OLLAMA_URL = get_ollama_base_url()
MODEL_NAME = get_active_model_name()
REQUEST_TIMEOUT = 120

# Safe Default Context-Budget Settings
MAX_HISTORY_MESSAGES = 4
MAX_TOOL_OUTPUTS = 2
MAX_ARTIFACTS_INJECTED = 1
MAX_ARTIFACT_CHARS = 6000
MAX_TOTAL_CONTEXT_CHARS = 10000
MAX_CONTENT_CHARACTERS = 6000
MAX_TOTAL_CONTEXT_CHARACTERS = 10000

# Terminal limits
TERMINAL_COMMAND_TIMEOUT_SECONDS = 5
TERMINAL_MAX_OUTPUT_CHARACTERS = 5000

# Workflow limits
MAX_WORKFLOW_STEPS = 5

# Model Context Profiles (Model-Agnostic Configuration)
MODEL_CONTEXT_PROFILES: dict[str, dict[str, Any]] = {
    "llama3.2:1b": {
        "max_history_messages": 4,
        "max_tool_outputs": 2,
        "max_artifacts_injected": 1,
        "max_artifact_chars": 6000,
        "max_total_context_chars": 10000,
    },
    "default": {
        "max_history_messages": 4,
        "max_tool_outputs": 2,
        "max_artifacts_injected": 1,
        "max_artifact_chars": 6000,
        "max_total_context_chars": 10000,
    },
}


def get_context_budget(model_name: str | None = None) -> dict[str, Any]:
    """Retrieve the context budget profile for a given model or active MODEL_NAME.

    Args:
        model_name: Optional name of the target LLM. Defaults to MODEL_NAME.

    Returns:
        A dictionary containing budget limits: max_history_messages, max_artifact_chars, etc.
    """
    target = model_name or MODEL_NAME
    return MODEL_CONTEXT_PROFILES.get(target, MODEL_CONTEXT_PROFILES["default"])