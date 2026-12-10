"""Capability provider for the clipboard tool."""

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


class ClipboardCapabilityProvider(CapabilityProvider):
    """Exposes capability metadata for clipboard read and write operations."""

    def build(self) -> ToolCapability:
        read_clipboard_intent = IntentCapability(
            id="clipboard.read",
            name="read_clipboard",
            description="Reads the current text content of the Windows clipboard",
            tool_name="clipboard",
            category=CapabilityCategory.UTILITY,
            version="1.0.0",
            priority=100,
            preferred=True,
            tags=("clipboard", "read", "paste", "text"),
            parameters=(),
            examples=ExampleDataset(
                examples=(
                    ExampleCommand(
                        user_input="read my clipboard",
                        expected_intent="read_clipboard",
                        expected_tool="clipboard",
                        expected_parameters={},
                    ),
                    ExampleCommand(
                        user_input="what's in my clipboard",
                        expected_intent="read_clipboard",
                        expected_tool="clipboard",
                        expected_parameters={},
                    ),
                    ExampleCommand(
                        user_input="show clipboard contents",
                        expected_intent="read_clipboard",
                        expected_tool="clipboard",
                        expected_parameters={},
                    ),
                )
            ),
            preconditions=("Windows clipboard accessible",),
            postconditions=("Clipboard text content returned as artifact",),
            constraints={"content_type": "text"},
            consumes_artifacts=(),
            produces_artifacts=(ArtifactType.CLIPBOARD,),
            estimated_latency_ms=5,
            requires_confirmation=False,
            side_effects=False,
            risk_level="low",
        )

        write_clipboard_intent = IntentCapability(
            id="clipboard.write",
            name="write_clipboard",
            description="Writes plain text to the Windows clipboard",
            tool_name="clipboard",
            category=CapabilityCategory.UTILITY,
            version="1.0.0",
            priority=90,
            preferred=False,
            tags=("clipboard", "write", "copy", "text"),
            parameters=(
                ParameterDefinition(
                    name="text",
                    type=ParameterType.STRING,
                    description="Plain text to copy to the clipboard",
                    required=True,
                ),
            ),
            examples=ExampleDataset(
                examples=(
                    ExampleCommand(
                        user_input="copy hello world to clipboard",
                        expected_intent="write_clipboard",
                        expected_tool="clipboard",
                        expected_parameters={"text": "hello world"},
                    ),
                )
            ),
            preconditions=("Windows clipboard accessible", "Policy confirmation required"),
            postconditions=("Clipboard overwritten with provided text",),
            constraints={"content_type": "text"},
            consumes_artifacts=(),
            produces_artifacts=(),
            estimated_latency_ms=5,
            requires_confirmation=True,
            side_effects=True,
            risk_level="medium",
        )

        return ToolCapability(
            tool_name="clipboard",
            description="Reads and writes plain text to the Windows clipboard",
            category=CapabilityCategory.UTILITY,
            version="1.0.0",
            intents=(read_clipboard_intent, write_clipboard_intent),
            supported_operations=("read_clipboard", "write_clipboard"),
        )
