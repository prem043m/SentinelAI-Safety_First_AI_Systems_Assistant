"""Streaming event processor with sequence ordering and duplicate-event protection."""

from __future__ import annotations

from collections import deque
import json
import logging
from typing import Callable

from app.gui.contracts.models import ExecutionEvent

logger = logging.getLogger("SentinelAI.Streaming")


class StreamEventProcessor:
    """Orders and deduplicates ExecutionEvent instances per execution."""

    def __init__(self, *, max_seen_ids: int = 2048) -> None:
        self._max_seen_ids = max_seen_ids
        self._seen_order: deque[str] = deque()
        self._seen_set: set[str] = set()
        self._last_sequence_by_exec: dict[str, int] = {}

    def accept(self, event: ExecutionEvent) -> bool:
        """Return True if *event* is new and in-order; False if duplicate or stale."""
        if event.event_id in self._seen_set:
            logger.debug("Ignoring duplicate stream event_id=%s", event.event_id)
            return False

        last_seq = self._last_sequence_by_exec.get(event.execution_id, -1)
        if event.sequence < last_seq:
            logger.debug(
                "Ignoring out-of-order stream event_id=%s seq=%d < %d",
                event.event_id,
                event.sequence,
                last_seq,
            )
            return False

        self._seen_set.add(event.event_id)
        self._seen_order.append(event.event_id)
        if len(self._seen_order) > self._max_seen_ids:
            evicted = self._seen_order.popleft()
            self._seen_set.discard(evicted)

        self._last_sequence_by_exec[event.execution_id] = event.sequence
        return True

    def process_raw_json(
        self,
        raw_payload: str,
        handler: Callable[[ExecutionEvent], None],
    ) -> bool:
        """Validate raw JSON against ExecutionEvent and dispatch if accepted."""
        data = json.loads(raw_payload)
        event = ExecutionEvent.model_validate(data)
        if not self.accept(event):
            return False
        handler(event)
        return True

    def reset_execution(self, execution_id: str) -> None:
        self._last_sequence_by_exec.pop(execution_id, None)
