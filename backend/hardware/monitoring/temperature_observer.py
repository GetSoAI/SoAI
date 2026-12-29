"""SoAI - Bounded GPU alert persistence owned by hardware monitoring [backend/hardware/monitoring/temperature_observer.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import uuid

from core.concurrency.task_groups import cancel_and_await
from core.errors.exception_logging import log_exception
from core.errors.exceptions import ProcessError, StateError, ValidationError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.hardware.device_display_name import build_device_display_name
from core.hardware.gpu_temperature_episodes import (
    GPUTemperatureEpisodes,
    GPUTemperaturePersistenceOutcome,
    GPUTemperatureSample,
)
from core.logging.protocols import LoggerProtocol
from core.logging.rate_limited_logger import RateLimitedLogger
from core.notifications.protocols_database import DatabaseNotificationsProtocol
from core.runtime.soai_identifiers import create_system_id
from core.tasks.protocols import TaskCancellationBinderProtocol, TaskFinalizerTrackerProtocol
from core.tasks.supervised_task_spawner import spawn_supervised_tracked_task
from core.types.json import JSONDict
from hardware.gpu_inventory.identity import snapshot_gpu_entries
from hardware.manager.component_observations import is_current_observation_sample

__all__ = ("GPUTemperatureObserver",)

OPERATION_HARDWARE_TEMPERATURE_OBSERVATION = "hardware.temperature_observation"


class GPUTemperatureObserver:
    def __init__(
        self,
        *,
        notifications: DatabaseNotificationsProtocol,
        logger: LoggerProtocol,
        cancellation_binder: TaskCancellationBinderProtocol,
        finalizer_tracker: TaskFinalizerTrackerProtocol,
        cadence_seconds: float,
    ) -> None:
        self._notifications = notifications
        self._logger = logger
        self._cancellation_binder = cancellation_binder
        self._finalizer_tracker = finalizer_tracker
        self._maximum_gap = max(0.001, cadence_seconds) * 3.0
        self._episodes = GPUTemperatureEpisodes()
        self._generation = uuid.uuid4().hex
        self._registered = False
        self._observation_diagnostics = RateLimitedLogger(interval_seconds=60.0)
        self._closed = False
        self._task: asyncio.Task[None] | None = None

    def observe(self, snapshot: JSONDict, *, sequence: int, acquired_monotonic: float) -> None:
        if self._closed:
            return
        samples: dict[str, GPUTemperatureSample] = {}
        for entry in snapshot_gpu_entries(snapshot):
            device_id = entry.get("device_id")
            if not isinstance(device_id, str) or not device_id.strip():
                continue
            metadata = entry.get("telemetry_observation")
            try:
                fresh = isinstance(metadata, dict) and is_current_observation_sample(
                    metadata, snapshot.get("timestamp_ms")
                )
            except (ValidationError, StateError) as exception:
                fresh = False
                emit, _suppressed = self._observation_diagnostics.should_emit()
                if emit:
                    log_exception(
                        self._logger,
                        exception,
                        message="GPU alert telemetry is unavailable; cooling confirmation was interrupted.",
                        operation=OPERATION_HARDWARE_TEMPERATURE_OBSERVATION,
                        level="warning",
                    )
            observed_at = metadata.get("observed_at_ms") if isinstance(metadata, dict) else None
            temperature = entry.get("temperature")
            samples[device_id] = GPUTemperatureSample(
                device_id=device_id,
                label=build_device_display_name(entry.get("name")) or device_id,
                temperature=(
                    float(temperature)
                    if isinstance(temperature, int | float) and not isinstance(temperature, bool)
                    else None
                ),
                observed_at_ms=(
                    observed_at
                    if isinstance(observed_at, int) and not isinstance(observed_at, bool)
                    else None
                ),
                fresh=fresh,
            )
        self._episodes.observe(
            tuple(samples.values()),
            sequence=sequence,
            acquired_monotonic=acquired_monotonic,
            maximum_gap_seconds=self._maximum_gap,
        )
        if self._episodes.has_pending() and (self._task is None or self._task.done()):
            self._task = spawn_supervised_tracked_task(
                self._persist,
                name="gpu-temperature-notifications",
                logger=self._logger,
                cancellation_binder=self._cancellation_binder,
                finalizer_tracker=self._finalizer_tracker,
                cancellation_id=create_system_id(
                    subsystem="hardware_temperature",
                    owner=self._generation,
                    include_random_suffix=False,
                ),
                owner="hardware_temperature_notifications",
            )

    def interrupt(self, *, sequence: int, acquired_monotonic: float) -> None:
        if not self._closed:
            self._episodes.observe(
                (),
                sequence=sequence,
                acquired_monotonic=acquired_monotonic,
                maximum_gap_seconds=self._maximum_gap,
            )

    async def _persist(self) -> None:
        if self._closed:
            return
        transitions = self._episodes.pending()
        if not transitions:
            return
        try:
            if not self._registered:
                await self._notifications.register_gpu_temperature_observer(self._generation)
                self._registered = True
            while transitions and not self._closed:
                for transition in transitions:
                    outcome = await self._notifications.apply_gpu_temperature_transition(
                        self._generation, transition
                    )
                    if outcome is GPUTemperaturePersistenceOutcome.RETIRED:
                        self._closed = True
                        for pending in transitions:
                            self._episodes.settle(pending, committed=False)
                        return
                    self._episodes.settle(
                        transition,
                        committed=True,
                        notification_settled=outcome is GPUTemperaturePersistenceOutcome.SETTLED,
                    )
                transitions = self._episodes.pending()
        except HANDLED_RUNTIME_EXCEPTIONS:
            for transition in transitions:
                self._episodes.settle(transition, committed=False)
            raise
        except asyncio.CancelledError:
            for transition in transitions:
                self._episodes.settle(transition, committed=False)
            raise

    @property
    def shutdown_complete(self) -> bool:
        return self._closed and (self._task is None or self._task.done())

    async def shutdown(self, *, timeout_sec: float = 5.0) -> None:
        self._closed = True
        pending = await cancel_and_await([self._task], timeout_sec=timeout_sec)
        if pending:
            raise ProcessError("GPU temperature notification work is still stopping.")
