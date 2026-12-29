"""SoAI - Finite discovery task ownership and scope outcomes [backend/models/discovery/run.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import sys
from collections.abc import AsyncGenerator, Awaitable, Callable, Coroutine
from contextlib import asynccontextmanager
from functools import partial
from typing import TYPE_CHECKING
from uuid import uuid4

from core.concurrency.cancellation_cleanup import (
    current_task_has_pending_cancellation,
    uncancel_then_cleanup,
    wait_for_task_completion,
)
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.concurrency.locks import BoundedLockContext
from core.concurrency.task_groups import cancel_and_await
from core.errors.exception_logging import log_exception
from core.errors.exceptions import DatabaseError, SoAITimeoutError, StateError
from core.errors.public_projection import project_public_exception
from core.logging.trace import get_logger
from core.tasks.creation import create
from core.tasks.enums import TaskStatus
from core.tasks.finalization import finalize
from core.tasks.protocols import (
    TaskCancellationBinderProtocol,
    TaskFinalizerTrackerProtocol,
    TaskRegistryProtocol,
)
from core.tasks.type_catalog import TASK_OWNER_MODEL_DISCOVERY_AUTOMATIC, TASK_TYPE_MODEL_DISCOVERY
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC
from core.timing.retry_backoff import compute_exponential_backoff_seconds
from core.types.json import JSONDict
from models.discovery.provider_bounded_execution import (
    DiscoveryAdmission,
    PluginCheckFailure,
    PluginCheckSuccess,
)
from models.discovery.reconciliation import ModelDiscoveryReconciliation

if TYPE_CHECKING:
    from core.tasks.task import Task
    from models.discovery.provider_bounded_execution import PluginDiscoveryResult

__all__ = ("ModelDiscoveryRun",)

LOGGER_NAME = "SoAI.models.discovery.run"
OPERATION_MODEL_DISCOVERY_FINISH = "models.discovery.finish"


class ModelDiscoveryRun:
    def __init__(
        self,
        registry: TaskRegistryProtocol,
        task_id: str | None = None,
        *,
        finalizer_tracker: TaskFinalizerTrackerProtocol,
    ) -> None:
        self._registry = registry
        self._finalizer_tracker = finalizer_tracker
        self.task_id = task_id
        self._scopes: dict[str, str] = {}
        self.reconciliation = ModelDiscoveryReconciliation()
        self._finished = False
        self._terminal_retry: asyncio.Task[None] | None = None
        self.configuration_fingerprints: dict[str, str] = {}
        self._first_failure: Exception | None = None
        self._inspection_task: asyncio.Task[bool] | None = None
        self._admission_task: asyncio.Task[None] | None = None
        self._cancellation_binder: TaskCancellationBinderProtocol | None = None
        self._automatic_cancellation_id: str | None = None
        self._cancelled = False

    @property
    def completed_plugins(self) -> set[str]:
        return self._completed_scopes() - self.reconciliation.rejected_plugins

    @property
    def completed_inventory_plugins(self) -> set[str]:
        return self._completed_scopes() - self.reconciliation.retryable_plugins

    def _completed_scopes(self) -> set[str]:
        return {plugin for plugin, status in self._scopes.items() if status == "completed"}

    @property
    def inventory_outcomes(self) -> dict[tuple[str, str], bool]:
        return self.reconciliation.inventory_outcomes(
            {
                plugin
                for plugin, status in self._scopes.items()
                if status in {"completed", "partial"}
            }
        )

    @property
    def cancelled_by_control(self) -> bool:
        return (
            self._cancelled
            or "cancelled" in self._scopes.values()
            and all(status in {"cancelled", "skipped"} for status in self._scopes.values())
        )

    def cancel_pending_inspection(self) -> None:
        self._cancelled = True
        if self._inspection_task is not None:
            self._inspection_task.cancel()

    async def _cancellation_requested(self) -> bool:
        cancellation_id = self._automatic_cancellation_id
        if self._cancelled or cancellation_id is None:
            return self._cancelled
        return await self._registry.cancellation_history.is_cancelled(cancellation_id)

    async def inspect(
        self,
        work: Coroutine[None, None, bool],
        *,
        cancellation_binder: TaskCancellationBinderProtocol,
    ) -> bool:
        self._cancellation_binder = cancellation_binder
        self._inspection_task = create_ephemeral_task(
            work, name="model-discovery-pass", log_exceptions=False
        )
        try:
            result = await asyncio.shield(self._inspection_task)
            self._cancelled = await self._cancellation_requested()
            return result and not self._cancelled
        except asyncio.CancelledError:
            await uncancel_then_cleanup(
                cancel_and_await((self._inspection_task,)), retain_resources_until_complete=True
            )
            if not self._inspection_task.cancelled():
                self._inspection_task.result()
            if current_task_has_pending_cancellation() or not await self._cancellation_requested():
                raise
            self._cancelled = True
            return False
        finally:
            self._inspection_task = None

    @asynccontextmanager
    async def execution(
        self, *, admission_lock: asyncio.Lock | None = None
    ) -> AsyncGenerator[bool]:
        cancelled = False
        completed = False
        error: BaseException | None = None
        try:
            if admission_lock is None:
                yield True
                completed = True
            else:
                async with BoundedLockContext(admission_lock, INTERACTIVE_TIMEOUT_SEC) as admission:
                    if admission.acquired:
                        yield True
                        completed = True
                        return
                message = (
                    "Another model discovery is still running. Wait for it to finish, then retry."
                )
                error = SoAITimeoutError(message)
                error.public_message = message
                yield False
                completed = True
        except asyncio.CancelledError:
            cancelled = True
            raise
        finally:
            failure = sys.exception()
            if not completed and failure is not None:
                error = failure
            await uncancel_then_cleanup(
                self.finish(cancelled=cancelled, error=error), retain_resources_until_complete=True
            )

    def prechecked(self, check: PluginCheckSuccess) -> None:
        if check.configuration_fingerprint is not None:
            self.configuration_fingerprints[check.plugin_name] = check.configuration_fingerprint

    def defer(self, plugin: str) -> None:
        self._scopes[plugin] = "deferred"

    def is_deferred(self, plugin: str) -> bool:
        return self._scopes.get(plugin) == "deferred"

    async def admit(self, added_ids: tuple[str, ...]) -> str | None:
        if self._finished or self._terminal_retry is not None:
            raise StateError("Discovery cannot admit models after task completion.")
        if self.task_id is None and added_ids and self._admission_task is None:
            if self._inspection_task is None or self._cancellation_binder is None:
                raise StateError("Automatic discovery requires an owned inspection task.")
            identity = uuid4().hex
            self._automatic_cancellation_id = f"model-discovery-{identity}"
            self._admission_task = create_ephemeral_task(
                self._admit_automatic_task(
                    self._automatic_cancellation_id,
                    self._inspection_task,
                    self._cancellation_binder,
                ),
                name="model-discovery-task-admission",
                log_exceptions=False,
            )
        if self._admission_task is not None:
            await uncancel_then_cleanup(self._admission_task, retain_resources_until_complete=True)
        return self.task_id

    async def _admit_automatic_task(
        self,
        cancellation_id: str,
        inspection_task: asyncio.Task[bool],
        cancellation_binder: TaskCancellationBinderProtocol,
    ) -> None:
        task = await create(
            self._registry,
            TASK_TYPE_MODEL_DISCOVERY,
            0,
            TASK_OWNER_MODEL_DISCOVERY_AUTOMATIC,
            "system",
            cancellation_id=cancellation_id,
            status=TaskStatus.WORKING,
            metadata={"automatic": True},
        )
        self.task_id = task.task_id
        await cancellation_binder.bind_task(
            cancellation_id, inspection_task, owner="model-discovery"
        )

    def settled(
        self, plugin: str, result: PluginDiscoveryResult, admission: DiscoveryAdmission
    ) -> None:
        if isinstance(result, PluginCheckFailure):
            self._first_failure = self._first_failure or result.error
        elif isinstance(result, Exception):
            self._first_failure = self._first_failure or result
        if admission in {
            DiscoveryAdmission.CANCELLED,
            DiscoveryAdmission.SKIPPED,
            DiscoveryAdmission.TIMED_OUT,
        }:
            self._scopes[plugin] = admission.value
        elif admission in {
            DiscoveryAdmission.DEFERRED,
            DiscoveryAdmission.DOWNLOAD_PENDING,
        } or self.is_deferred(plugin):
            self.defer(plugin)
        elif isinstance(result, PluginCheckFailure):
            if result.retryable:
                self.defer(plugin)
            else:
                self._scopes[plugin] = "cleanup_pending" if result.cleanup_task else "failed"
        elif isinstance(result, Exception) or result is None:
            self._scopes[plugin] = "failed"
        else:
            self._scopes[plugin] = self.reconciliation.inventory_outcome(plugin, result)

    async def finish(self, *, cancelled: bool = False, error: BaseException | None = None) -> None:
        if self._finished or self._terminal_retry is not None:
            return
        if self._admission_task is not None:
            await wait_for_task_completion(
                self._admission_task, retain_resources_until_complete=True
            )
        if self.task_id is None:
            self._finished = True
            return
        cancelled = cancelled or self.cancelled_by_control
        settled = {
            plugin for plugin, status in self._scopes.items() if status in {"completed", "skipped"}
        }
        incomplete = len(self.reconciliation.rejected_plugins | (self._scopes.keys() - settled))
        status = TaskStatus.CANCELLED if cancelled else TaskStatus.COMPLETED
        if not cancelled and (
            error is not None
            or (incomplete and {"completed", "partial"}.isdisjoint(self._scopes.values()))
        ):
            status = TaskStatus.FAILED
        result: JSONDict = {
            "outcome": (
                "cancelled"
                if cancelled
                else (
                    "failed"
                    if status is TaskStatus.FAILED
                    else "degraded" if incomplete else "completed"
                )
            ),
            "scopes": dict(self._scopes),
            "incomplete_scope_count": incomplete,
        }
        failure = error or self._first_failure
        write_terminal = partial(
            finalize,
            self._registry,
            self.task_id,
            status,
            result=result,
            public_error=(
                project_public_exception(failure)
                if failure is not None and status is TaskStatus.FAILED
                else None
            ),
        )
        try:
            await write_terminal()
        except DatabaseError as exception:
            if not exception.is_transient:
                raise
            log_exception(
                get_logger(LOGGER_NAME),
                exception,
                message="Discovery task settlement is waiting for database recovery.",
                operation=OPERATION_MODEL_DISCOVERY_FINISH,
                details={"task_id": self.task_id},
                level="warning",
            )
            self._terminal_retry = create_ephemeral_task(
                self._retry_terminal_write(write_terminal),
                name="model-discovery-terminal-write",
                log_exceptions=False,
            )
            self._finalizer_tracker.track_finalizer(self._terminal_retry)
        else:
            self._finished = True

    async def _retry_terminal_write(
        self, write_terminal: Callable[[], Awaitable[Task | None]]
    ) -> None:
        attempt = 0
        try:
            while True:
                await asyncio.sleep(
                    compute_exponential_backoff_seconds(
                        attempt, base_seconds=0.25, maximum_seconds=15, jitter_ratio=0.2
                    )
                )
                try:
                    await write_terminal()
                except DatabaseError as exception:
                    if not exception.is_transient:
                        raise
                    attempt += 1
                else:
                    self._finished = True
                    return
        finally:
            self._terminal_retry = None
