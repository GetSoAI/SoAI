"""SoAI - Database operation status tracking [backend/database/io/operation_status_tracker.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import ClassVar

from database.io.internal_protocols import (
    DatabaseWriteJobProtocol,
    OperationCompletionRecord,
    OperationStatus,
)

__all__ = ("OperationStatusTracker",)


@dataclass(slots=True)
class OperationStatusTracker:
    ttl_sec: float = 300.0
    max_entries: int = 10_000
    _completed: OrderedDict[str, OperationCompletionRecord] = field(
        default_factory=OrderedDict[str, OperationCompletionRecord],
    )
    _in_progress: dict[str, OperationCompletionRecord] = field(
        default_factory=dict[str, OperationCompletionRecord],
    )
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _active_jobs: dict[str, DatabaseWriteJobProtocol] = field(
        default_factory=dict[str, DatabaseWriteJobProtocol],
    )
    _acknowledged_operation_ids: set[str] = field(default_factory=set[str])
    _terminal_statuses: ClassVar[frozenset[OperationStatus]] = frozenset(
        {
            OperationStatus.COMMITTED,
            OperationStatus.FAILED,
            OperationStatus.SKIPPED,
            OperationStatus.OUTCOME_UNKNOWN,
        },
    )

    def _record_locked(
        self, operation_id: str, status: OperationStatus, error_type: str | None
    ) -> None:
        record = OperationCompletionRecord(operation_id, status, time.monotonic(), error_type)
        if status in self._terminal_statuses:
            self._in_progress.pop(operation_id, None)
            self._completed[operation_id] = record
            self._completed.move_to_end(operation_id)
        else:
            self._completed.pop(operation_id, None)
            self._in_progress[operation_id] = record

    def record(
        self,
        operation_id: str,
        status: OperationStatus,
        error_type: str | None = None,
    ) -> None:
        with self._lock:
            self._record_locked(operation_id, status, error_type)

    def record_if_not_terminal(
        self,
        operation_id: str,
        status: OperationStatus,
        error_type: str | None = None,
    ) -> bool:
        with self._lock:
            if operation_id in self._completed:
                return False
            self._record_locked(operation_id, status, error_type)
            return True

    def get_status(self, operation_id: str) -> OperationStatus | None:
        with self._lock:
            record = self._in_progress.get(operation_id) or self._completed.get(operation_id)
            return record.status if record else None

    def skip_pending(self, operation_id: str, *, error_type: str) -> bool:
        with self._lock:
            record = self._in_progress.get(operation_id)
            if record is None or record.status is not OperationStatus.PENDING:
                return False
            self._record_locked(operation_id, OperationStatus.SKIPPED, error_type)
            return True

    def unregister_active_job(self, operation_id: str) -> None:
        with self._lock:
            self._active_jobs.pop(operation_id, None)

    def pop_active_jobs(self) -> list[tuple[str, DatabaseWriteJobProtocol]]:
        with self._lock:
            active_jobs = list(self._active_jobs.items())
            self._active_jobs.clear()
            return active_jobs

    def mark_acknowledged(self, operation_id: str) -> None:
        with self._lock:
            self._acknowledged_operation_ids.add(operation_id)

    def snapshot_acknowledged_operation_ids(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._acknowledged_operation_ids))

    def confirm_acknowledged_operation_ids(self, operation_ids: tuple[str, ...]) -> None:
        with self._lock:
            for operation_id in operation_ids:
                self._acknowledged_operation_ids.discard(operation_id)

    def claim_for_execution(
        self,
        operation_id: str,
        job: DatabaseWriteJobProtocol,
    ) -> bool:
        with self._lock:
            if operation_id in self._completed:
                return False
            record = self._in_progress.get(operation_id)
            if record is not None and record.status is not OperationStatus.PENDING:
                return False
            self._record_locked(
                operation_id, OperationStatus.EXECUTING, record.error_type if record else None
            )
            self._active_jobs[operation_id] = job
            return True

    def prune(self) -> None:
        now = time.monotonic()
        with self._lock:
            remaining = self.max_entries - len(self._in_progress)
            while self._completed:
                oldest = next(iter(self._completed.values()))
                if len(self._completed) <= remaining and now - oldest.completed_at <= self.ttl_sec:
                    break
                self._completed.popitem(last=False)
