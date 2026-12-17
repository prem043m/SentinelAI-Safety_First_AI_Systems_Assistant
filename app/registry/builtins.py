"""Built-in capability manifests for all SentinelAI tool domains."""

from __future__ import annotations

from app.policy.risk import RiskLevel
from app.registry.manifest import CapabilityManifest, ManifestSource, OperationSpec


def build_builtin_manifests() -> tuple[CapabilityManifest, ...]:
    """Build the authoritative built-in capability manifests across all 8 domains."""
    chat_manifest = CapabilityManifest(
        name="chat",
        tool="llm",
        source=ManifestSource.BUILTIN,
        description="Handles general conversational LLM requests.",
        operations=(
            OperationSpec(
                intent="chat",
                risk=RiskLevel.LOW,
                confirmation=False,
                allowed=True,
                implemented=True,
                extra_tools=("chat",),
                description="Handles general chat and conversation",
                params_schema={
                    "prompt": {"type": "string", "required": True},
                },
            ),
        ),
    )

    clipboard_manifest = CapabilityManifest(
        name="clipboard",
        tool="clipboard",
        source=ManifestSource.BUILTIN,
        description="Reads and writes plain text to the Windows clipboard.",
        operations=(
            OperationSpec(
                intent="read_clipboard",
                risk=RiskLevel.LOW,
                confirmation=False,
                allowed=True,
                implemented=True,
                description="Reads the current text content of the Windows clipboard",
                params_schema={},
                slash_name="clip",
                ui_group="Clipboard",
                ui_label="Read Clipboard",
            ),
            OperationSpec(
                intent="write_clipboard",
                risk=RiskLevel.MEDIUM,
                confirmation=True,
                allowed=True,
                implemented=True,
                description="Writes plain text to the Windows clipboard",
                params_schema={
                    "text": {"type": "string", "required": True},
                },
                slash_name="copy",
                ui_group="Clipboard",
                ui_label="Copy to Clipboard",
            ),
        ),
    )

    filesystem_manifest = CapabilityManifest(
        name="filesystem",
        tool="filesystem",
        source=ManifestSource.BUILTIN,
        description="Reads files and lists directories inside Archon-approved roots.",
        operations=(
            OperationSpec(
                intent="read_file",
                risk=RiskLevel.MEDIUM,
                confirmation=False,
                allowed=True,
                implemented=True,
                description="Reads UTF-8 text files safely",
                params_schema={
                    "path": {"type": "path", "required": True},
                },
                slash_name="read",
                ui_group="Files",
                ui_label="Read File",
                ui_aliases=("cat", "view"),
            ),
            OperationSpec(
                intent="list_directory",
                risk=RiskLevel.MEDIUM,
                confirmation=False,
                allowed=True,
                implemented=True,
                description="Lists contents of a directory",
                params_schema={
                    "path": {"type": "path", "required": True},
                },
                slash_name="ls",
                ui_group="Files",
                ui_label="List Folder",
                ui_aliases=("dir", "list"),
            ),
            OperationSpec(
                intent="search_files",
                risk=RiskLevel.LOW,
                confirmation=False,
                allowed=True,
                implemented=True,
                description="Searches for files within an approved root with depth and result caps.",
                params_schema={
                    "path": {"type": "path", "required": True},
                    "pattern": {"type": "string", "required": True},
                    "max_depth": {"type": "integer", "required": False},
                    "max_results": {"type": "integer", "required": False},
                },
                slash_name="find",
                ui_group="Files",
                ui_label="Find Files",
                ui_aliases=("search",),
            ),
            OperationSpec(
                intent="file_info",
                risk=RiskLevel.LOW,
                confirmation=False,
                allowed=True,
                implemented=True,
                description="Inspects file or directory metadata inside an approved root.",
                params_schema={
                    "path": {"type": "path", "required": True},
                },
                slash_name="info",
                ui_group="Files",
                ui_label="File Info",
                ui_aliases=("stat",),
            ),
            OperationSpec(
                intent="create_folder",
                risk=RiskLevel.MEDIUM,
                confirmation=False,
                allowed=True,
                implemented=False,
                description="Creates a directory inside an approved root (not yet implemented).",
                params_schema={
                    "path": {"type": "path", "required": True},
                },
                slash_name="create",
                ui_group="Files",
                ui_label="Create Folder",
            ),
            OperationSpec(
                intent="delete_file",
                risk=RiskLevel.HIGH,
                confirmation=True,
                allowed=True,
                implemented=False,
                description="Deletes a file inside an approved root (not yet implemented).",
                params_schema={
                    "path": {"type": "path", "required": True},
                },
                slash_name="delete",
                ui_group="Files",
                ui_label="Delete File",
            ),
            OperationSpec(
                intent="delete_folder",
                risk=RiskLevel.HIGH,
                confirmation=True,
                allowed=True,
                implemented=False,
                description="Deletes a folder inside an approved root (not yet implemented).",
                params_schema={
                    "path": {"type": "path", "required": True},
                },
            ),
        ),
    )

    application_manifest = CapabilityManifest(
        name="application",
        tool="application",
        source=ManifestSource.BUILTIN,
        description="Launches approved desktop applications.",
        operations=(
            OperationSpec(
                intent="open_application",
                risk=RiskLevel.LOW,
                confirmation=False,
                allowed=True,
                implemented=True,
                description="Launches desktop applications by name",
                params_schema={
                    "name": {"type": "string", "required": True},
                },
                slash_name="app",
                ui_group="Apps",
                ui_label="Open App",
                ui_aliases=("launch",),
            ),
        ),
    )

    browser_manifest = CapabilityManifest(
        name="browser",
        tool="browser",
        source=ManifestSource.BUILTIN,
        description="Opens validated URLs and performs web searches.",
        operations=(
            OperationSpec(
                intent="open_url",
                risk=RiskLevel.LOW,
                confirmation=False,
                allowed=True,
                implemented=True,
                description="Opens a full URL in the default browser",
                params_schema={
                    "url": {"type": "url", "required": True},
                },
                slash_name="browse",
                ui_group="Web",
                ui_label="Open URL",
            ),
            OperationSpec(
                intent="search_web",
                risk=RiskLevel.LOW,
                confirmation=False,
                allowed=True,
                implemented=True,
                description="Performs a web search in the default browser",
                params_schema={
                    "query": {"type": "string", "required": True},
                },
                slash_name="web",
                ui_group="Web",
                ui_label="Search Web",
            ),
            OperationSpec(
                intent="open_browser",
                risk=RiskLevel.LOW,
                confirmation=False,
                allowed=True,
                implemented=False,
                description="Opens the default web browser (not yet implemented).",
                params_schema={},
            ),
            OperationSpec(
                intent="browser_download",
                risk=RiskLevel.MEDIUM,
                confirmation=True,
                allowed=True,
                implemented=False,
                description="Downloads a resource via the browser (not yet implemented).",
                params_schema={
                    "url": {"type": "url", "required": True},
                },
            ),
            OperationSpec(
                intent="browser_automation",
                risk=RiskLevel.HIGH,
                confirmation=True,
                allowed=False,
                implemented=False,
                description="Automated browser interaction (blocked / not yet implemented).",
                params_schema={},
            ),
        ),
    )

    terminal_manifest = CapabilityManifest(
        name="terminal",
        tool="terminal",
        source=ManifestSource.BUILTIN,
        description="Runs allowlisted read-only diagnostic commands.",
        operations=(
            OperationSpec(
                intent="python_version",
                risk=RiskLevel.LOW,
                confirmation=False,
                allowed=True,
                implemented=True,
                description="Retrieve the installed Python interpreter version.",
                params_schema={},
                slash_name="pyver",
                ui_group="Diagnostics",
                ui_label="Python Version",
            ),
            OperationSpec(
                intent="git_version",
                risk=RiskLevel.LOW,
                confirmation=False,
                allowed=True,
                implemented=True,
                description="Retrieve the installed Git version.",
                params_schema={},
                slash_name="gitver",
                ui_group="Diagnostics",
                ui_label="Git Version",
            ),
            OperationSpec(
                intent="whoami",
                risk=RiskLevel.LOW,
                confirmation=False,
                allowed=True,
                implemented=True,
                description="Retrieve the current active username.",
                params_schema={},
                slash_name="whoami",
                ui_group="Diagnostics",
                ui_label="Current User",
            ),
            OperationSpec(
                intent="hostname",
                risk=RiskLevel.LOW,
                confirmation=False,
                allowed=True,
                implemented=True,
                description="Retrieve the local computer hostname.",
                params_schema={},
                slash_name="hostname",
                ui_group="Diagnostics",
                ui_label="Host Name",
            ),
            OperationSpec(
                intent="system_info",
                risk=RiskLevel.MEDIUM,
                confirmation=False,
                allowed=True,
                implemented=True,
                description="Retrieve diagnostic system configuration info.",
                params_schema={},
                slash_name="sysinfo",
                ui_group="Diagnostics",
                ui_label="Check System Info",
            ),
            OperationSpec(
                intent="where",
                risk=RiskLevel.LOW,
                confirmation=False,
                allowed=True,
                implemented=True,
                description="Locate the path of an allowlisted executable (python, git).",
                params_schema={
                    "executable": {
                        "type": "string",
                        "required": True,
                        "allowed_values": ("python", "git"),
                    },
                },
                slash_name="where",
                ui_group="Diagnostics",
                ui_label="Locate Tool",
            ),
        ),
    )

    system_manifest = CapabilityManifest(
        name="system",
        tool="system",
        source=ManifestSource.BUILTIN,
        description="System power actions (defined policy tiers, not yet implemented).",
        operations=(
            OperationSpec(
                intent="shutdown",
                risk=RiskLevel.CRITICAL,
                confirmation=True,
                allowed=True,
                implemented=False,
                description="Shut down the system (not yet implemented).",
                params_schema={},
            ),
            OperationSpec(
                intent="shutdown_system",
                risk=RiskLevel.CRITICAL,
                confirmation=True,
                allowed=True,
                implemented=False,
                description="Shut down the system (not yet implemented).",
                params_schema={},
            ),
        ),
    )

    unknown_manifest = CapabilityManifest(
        name="unknown",
        tool="unknown",
        source=ManifestSource.BUILTIN,
        description="Sentinel fallback domain for rejected unsupported requests.",
        operations=(
            OperationSpec(
                intent="unsupported_operation",
                risk=RiskLevel.HIGH,
                confirmation=False,
                allowed=False,
                implemented=False,
                description="Explicitly rejected unsupported operation.",
                params_schema={},
            ),
        ),
    )

    return (
        chat_manifest,
        clipboard_manifest,
        filesystem_manifest,
        application_manifest,
        browser_manifest,
        terminal_manifest,
        system_manifest,
        unknown_manifest,
    )
