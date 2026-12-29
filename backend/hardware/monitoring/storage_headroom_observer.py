"""SoAI - Owned bounded storage headroom inspection [backend/hardware/monitoring/storage_headroom_observer.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable

from core.concurrency.bounded_blocking import (
    BoundedBlockingPool,
    run_bounded_blocking_call,
    shutdown_bounded_pool_executor,
)
from core.concurrency.deadlines import deadline_after
from core.concurrency.task_groups import cancel_and_await
from core.errors.exception_logging import log_exception
from core.errors.exceptions import ProcessError, StateError, ValidationError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.events.protocols import EventBusProtocol
from core.events.types_system import StorageSpaceStateChangedEvent
from core.hardware.disk_reservation_records import ManagedDiskHeadroom
from core.hardware.storage_space_episodes import StorageSpaceEpisodes
from core.logging.protocols import LoggerProtocol
from core.notifications.protocols_database import DatabaseNotificationsProtocol
from core.runtime.soai_identifiers import create_system_id
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.tasks.protocols import TaskCancellationBinderProtocol, TaskFinalizerTrackerProtocol
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from core.timing.retry_backoff import compute_exponential_backoff_seconds

__all__ = ("StorageHeadroomObserver",)

OPERATION_STORAGE_HEADROOM = "hardware.storage_headroom"
OPERATION_STORAGE_HEADROOM_LATE_FAILURE = "hardware.storage_headroom.late_failure"

INSPECTION_FAILURES: tuple[type[Exception], ...] = (
    OSError,
    StateError,
    ValidationError,
    *RECOVERABLE_EXCEPTIONS,
)


class StorageHeadroomObserver:
    def __init__(
        self,
        *,
        inspect_headroom: Callable[[tuple[str, ...]], ManagedDiskHeadroom],
        is_current_inspection: Callable[[ManagedDiskHeadroom, tuple[str, ...]], bool],
        resolve_model_paths: Callable[[], tuple[str, ...]],
        pool_factory: Callable[[], BoundedBlockingPool],
        notifications: DatabaseNotificationsProtocol,
        event_bus: EventBusProtocol,
        logger: LoggerProtocol,
        cancellation_binder: TaskCancellationBinderProtocol,
        finalizer_tracker: TaskFinalizerTrackerProtocol,
    ) -> None:
        self._resolve_model_paths = resolve_model_paths
        self._inspect_headroom = inspect_headroom
        self._is_current_inspection = is_current_inspection
        self._pool_factory = pool_factory
        self._notifications = notifications
        self._event_bus = event_bus
        self._logger = logger
        self._cancellation_binder = cancellation_binder
        self._finalizer_tracker = finalizer_tracker
        self._pool: BoundedBlockingPool | None = None
        self._inspection_future: asyncio.Future[ManagedDiskHeadroom] | None = None
        self._task: asyncio.Task[None] | None = None
        self._closed = True
        self._generation = 0
        self._retry_at = 0.0
        self._failures = 0
        self._last_sequence = 0
        self._episodes = StorageSpaceEpisodes()
        self._installation_mount_keys: frozenset[str] = frozenset()
        self._published_storage_space_low = False

    @property
    def generation(self) -> int:
        return self._generation

    @property
    def storage_space_low(self) -> bool:
        return not self._installation_mount_keys.isdisjoint(self._episodes.low_volume_ids)

    def require_start_ready(self) -> None:
        if not self._closed:
            raise ProcessError("Storage headroom observer is already active.")
        future = self._inspection_future
        if (future is not None and not future.done()) or (
            self._task is not None and not self._task.done()
        ):
            raise ProcessError("Previous storage headroom inspection is still stopping.")

    def start(self) -> None:
        self.require_start_ready()
        future = self._inspection_future
        if future is not None:
            self._inspection_future = None
            if not future.cancelled():
                future.exception()
        self._pool = self._pool_factory()
        self._episodes.interrupt()
        self._closed = False
        self._generation += 1
        self._last_sequence = 0
        self._retry_at = 0.0
        self._failures = 0

    def observe(self, *, sequence: int, generation: int) -> None:
        if self._closed or generation != self._generation or sequence <= self._last_sequence:
            return
        self._last_sequence = sequence
        if self._task is not None and not self._task.done():
            return
        if time.monotonic() < self._retry_at:
            return
        future = self._inspection_future
        if future is not None and not future.done():
            return
        self._task = spawn_tracked_task(
            self._inspect(self._generation),
            name="storage-headroom-notifications",
            logger=self._logger,
            cancellation_binder=self._cancellation_binder,
            finalizer_tracker=self._finalizer_tracker,
            cancellation_id=create_system_id(
                subsystem="hardware_headroom",
                owner=str(self._generation),
                include_random_suffix=False,
            ),
            owner="hardware_storage_headroom",
        )

    def _retain_inspection(self, future: asyncio.Future[ManagedDiskHeadroom]) -> None:
        self._inspection_future = future
        future.add_done_callback(self._inspection_completed)

    def _inspection_completed(self, future: asyncio.Future[ManagedDiskHeadroom]) -> None:
        if self._closed and not future.cancelled():
            exception = future.exception()
            if exception is not None:
                log_exception(
                    self._logger,
                    exception,
                    message="Stopped storage inspection failed while finishing blocking work.",
                    operation=OPERATION_STORAGE_HEADROOM_LATE_FAILURE,
                    level="warning",
                )

    async def _apply_inspection(
        self, inspection: ManagedDiskHeadroom, acquired_monotonic: float
    ) -> None:
        self._episodes.observe(inspection.volumes, acquired_monotonic=acquired_monotonic)
        installation_mount_keys = inspection.installation_mount_keys
        if inspection.unavailable_paths:
            installation_mount_keys |= self._installation_mount_keys
        self._installation_mount_keys = installation_mount_keys
        await self._publish_storage_space_state()
        pending = self._episodes.pending()
        if pending:
            self._episodes.settle(
                await self._notifications.apply_storage_space_transitions(pending)
            )
            await self._publish_storage_space_state()

    async def _publish_storage_space_state(self) -> None:
        low = self.storage_space_low
        if low is not self._published_storage_space_low:
            await self._event_bus.publish(StorageSpaceStateChangedEvent(low=low))
            self._published_storage_space_low = low

    async def _inspect(self, generation: int) -> None:
        pool = self._pool
        if pool is None:
            raise StateError("Storage headroom pool is not initialized.")
        inspection: ManagedDiskHeadroom | None = None
        try:
            future = self._inspection_future
            if future is not None:
                self._inspection_future = None
                future.result()
            inspection = await run_bounded_blocking_call(
                pool,
                self._inspect_headroom,
                self._resolve_model_paths(),
                total_timeout_sec=LOCAL_IO_TIMEOUT_SEC,
                on_timeout=self._retain_inspection,
                on_cancelled=self._retain_inspection,
            )
            if (
                self._closed
                or generation != self._generation
                or not self._is_current_inspection(inspection, self._resolve_model_paths())
            ):
                return
            await self._apply_inspection(inspection, time.monotonic())
            if inspection.unavailable_paths:
                raise StateError(
                    "Could not inspect storage headroom for some managed paths.",
                    details={"unavailable_paths": list(inspection.unavailable_paths)},
                )
            self._failures = 0
            self._retry_at = 0.0
        except INSPECTION_FAILURES as exception:
            if inspection is None:
                self._episodes.interrupt()
            if self._inspection_future is not None and self._inspection_future.done():
                self._inspection_future = None
            self._retry_at = time.monotonic() + compute_exponential_backoff_seconds(
                self._failures,
                base_seconds=1.0,
                maximum_seconds=60.0,
                jitter_ratio=0.2,
            )
            self._failures += 1
            log_exception(
                self._logger,
                exception,
                message="Storage safety headroom inspection is degraded.",
                operation=OPERATION_STORAGE_HEADROOM,
                level="warning",
            )

    async def shutdown(self, *, timeout_sec: float = LOCAL_IO_TIMEOUT_SEC) -> None:
        self._closed = True
        deadline = deadline_after(timeout_sec)
        try:
            pending = await cancel_and_await([self._task], timeout_sec=deadline.remaining_seconds())
            if pending:
                raise ProcessError("Storage headroom notification work is still stopping.")
        finally:
            if self._pool is not None:
                shutdown_bounded_pool_executor(self._pool)
                self._pool = None
        future = self._inspection_future
        if future is not None:
            try:
                await asyncio.wait_for(asyncio.shield(future), timeout=deadline.remaining_seconds())
            except TimeoutError as exception:
                raise ProcessError(
                    "Storage headroom inspection remains owned while blocking work finishes."
                ) from exception
            finally:
                if future.done():
                    self._inspection_future = None
