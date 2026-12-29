"""SoAI - Pool-owned notification observation order and execution provenance [backend/orchestrator/model_pool_notifications.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, replace

from core.errors.error_types import ErrorType
from core.errors.exception_logging import log_exception
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.logging.rate_limited_logger import RateLimitedLogger
from core.logging.trace import get_logger
from core.notifications.admin_alert_identity import build_admin_alert_id
from core.notifications.model_pool_observations import (
    POOL_OPERATIONAL_ERROR_TYPES,
    ModelPoolObservation,
)
from core.notifications.protocols_database import DatabaseNotificationsProtocol
from core.orchestrator.routing_config import RoutingConfigHolder, VirtualModelConfig
from core.serialization.json import serialize_json_compact_stable_strict
from core.tasks.task import Task

__all__ = ("ModelPoolNotifications",)

LOGGER_NAME = "SoAI.orchestrator.model_pool_notifications"
OPERATION_POOL_NOTIFICATIONS = "orchestrator.pool_notifications"
DEGRADED_MESSAGE = "Model pool notifications are degraded; routing remains active."


@dataclass(frozen=True, slots=True)
class _ExecutionStart:
    tracking_id: str
    execution_generation: int
    configuration_identity: str
    sequence: int
    terminal_observation: ModelPoolObservation | None = None


class ModelPoolNotifications:
    def __init__(
        self, *, notifications: DatabaseNotificationsProtocol, routing_config: RoutingConfigHolder
    ) -> None:
        self._notifications = notifications
        self._routing_config = routing_config
        self._generation = uuid.uuid4().hex
        self._sequence = 0
        self._registered = False
        self._registration_lock = asyncio.Lock()
        self._routing_lock = asyncio.Lock()
        self._pending_routing: dict[str, ModelPoolObservation] = {}
        self._executions: dict[str, _ExecutionStart] = {}
        self._configurations: dict[str, str] = {}
        self._pending_retirements: dict[str, ModelPoolObservation] = {}
        self._diagnostics = RateLimitedLogger(interval_seconds=60.0)
        self._logger = get_logger(LOGGER_NAME)

    async def prepare(self) -> None:
        if self._registered:
            return
        async with self._registration_lock:
            if self._registered:
                return
            try:
                await self._notifications.register_model_pool_observer(self._generation)
                self._registered = True
            except RECOVERABLE_EXCEPTIONS as exception:
                emit, _suppressed = self._diagnostics.should_emit()
                if emit:
                    log_exception(
                        self._logger,
                        exception,
                        message=DEGRADED_MESSAGE,
                        operation=OPERATION_POOL_NOTIFICATIONS,
                        level="warning",
                    )

    async def _persist_observation(self, observation: ModelPoolObservation) -> bool:
        try:
            await self._notifications.apply_model_pool_observation(observation)
            return True
        except RECOVERABLE_EXCEPTIONS as exception:
            emit, _suppressed = self._diagnostics.should_emit()
            if emit:
                log_exception(
                    self._logger,
                    exception,
                    message=DEGRADED_MESSAGE,
                    operation=OPERATION_POOL_NOTIFICATIONS,
                    level="warning",
                )
            return False

    def _configuration(self, name: str) -> VirtualModelConfig | None:
        return next(
            (
                pool
                for pool in self._routing_config.routing_config.virtual_models
                if pool.name == name and pool.is_enabled and pool.models
            ),
            None,
        )

    @staticmethod
    def _configuration_identity(pool: VirtualModelConfig) -> str:
        parts = [pool.name, pool.strategy, str(pool.last_modified_at_ms)]
        for member in pool.models:
            parts.extend(
                (member.universal_id, serialize_json_compact_stable_strict(member.parameters))
            )
        return build_admin_alert_id("pool_configuration", tuple(parts))

    def begin_execution(self, task: Task) -> None:
        context = task.orchestration_context
        if not self._registered or context is None or not context.virtual_model_name:
            return
        pool = self._configuration(context.virtual_model_name)
        if pool is None:
            return
        identity = self._configuration_identity(pool)
        existing = self._executions.get(task.task_id)
        if (
            existing is not None
            and existing.tracking_id == context.tracking_id
            and existing.execution_generation == context.execution_generation
            and existing.configuration_identity == identity
        ):
            return
        self._sequence += 1
        if pool.name not in self._configurations:
            self._configurations[pool.name] = identity
        self._executions[task.task_id] = _ExecutionStart(
            context.tracking_id, context.execution_generation, identity, self._sequence
        )

    def capture_outcome(
        self,
        task: Task,
        *,
        success: bool,
        error_type: ErrorType | None = None,
    ) -> ModelPoolObservation | None:
        context = task.orchestration_context
        started = self._executions.get(task.task_id)
        if context is None or started is None or not context.virtual_model_name:
            return None
        if (
            started.tracking_id != context.tracking_id
            or started.execution_generation != context.execution_generation
        ):
            return None
        pool = self._configuration(context.virtual_model_name)
        if pool is None or self._configuration_identity(pool) != started.configuration_identity:
            self._executions.pop(task.task_id)
            return None
        operational_failure = (
            error_type in POOL_OPERATIONAL_ERROR_TYPES and len(context.execution_universal_ids) <= 1
        )
        if started.terminal_observation is not None:
            expected_outcome = "executed" if success else "exhausted"
            return (
                started.terminal_observation
                if started.terminal_observation.outcome == expected_outcome
                and (success or operational_failure)
                else None
            )
        if not success and not operational_failure:
            self._executions.pop(task.task_id)
            return None
        self._sequence += 1
        observation = ModelPoolObservation(
            pool_id=pool.name,
            configuration_identity=started.configuration_identity,
            source_generation=self._generation,
            sequence=self._sequence,
            outcome="executed" if success else "exhausted",
            execution_started_sequence=started.sequence if success else None,
            task_id=task.task_id,
        )
        self._executions[task.task_id] = replace(started, terminal_observation=observation)
        return observation

    def discard_terminal_task(self, task_id: str) -> None:
        self._executions.pop(task_id, None)

    def complete_execution(self, task: Task) -> None:
        started = self._executions.get(task.task_id)
        context = task.orchestration_context
        if (
            started is not None
            and context is not None
            and started.tracking_id == context.tracking_id
            and started.execution_generation == context.execution_generation
        ):
            self._executions.pop(task.task_id)

    def capture_routing(self, pool_name: str) -> ModelPoolObservation | None:
        pool = self._configuration(pool_name)
        if not self._registered or pool is None:
            return None
        identity = self._configuration_identity(pool)
        if pool_name not in self._configurations:
            self._configurations[pool_name] = identity
        self._sequence += 1
        return ModelPoolObservation(
            pool_name, identity, self._generation, self._sequence, "exhausted"
        )

    async def record_routing(self, observation: ModelPoolObservation) -> None:
        async with self._routing_lock:
            pool = self._configuration(observation.pool_id)
            if (
                pool is None
                or self._configuration_identity(pool) != observation.configuration_identity
            ):
                self._pending_routing.pop(observation.pool_id, None)
                return
            pending = self._pending_routing.get(observation.pool_id)
            observations = (
                (pending, observation)
                if pending is not None and pending != observation
                else (observation,)
            )
            for current in observations:
                if current.configuration_identity != observation.configuration_identity:
                    continue
                self._pending_routing[observation.pool_id] = current
                if not await self._persist_observation(current):
                    return
            self._pending_routing.pop(observation.pool_id, None)

    async def retire_changed_configurations(self) -> None:
        for name, previous in tuple(self._configurations.items()):
            pool = self._configuration(name)
            current = self._configuration_identity(pool) if pool is not None else "retired"
            if current == previous:
                continue
            observation = self._pending_retirements.get(name)
            if observation is None:
                self._sequence += 1
                observation = ModelPoolObservation(
                    name, current, self._generation, self._sequence, "retired"
                )
                self._pending_retirements[name] = observation
            if self._registered and not await self._persist_observation(observation):
                continue
            self._pending_retirements.pop(name, None)
            self._pending_routing.pop(name, None)
            if pool is None:
                self._configurations.pop(name, None)
            else:
                self._configurations[name] = current
        current_identities = set(self._configurations.values())
        self._executions = {
            task_id: started
            for task_id, started in self._executions.items()
            if started.configuration_identity in current_identities
        }
