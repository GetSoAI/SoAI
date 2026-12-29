"""SoAI - Incremental plugin model discovery reports [backend/core/models/discovery_context.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from threading import Event, Lock, get_ident
from typing import TYPE_CHECKING, Literal

from core.concurrency.cancellation import check_cancellation_deadline
from core.concurrency.deadlines import MonotonicDeadline
from core.errors.exceptions import StateError, ValidationError
from core.files.path_policy import is_path_overlap_with_base
from core.models.artifact_observation import compact_model_artifact_record
from core.models.discovery_budget import ModelDiscoveryBudget
from core.models.discovery_report import ModelDiscoveryReport
from core.timing.constants import ASYNC_POLL_SLICE_SEC
from core.types.json import JSONDict

__all__ = ("ModelDiscoveryContext",)

if TYPE_CHECKING:
    type ModelDiscoveryReportType = Literal["candidate", "progress", "ready", "rejected"]


@dataclass(slots=True)
class ModelDiscoveryContext:
    emit: Callable[[JSONDict], Awaitable[None]]
    cancellation_event: Event
    deadline: MonotonicDeadline
    loop: asyncio.AbstractEventLoop
    loop_thread_id: int
    invalidated_paths: tuple[str, ...] = ()
    sequence: int = field(default=0, init=False)
    _report_lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)
    budget: ModelDiscoveryBudget = field(init=False)
    _verification_lock: Lock = field(default_factory=Lock, init=False)
    _verification_sequence: int = field(default=0, init=False)
    _last_verification_report: dict[tuple[str, int], tuple[float, int]] = field(
        default_factory=dict[tuple[str, int], tuple[float, int]], init=False
    )

    def __post_init__(self) -> None:
        if any(not os.path.isabs(path) for path in self.invalidated_paths):
            raise ValidationError("Discovery invalidations require absolute paths.")
        self.budget = ModelDiscoveryBudget(self.deadline)

    def artifact_is_invalidated(self, path: str) -> bool:
        return any(is_path_overlap_with_base(dirty, path) for dirty in self.invalidated_paths)

    def observe(self, report: ModelDiscoveryReport) -> None:
        self.budget.observe(report)
        self.deadline = self.budget.deadline

    async def report(
        self,
        report_type: ModelDiscoveryReportType,
        artifact_path: str,
        *,
        name: str | None = None,
        models: dict[str, JSONDict] | None = None,
        reason: str | None = None,
        bytes_processed: int | None = None,
        total_bytes: int | None = None,
        provider_configuration_fingerprints: dict[str, str] | None = None,
        rejection_is_stable: bool = False,
        verification_attempt: int | None = None,
    ) -> None:
        async with self._report_lock:
            self.raise_if_cancelled()
            self.sequence += 1
            records: JSONDict = {
                identifier: compact_model_artifact_record(record)
                for identifier, record in (models or {}).items()
            }
            payload: JSONDict = {
                "type": report_type,
                "sequence": self.sequence,
                "artifact_path": artifact_path,
                "name": name,
                "models": records,
                "reason": reason,
                "bytes_processed": bytes_processed,
                "total_bytes": total_bytes,
                "provider_configuration_fingerprints": dict(
                    provider_configuration_fingerprints or {}
                ),
                "rejection_is_stable": rejection_is_stable,
            }
            if verification_attempt is not None:
                payload["verification_attempt"] = verification_attempt
            self.observe(ModelDiscoveryReport.from_dict(payload))
            await self.emit(payload)

    def report_from_thread(
        self,
        report_type: ModelDiscoveryReportType,
        artifact_path: str,
        *,
        name: str | None = None,
        models: dict[str, JSONDict] | None = None,
        reason: str | None = None,
        bytes_processed: int | None = None,
        total_bytes: int | None = None,
        rejection_is_stable: bool = False,
        verification_attempt: int | None = None,
    ) -> None:
        if get_ident() == self.loop_thread_id:
            raise StateError("Blocking discovery reporting requires an inspection thread.")
        self.raise_if_cancelled()
        completion = asyncio.run_coroutine_threadsafe(
            self.report(
                report_type,
                artifact_path,
                name=name,
                models=models,
                reason=reason,
                bytes_processed=bytes_processed,
                total_bytes=total_bytes,
                rejection_is_stable=rejection_is_stable,
                verification_attempt=verification_attempt,
            ),
            self.loop,
        )
        try:
            while True:
                self.raise_if_cancelled()
                try:
                    completion.result(timeout=ASYNC_POLL_SLICE_SEC)
                    return
                except TimeoutError:
                    if completion.done():
                        raise
        finally:
            if not completion.done():
                completion.cancel()

    def verification_progress_from_thread(self, path: str, processed: int, total: int) -> None:
        thread_id = get_ident()
        if thread_id == self.loop_thread_id:
            raise StateError("Blocking discovery reporting requires an inspection thread.")
        with self._verification_lock:
            self.raise_if_cancelled()
            now = time.monotonic()
            key = (path, thread_id)
            previous = self._last_verification_report.get(key)
            if previous is None or processed == 0:
                self._verification_sequence += 1
                attempt = self._verification_sequence
            else:
                last_reported, attempt = previous
                if processed != total and now - last_reported < 0.25:
                    return
            self.report_from_thread(
                "progress",
                path,
                bytes_processed=processed,
                total_bytes=total,
                verification_attempt=attempt,
            )
            self._last_verification_report[key] = (now, attempt)

    def raise_if_cancelled(self) -> None:
        check_cancellation_deadline(
            self.cancellation_event, self.deadline, operation="models.discovery.inspect"
        )
