"""SoAI - Stale/orphan orchestrated task recovery loop [backend/orchestrator/control/stale_task_recovery.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from core.errors.exception_logging import log_exception
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.logging.rate_limited_logger import RateLimitedLogger
from core.logging.trace import get_logger
from core.metrics.keyspace_paths_orchestrator import (
    ORCHESTRATOR_GAUGE_TERMINAL_IMAGE_RECOVERY_DEGRADED,
)
from core.studio.image_terminal_result import ImageTerminalResult
from core.tasks.periodic import run_periodic_task, wait_for_periodic_tick
from core.tasks.task import Task
from core.timing.constants import (
    BACKGROUND_TIMEOUT_SEC,
    LOCAL_IO_TIMEOUT_SEC,
    LONG_REQUEST_TIMEOUT_SEC,
)
from core.timing.epoch import epoch_ms
from core.timing.retry_backoff import compute_exponential_backoff_seconds
from orchestrator.control.task_recovery_actions import (
    durably_requeue_and_refresh_task,
    recover_cancelled_task_without_context,
    recover_failed_task_without_context,
    recover_interrupted_studio_output,
)
from orchestrator.control.task_recovery_dependencies import (
    OrchestratedTaskRecoveryDependencies,
)
from orchestrator.control.task_recovery_policy import (
    is_stale_orphan_recoverable,
    resolve_stale_recovery_interval_seconds,
)
from orchestrator.control.task_recovery_resolver import OrchestratedTaskRecoveryResolver

if TYPE_CHECKING:
    from core.metrics.protocols import MetricsRecorderProtocol

__all__ = ("OrchestratedStaleTaskRecovery",)

LOGGER_NAME = "SoAI.orchestrator.control.stale_task_recovery"
OPERATION = "orchestrator.control.task_recovery"
TERMINAL_IMAGE_RECOVERY_BATCH_SIZE = 4
TERMINAL_IMAGE_RECOVERY_RETRY_LIMIT = 4


class OrchestratedStaleTaskRecovery:
    def __init__(self, deps: OrchestratedTaskRecoveryDependencies) -> None:
        self._deps = deps
        self._resolver = OrchestratedTaskRecoveryResolver(deps)

    async def recovery_loop(self) -> None:
        logger = get_logger(LOGGER_NAME)
        interval_seconds = resolve_stale_recovery_interval_seconds(
            self._deps.task_registry.stuck_task_timeout_ms,
        )
        await run_periodic_task(
            self._deps.task_registry.shutdown_event,
            interval_seconds,
            self._run_recovery_pass,
            logger=logger,
            task_name="orchestrated_task_recovery",
        )

    async def terminal_image_recovery_loop(
        self, shutdown_event: asyncio.Event, metrics: MetricsRecorderProtocol
    ) -> None:
        after_task_id = ""
        sweep_degraded = False
        retry_attempt = 0
        diagnostics = RateLimitedLogger(interval_seconds=BACKGROUND_TIMEOUT_SEC)
        while not shutdown_event.is_set():
            try:
                after_task_id, degraded = await self.recover_terminal_image_batch(
                    after_task_id=after_task_id, diagnostics=diagnostics
                )
            except RECOVERABLE_EXCEPTIONS as failure:
                emit, suppressed = diagnostics.should_emit()
                if emit:
                    log_exception(
                        get_logger(LOGGER_NAME),
                        failure,
                        message="Terminal image recovery could not read its pending work.",
                        operation=OPERATION,
                        details={"suppressed": suppressed},
                        level="warning",
                    )
                sweep_degraded = True
                retry_attempt = min(retry_attempt + 1, TERMINAL_IMAGE_RECOVERY_RETRY_LIMIT)
                delay = self._terminal_recovery_retry_delay(retry_attempt)
            else:
                sweep_degraded = sweep_degraded or degraded
                if after_task_id:
                    delay = LOCAL_IO_TIMEOUT_SEC
                else:
                    metrics.set_gauge(
                        *ORCHESTRATOR_GAUGE_TERMINAL_IMAGE_RECOVERY_DEGRADED,
                        value=float(sweep_degraded),
                    )
                    retry_attempt = (
                        min(retry_attempt + 1, TERMINAL_IMAGE_RECOVERY_RETRY_LIMIT)
                        if sweep_degraded
                        else 0
                    )
                    delay = self._terminal_recovery_retry_delay(retry_attempt)
                    sweep_degraded = False
            if sweep_degraded:
                metrics.set_gauge(*ORCHESTRATOR_GAUGE_TERMINAL_IMAGE_RECOVERY_DEGRADED, value=1)
            if not await wait_for_periodic_tick(stop_event=shutdown_event, interval_seconds=delay):
                return

    async def recover_terminal_image_batch(
        self, *, after_task_id: str, diagnostics: RateLimitedLogger
    ) -> tuple[str, bool]:
        registry = self._deps.task_registry
        task_ids = await registry.database_tasks.query_unsettled_terminal_image_task_ids(
            after_task_id=after_task_id, limit=TERMINAL_IMAGE_RECOVERY_BATCH_SIZE
        )
        degraded = False
        for task_id in task_ids:
            try:
                task = await registry.get(task_id, force_refresh=True)
                if task is None or not task.status.is_terminal():
                    continue
                await self._deps.outcomes.settle_interrupted_image_resources(task)
                current = await registry.get(task_id, force_refresh=True)
                if current is not None:
                    degraded = degraded or not ImageTerminalResult.from_dict(current.result).settled
            except RECOVERABLE_EXCEPTIONS as failure:
                emit, suppressed = diagnostics.should_emit()
                if emit:
                    log_exception(
                        get_logger(LOGGER_NAME),
                        failure,
                        message="Terminal image cleanup remains pending and will be retried.",
                        operation=OPERATION,
                        details={"task_id": task_id, "suppressed": suppressed},
                        level="warning",
                    )
                degraded = True
        return (
            task_ids[-1] if len(task_ids) == TERMINAL_IMAGE_RECOVERY_BATCH_SIZE else "",
            degraded,
        )

    @staticmethod
    def _terminal_recovery_retry_delay(attempt: int) -> float:
        return compute_exponential_backoff_seconds(
            attempt,
            base_seconds=BACKGROUND_TIMEOUT_SEC,
            maximum_seconds=LONG_REQUEST_TIMEOUT_SEC,
            jitter_ratio=0.1,
        )

    async def _recover_orphaned_task(self, task: Task, *, prefetched_task_ids: set[str]) -> bool:
        logger = get_logger(LOGGER_NAME)
        if task.status.is_terminal():
            return False
        context = task.orchestration_context
        if context is None:
            if task.cancellation_requested_at_ms is not None:
                reason = await self._resolver.resolve_cancellation_reason(task)
                recovered = await recover_cancelled_task_without_context(
                    self._deps,
                    self._resolver,
                    task,
                    reason,
                )
                if not recovered:
                    return False
                logger.warning(
                    "Cancelled orphaned orchestrated task without orchestration context: %s",
                    task.task_id,
                )
            else:
                reason = "Task lost orchestration context while still active."
                recovered = await recover_failed_task_without_context(
                    self._deps,
                    self._resolver,
                    task,
                    error_message=reason,
                    status_message=reason,
                )
                if not recovered:
                    return False
                logger.warning(
                    "Failed orphaned orchestrated task without orchestration context: %s",
                    task.task_id,
                )
            return True
        tracking_id = context.tracking_id
        if tracking_id and await self._deps.active_inferences.is_tracking_id_active(tracking_id):
            return False
        if await self._deps.queue.tracking.has_task_ownership(task):
            return False
        if task.cancellation_requested_at_ms is not None:
            reason = await self._resolver.resolve_cancellation_reason(task)
            await self._deps.outcomes.cancel_task(task, reason)
            logger.warning("Cancelled orphaned orchestrated task %s.", task.task_id)
            return True
        if (
            context.translation_checkpoint is not None
            and not context.translation_checkpoint.can_replay
        ):
            await self._deps.inference_executor.reconcile_translation(task)
            return True
        prefetched = task.task_id in prefetched_task_ids
        if not prefetched and not is_stale_orphan_recoverable(
            task,
            stuck_task_timeout_ms=self._deps.task_registry.stuck_task_timeout_ms,
            current_epoch_ms=epoch_ms(),
        ):
            return False
        if await recover_interrupted_studio_output(self._deps, task):
            return True
        if prefetched:
            status_message = "Requeued after stranded durable prefetch"
            failure_message = "Failed to requeue stranded prefetched orchestrated task."
            terminal_message = "Task could not be requeued after stranded durable prefetch."
            description = "stranded prefetched"
        else:
            status_message = "Requeued after losing orchestrator ownership"
            failure_message = "Failed to requeue stale orchestrated task after losing ownership."
            terminal_message = "Task timed out after losing orchestrator ownership."
            description = "stale orphaned"
        requeued = await durably_requeue_and_refresh_task(
            self._deps,
            task,
            logger=logger,
            operation=OPERATION,
            status_message=status_message,
            failure_message=failure_message,
        )
        if not requeued:
            await self._deps.outcomes.fail_task(task, terminal_message, allow_failover=False)
        logger.warning(
            "%s %s orchestrated task %s.",
            "Requeued" if requeued else "Failed",
            description,
            task.task_id,
        )
        return True

    async def _run_recovery_pass(self) -> None:
        logger = get_logger(LOGGER_NAME)
        recovered = 0
        tasks = await self._resolver.query_active_orchestrated_tasks()
        prefetched_task_ids = set(
            await self._deps.task_registry.database_tasks.query_prefetched_orchestrated_task_ids(),
        )
        for task in tasks:
            try:
                if await self._recover_orphaned_task(task, prefetched_task_ids=prefetched_task_ids):
                    recovered += 1
            except RECOVERABLE_EXCEPTIONS as exception:
                log_exception(
                    logger,
                    exception,
                    message="Failed to recover orphaned orchestrated task.",
                    operation=OPERATION,
                    details={"task_id": task.task_id},
                    level="warning",
                )
        if recovered > 0:
            logger.warning("Recovered %d orphaned orchestrated task(s).", recovered)
