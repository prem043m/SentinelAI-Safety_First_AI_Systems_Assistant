"""Capability provider for the filesystem tool."""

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


class FilesystemCapabilityProvider(CapabilityProvider):
    """Exposes capability metadata for filesystem operations."""

    def build(self) -> ToolCapability:
        read_file_intent = IntentCapability(
            id="filesystem.read",
            name="read_file",
            description="Reads UTF-8 text files safely",
            tool_name="filesystem",
            category=CapabilityCategory.FILESYSTEM,
            version="1.0.0",
            priority=100,
            preferred=True,
            tags=("file", "read", "filesystem", "text"),
            parameters=(
                ParameterDefinition(
                    name="path",
                    type=ParameterType.PATH,
                    description="exact file path or filename to read",
                    required=True,
                ),
            ),
            examples=ExampleDataset(
                examples=(
                    ExampleCommand(
                        user_input="Read the README file",
                        expected_intent="read_file",
                        expected_tool="filesystem",
                        expected_parameters={"path": "README.md"},
                    ),
                )
            ),
            preconditions=("Readable path within allowed roots",),
            postconditions=("File content loaded",),
            constraints={"max_file_size_bytes": 10_485_760},
            consumes_artifacts=(),
            produces_artifacts=(ArtifactType.FILE,),
            estimated_latency_ms=50,
            requires_confirmation=False,
            side_effects=False,
            risk_level="normal",
        )

        list_directory_intent = IntentCapability(
            id="filesystem.list",
            name="list_directory",
            description="Lists contents of a directory",
            tool_name="filesystem",
            category=CapabilityCategory.FILESYSTEM,
            version="1.0.0",
            priority=90,
            preferred=True,
            tags=("directory", "folder", "list", "filesystem"),
            parameters=(
                ParameterDefinition(
                    name="path",
                    type=ParameterType.PATH,
                    description="exact directory path or folder name to list",
                    required=True,
                ),
            ),
            examples=ExampleDataset(
                examples=(
                    ExampleCommand(
                        user_input="List files in the docs folder",
                        expected_intent="list_directory",
                        expected_tool="filesystem",
                        expected_parameters={"path": "docs"},
                    ),
                )
            ),
            preconditions=("Directory path within allowed roots",),
            postconditions=("Directory entries listed",),
            constraints={},
            consumes_artifacts=(),
            produces_artifacts=(ArtifactType.DIRECTORY,),
            estimated_latency_ms=50,
            requires_confirmation=False,
            side_effects=False,
            risk_level="normal",
        )

        search_files_intent = IntentCapability(
            id="filesystem.search",
            name="search_files",
            description="Searches for files within an approved root with depth and result caps.",
            tool_name="filesystem",
            category=CapabilityCategory.FILESYSTEM,
            version="1.0.0",
            priority=85,
            preferred=True,
            tags=("file", "search", "find", "filesystem"),
            parameters=(
                ParameterDefinition(
                    name="path",
                    type=ParameterType.PATH,
                    description="approved directory path to search",
                    required=True,
                ),
                ParameterDefinition(
                    name="pattern",
                    type=ParameterType.STRING,
                    description="filename substring or glob pattern",
                    required=True,
                ),
            ),
            examples=ExampleDataset(
                examples=(
                    ExampleCommand(
                        user_input="Find markdown files in docs",
                        expected_intent="search_files",
                        expected_tool="filesystem",
                        expected_parameters={"path": "docs", "pattern": "*.md"},
                    ),
                )
            ),
            preconditions=("Directory path within allowed roots",),
            postconditions=("Bounded matching file list returned",),
            constraints={"max_depth": 10, "max_results": 100},
            consumes_artifacts=(),
            produces_artifacts=(ArtifactType.DIRECTORY,),
            estimated_latency_ms=80,
            requires_confirmation=False,
            side_effects=False,
            risk_level="low",
        )

        file_info_intent = IntentCapability(
            id="filesystem.info",
            name="file_info",
            description="Inspects file or directory metadata inside an approved root.",
            tool_name="filesystem",
            category=CapabilityCategory.FILESYSTEM,
            version="1.0.0",
            priority=80,
            preferred=True,
            tags=("file", "info", "metadata", "stat", "filesystem"),
            parameters=(
                ParameterDefinition(
                    name="path",
                    type=ParameterType.PATH,
                    description="path to inspect",
                    required=True,
                ),
            ),
            examples=ExampleDataset(
                examples=(
                    ExampleCommand(
                        user_input="Show file info for README.md",
                        expected_intent="file_info",
                        expected_tool="filesystem",
                        expected_parameters={"path": "README.md"},
                    ),
                )
            ),
            preconditions=("Path within allowed roots",),
            postconditions=("File metadata returned",),
            constraints={},
            consumes_artifacts=(),
            produces_artifacts=(),
            estimated_latency_ms=20,
            requires_confirmation=False,
            side_effects=False,
            risk_level="low",
        )

        return ToolCapability(
            tool_name="filesystem",
            description="Reads files, lists directories, searches files, and inspects file metadata",
            category=CapabilityCategory.FILESYSTEM,
            version="1.0.0",
            intents=(read_file_intent, list_directory_intent, search_files_intent, file_info_intent),
            supported_operations=("read_file", "list_directory", "search_files", "file_info"),
        )
