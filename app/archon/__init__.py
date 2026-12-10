"""Archon — SentinelAI Filesystem Authority Boundary.

Archon governs all filesystem access in SentinelAI following the
core invariant that SentinelAI has ZERO filesystem authority by default.

Components:
- ``ArchonAuthority``: Application-level filesystem authority facade.
- ``ArchonAuthorizationResult``: Structured result of an authorization check.
"""

from app.archon.authority import ArchonAuthority, ArchonAuthorizationResult

__all__ = [
    "ArchonAuthority",
    "ArchonAuthorizationResult",
]
