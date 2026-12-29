"""SoAI - Immutable chronological and severity-indexed log retention [backend/core/logging/handlers/retained_history.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from heapq import merge
from itertools import islice
from types import MappingProxyType
from typing import TYPE_CHECKING
from uuid import uuid4

from core.logging.formatter_support import resolve_log_level
from core.logging.handlers.streaming_entries import clone_streaming_log_entry
from core.types.json import JSONDict, JSONValue

MAX_LOG_HISTORY_REQUEST = 10000

if TYPE_CHECKING:
    type LogHistorySnapshot = tuple[tuple[Mapping[str, JSONValue], ...], ...]

__all__ = ("MAX_LOG_HISTORY_REQUEST", "RetainedLogHistory")


class RetainedLogHistory:
    def __init__(self, capacity: int, *, severity_history: bool) -> None:
        self.entries: deque[Mapping[str, JSONValue]] = deque(maxlen=capacity)
        self.capacity = min(capacity, MAX_LOG_HISTORY_REQUEST)
        self.instance_id = uuid4().hex
        self.sequence = 0
        self._severity_history = severity_history
        self.severity_indexes: dict[int, deque[Mapping[str, JSONValue]]] = {}

    def append(self, entry: JSONDict, level: str) -> Mapping[str, JSONValue]:
        self.sequence += 1
        entry["sequence"] = self.sequence
        payload: Mapping[str, JSONValue] = MappingProxyType(entry)
        self.entries.append(payload)
        if self._severity_history:
            severity = resolve_log_level(level)
            severity_index = self.severity_indexes.get(severity)
            if severity_index is None:
                severity_index = deque[Mapping[str, JSONValue]](maxlen=self.capacity)
                self.severity_indexes[severity] = severity_index
            severity_index.append(payload)
        return payload

    def snapshot(self, minimum_level: int) -> LogHistorySnapshot:
        return tuple(
            tuple(entries)
            for level, entries in self.severity_indexes.items()
            if level >= minimum_level
        )

    def select(self, indexes: LogHistorySnapshot, limit: int) -> list[JSONDict]:
        newest = merge(
            *(reversed(entries) for entries in indexes), key=self._entry_sequence, reverse=True
        )
        selected = list(islice(newest, min(limit, self.capacity)))
        return [clone_streaming_log_entry(entry, scoped=True) for entry in reversed(selected)]

    @staticmethod
    def _entry_sequence(entry: Mapping[str, JSONValue]) -> int:
        sequence = entry["sequence"]
        if not isinstance(sequence, int):
            raise TypeError("Captured log entry requires an integer sequence.")
        return sequence
