from app.policy.risk import RiskLevel


POLICY_RULES = {

    "chat": {
        "allowed": True,
        "risk": RiskLevel.LOW,
        "confirmation": False,
    },

    "read_clipboard": {
        "allowed": True,
        "risk": RiskLevel.LOW,
        "confirmation": False,
    },

    "write_clipboard": {
        "allowed": True,
        "risk": RiskLevel.MEDIUM,
        "confirmation": True,
    },

    "open_browser": {
        "allowed": True,
        "risk": RiskLevel.LOW,
        "confirmation": False,
    },

    "open_url": {
        "allowed": True,
        "risk": RiskLevel.LOW,
        "confirmation": False,
    },

    "search_web": {
        "allowed": True,
        "risk": RiskLevel.LOW,
        "confirmation": False,
    },

    # Future browser capabilities — pre-registered with
    # appropriate risk levels for when they are implemented.
    "browser_download": {
        "allowed": True,
        "risk": RiskLevel.MEDIUM,
        "confirmation": True,
    },

    "browser_automation": {
        "allowed": False,
        "risk": RiskLevel.HIGH,
        "confirmation": True,
    },

    "open_application": {
        "allowed": True,
        "risk": RiskLevel.LOW,
        "confirmation": False,
    },

    "create_folder": {
        "allowed": True,
        "risk": RiskLevel.MEDIUM,
        "confirmation": False,
    },

    "read_file": {
        "allowed": True,
        "risk": RiskLevel.MEDIUM,
        "confirmation": False,
    },

    "list_directory": {
        "allowed": True,
        "risk": RiskLevel.MEDIUM,
        "confirmation": False,
    },

    "delete_file": {
        "allowed": True,
        "risk": RiskLevel.HIGH,
        "confirmation": True,
    },

    "delete_folder": {
        "allowed": True,
        "risk": RiskLevel.HIGH,
        "confirmation": True,
    },

    "shutdown": {
        "allowed": True,
        "risk": RiskLevel.CRITICAL,
        "confirmation": True,
    },

    "shutdown_system": {
        "allowed": True,
        "risk": RiskLevel.CRITICAL,
        "confirmation": True,
    },

    "python_version": {
        "allowed": True,
        "risk": RiskLevel.LOW,
        "confirmation": False,
    },

    "git_version": {
        "allowed": True,
        "risk": RiskLevel.LOW,
        "confirmation": False,
    },

    "whoami": {
        "allowed": True,
        "risk": RiskLevel.LOW,
        "confirmation": False,
    },

    "hostname": {
        "allowed": True,
        "risk": RiskLevel.LOW,
        "confirmation": False,
    },

    "system_info": {
        "allowed": True,
        "risk": RiskLevel.MEDIUM,
        "confirmation": False,
    },

    "where": {
        "allowed": True,
        "risk": RiskLevel.LOW,
        "confirmation": False,
    },

    "unsupported_operation": {
        "allowed": False,
        "risk": RiskLevel.HIGH,
        "confirmation": False,
    },
}


# ---------------------------------------------------------------------------
# Authorization binding: an intent may only be executed by its own tool(s).
# PolicyEngine denies any plan whose (intent, tool) pair is not listed here, and
# ToolExecutor re-checks the same table (defence in depth). Every key of
# POLICY_RULES must have an entry; a missing entry fails closed.
# ---------------------------------------------------------------------------
INTENT_TOOL_BINDING: dict[str, frozenset[str]] = {
    "chat": frozenset({"llm", "chat"}),
    "read_clipboard": frozenset({"clipboard"}),
    "write_clipboard": frozenset({"clipboard"}),
    "open_browser": frozenset({"browser"}),
    "open_url": frozenset({"browser"}),
    "search_web": frozenset({"browser"}),
    "browser_download": frozenset({"browser"}),
    "browser_automation": frozenset({"browser"}),
    "open_application": frozenset({"application"}),
    "create_folder": frozenset({"filesystem"}),
    "read_file": frozenset({"filesystem"}),
    "list_directory": frozenset({"filesystem"}),
    "delete_file": frozenset({"filesystem"}),
    "delete_folder": frozenset({"filesystem"}),
    "shutdown": frozenset({"system"}),
    "shutdown_system": frozenset({"system"}),
    "python_version": frozenset({"terminal"}),
    "git_version": frozenset({"terminal"}),
    "whoami": frozenset({"terminal"}),
    "hostname": frozenset({"terminal"}),
    "system_info": frozenset({"terminal"}),
    "where": frozenset({"terminal"}),
    "unsupported_operation": frozenset({"unknown"}),
}


def is_authorized_pair(intent: str, tool: str) -> bool:
    """Return True only if ``tool`` is the bound executor for ``intent``."""
    allowed = INTENT_TOOL_BINDING.get(intent)
    return allowed is not None and tool in allowed


# ---------------------------------------------------------------------------
# Implemented capabilities: the single source of truth for which operations a
# tool can actually perform in this version. POLICY_RULES describes the risk
# tier of an operation; an operation that is not implemented is refused by the
# PolicyEngine as UNSUPPORTED even if a risk tier is defined for it, so policy,
# tools and the Settings UI cannot advertise different capabilities.
# ---------------------------------------------------------------------------
FILESYSTEM_IMPLEMENTED_INTENTS: frozenset[str] = frozenset({"read_file", "list_directory"})

IMPLEMENTED_INTENTS: frozenset[str] = frozenset(
    {
        "chat",
        "read_clipboard",
        "write_clipboard",
        "open_url",
        "search_web",
        "open_application",
        "python_version",
        "git_version",
        "whoami",
        "hostname",
        "system_info",
        "where",
    }
) | FILESYSTEM_IMPLEMENTED_INTENTS

# Filesystem permission levels the sandbox/Settings may grant, and whether the
# filesystem tool can actually exercise them today.
SUPPORTED_FILESYSTEM_PERMISSIONS: dict[str, bool] = {"read": True, "write": False, "delete": False}


def is_implemented(intent: str) -> bool:
    """True if some tool can really execute ``intent`` in this version."""
    return intent in IMPLEMENTED_INTENTS

