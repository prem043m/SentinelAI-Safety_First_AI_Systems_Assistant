"""Deterministic interaction layer: slash command parsing, resolution, and routing."""

from app.interaction.parser import CommandParser, ParseError, ParsedCommand
from app.interaction.resolver import CapabilityResolver
from app.interaction.router import InteractionMode, InteractionRouter, RoutedRequest

__all__ = [
    "CapabilityResolver",
    "CommandParser",
    "InteractionMode",
    "InteractionRouter",
    "ParseError",
    "ParsedCommand",
    "RoutedRequest",
]
