"""Capability provider for the terminal tool."""

from __future__ import annotations

from app.artifacts.types import ArtifactType
from app.planner.capabilities.models import (
    CapabilityCategory,
    ExampleCommand,
    ExampleDataset,
    IntentCapability,
    ParameterDefinition,
    ParameterType,
    ToolCapability,
)
from app.planner.capabilities.provider import CapabilityProvider


class TerminalCapabilityProvider(CapabilityProvider):
    """Exposes capability metadata for diagnostic terminal operations."""

    def build(self) -> ToolCapability:
        python_version_intent = IntentCapability(
            id="terminal.python_version",
            name="python_version",
            description="Retrieve the installed Python interpreter version.",
            tool_name="terminal",
            category=CapabilityCategory.SYSTEM,
            version="1.0.0",
            priority=100,
            preferred=True,
            tags=("python", "version", "diagnostic"),
            parameters=(),
            examples=ExampleDataset(
                examples=(
                    ExampleCommand(
                        user_input="what version of python do I have?",
                        expected_intent="python_version",
                        expected_tool="terminal",
                        expected_parameters={},
                    ),
                    ExampleCommand(
                        user_input="python version",
                        expected_intent="python_version",
                        expected_tool="terminal",
                        expected_parameters={},
                    ),
                    ExampleCommand(
                        user_input="check python version",
                        expected_intent="python_version",
                        expected_tool="terminal",
                        expected_parameters={},
                    ),
                )
            ),
            preconditions=("Python executable in PATH",),
            postconditions=("Python version string displayed",),
            constraints={},
            consumes_artifacts=(),
            produces_artifacts=(ArtifactType.FILE,),
            estimated_latency_ms=100,
            requires_confirmation=False,
            side_effects=False,
            risk_level="low",
        )

        git_version_intent = IntentCapability(
            id="terminal.git_version",
            name="git_version",
            description="Retrieve the installed Git version.",
            tool_name="terminal",
            category=CapabilityCategory.SYSTEM,
            version="1.0.0",
            priority=100,
            preferred=True,
            tags=("git", "version", "diagnostic"),
            parameters=(),
            examples=ExampleDataset(
                examples=(
                    ExampleCommand(
                        user_input="what version of git is installed?",
                        expected_intent="git_version",
                        expected_tool="terminal",
                        expected_parameters={},
                    ),
                    ExampleCommand(
                        user_input="git version",
                        expected_intent="git_version",
                        expected_tool="terminal",
                        expected_parameters={},
                    ),
                )
            ),
            preconditions=("Git executable in PATH",),
            postconditions=("Git version string displayed",),
            constraints={},
            consumes_artifacts=(),
            produces_artifacts=(ArtifactType.FILE,),
            estimated_latency_ms=100,
            requires_confirmation=False,
            side_effects=False,
            risk_level="low",
        )

        whoami_intent = IntentCapability(
            id="terminal.whoami",
            name="whoami",
            description="Retrieve the current active username.",
            tool_name="terminal",
            category=CapabilityCategory.SYSTEM,
            version="1.0.0",
            priority=100,
            preferred=True,
            tags=("username", "user", "whoami"),
            parameters=(),
            examples=ExampleDataset(
                examples=(
                    ExampleCommand(
                        user_input="who am I?",
                        expected_intent="whoami",
                        expected_tool="terminal",
                        expected_parameters={},
                    ),
                    ExampleCommand(
                        user_input="show current user",
                        expected_intent="whoami",
                        expected_tool="terminal",
                        expected_parameters={},
                    ),
                )
            ),
            preconditions=(),
            postconditions=("Active username string displayed",),
            constraints={},
            consumes_artifacts=(),
            produces_artifacts=(),
            estimated_latency_ms=50,
            requires_confirmation=False,
            side_effects=False,
            risk_level="low",
        )

        hostname_intent = IntentCapability(
            id="terminal.hostname",
            name="hostname",
            description="Retrieve the local computer hostname.",
            tool_name="terminal",
            category=CapabilityCategory.SYSTEM,
            version="1.0.0",
            priority=100,
            preferred=True,
            tags=("hostname", "computer name"),
            parameters=(),
            examples=ExampleDataset(
                examples=(
                    ExampleCommand(
                        user_input="what is my hostname?",
                        expected_intent="hostname",
                        expected_tool="terminal",
                        expected_parameters={},
                    ),
                    ExampleCommand(
                        user_input="show hostname",
                        expected_intent="hostname",
                        expected_tool="terminal",
                        expected_parameters={},
                    ),
                )
            ),
            preconditions=(),
            postconditions=("Hostname displayed",),
            constraints={},
            consumes_artifacts=(),
            produces_artifacts=(),
            estimated_latency_ms=50,
            requires_confirmation=False,
            side_effects=False,
            risk_level="low",
        )

        system_info_intent = IntentCapability(
            id="terminal.system_info",
            name="system_info",
            description="Retrieve diagnostic system configuration info.",
            tool_name="terminal",
            category=CapabilityCategory.SYSTEM,
            version="1.0.0",
            priority=100,
            preferred=True,
            tags=("system info", "diagnostics", "configuration"),
            parameters=(),
            examples=ExampleDataset(
                examples=(
                    ExampleCommand(
                        user_input="show system information",
                        expected_intent="system_info",
                        expected_tool="terminal",
                        expected_parameters={},
                    ),
                    ExampleCommand(
                        user_input="system info",
                        expected_intent="system_info",
                        expected_tool="terminal",
                        expected_parameters={},
                    ),
                )
            ),
            preconditions=("systeminfo.exe is available",),
            postconditions=("System configuration info displayed",),
            constraints={},
            consumes_artifacts=(),
            produces_artifacts=(ArtifactType.FILE,),
            estimated_latency_ms=1000,
            requires_confirmation=False,
            side_effects=False,
            risk_level="medium",
        )

        where_intent = IntentCapability(
            id="terminal.where",
            name="where",
            description="Locate the path of a specific allowlisted executable (python, git).",
            tool_name="terminal",
            category=CapabilityCategory.SYSTEM,
            version="1.0.0",
            priority=90,
            preferred=True,
            tags=("where", "locate", "path"),
            parameters=(
                ParameterDefinition(
                    name="executable",
                    type=ParameterType.STRING,
                    description="Name of the executable to search (must be 'python' or 'git')",
                    required=True,
                ),
            ),
            examples=ExampleDataset(
                examples=(
                    ExampleCommand(
                        user_input="where is python?",
                        expected_intent="where",
                        expected_tool="terminal",
                        expected_parameters={"executable": "python"},
                    ),
                    ExampleCommand(
                        user_input="where is git?",
                        expected_intent="where",
                        expected_tool="terminal",
                        expected_parameters={"executable": "git"},
                    ),
                )
            ),
            preconditions=("where.exe available in Windows PATH",),
            postconditions=("Path to executable displayed",),
            constraints={"allowed_values": ("python", "git")},
            consumes_artifacts=(),
            produces_artifacts=(),
            estimated_latency_ms=100,
            requires_confirmation=False,
            side_effects=False,
            risk_level="low",
        )

        return ToolCapability(
            tool_name="terminal",
            description="Provides access to diagnostic system diagnostics",
            category=CapabilityCategory.SYSTEM,
            version="1.0.0",
            intents=(
                python_version_intent,
                git_version_intent,
                whoami_intent,
                hostname_intent,
                system_info_intent,
                where_intent,
            ),
            supported_operations=(
                "python_version",
                "git_version",
                "whoami",
                "hostname",
                "system_info",
                "where",
            ),
        )
