"""SoAI - Retry interrupted Files image captures [backend/app/background/image_capture_recovery.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections import deque
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.cancellation import CancellationToken
from core.concurrency.context import create_system_cancellation_id
from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import SoAIError, StateError
from core.logging.rate_limited_logger import RateLimitedLogger
from core.metrics.keyspace_paths_orchestrator import (
    ORCHESTRATOR_GAUGE_IMAGE_CAPTURE_RECOVERY_PENDING,
)
from core.tasks.periodic import wait_for_periodic_tick
from core.timing.constants import (
    BACKGROUND_TIMEOUT_SEC,
    LOCAL_IO_TIMEOUT_SEC,
    LONG_REQUEST_TIMEOUT_SEC,
)
from core.timing.retry_backoff import compute_exponential_backoff_seconds
from features.file_explorer.image_capture_recovery import (
    discard_relocated_writes,
    list_interrupted_image_captures,
    recover_staged_image_capture,
)

if TYPE_CHECKING:
    from app.types_application import ApplicationContext

__all__ = ("recover_image_capture", "run_image_capture_recovery")

OPERATION = "file_explorer.image_capture_recovery"
_BATCH_SIZE = 4
_RETRY_LIMIT = 4


async def recover_image_capture(context: ApplicationContext, name: str) -> None:
    deadline = deadline_after(LOCAL_IO_TIMEOUT_SEC)
    cancellation = CancellationToken(create_system_cancellation_id("image-capture-recovery"))
    pool = context.api_runtime_singletons.file_content_pool
    storage = context.services.storage

    def cancel_recovery() -> None:
        cancellation.cancel("Image capture recovery cancelled.")

    files = partial(
        run_joined_thread_call,
        pool=pool,
        admission_deadline=deadline,
        on_cancel=cancel_recovery,
        retain_resources_until_complete=True,
    )
    async with asyncio.timeout_at(deadline.deadline_monotonic), storage.image_assets_lease():
        relocated = await files(
            recover_staged_image_capture,
            storage.image_storage_paths,
            name,
            deadline,
            cancellation,
            task_name="reconcile-image-capture-files",
        )
        if relocated is None:
            storage.image_storage_paths.finish_capture_recovery(name)
            return
        journal, receipts = relocated
        adopted = (
            await context.services.databases.studio_admissions.private_image_receipts_are_adopted(
                receipts
            )
        )
        if adopted:
            if journal.writes:
                raise StateError("An adopted private image has unresolved write ownership.")
        else:
            await files(
                discard_relocated_writes,
                journal,
                deadline,
                cancellation,
                task_name="reconcile-image-capture-pending-writes",
            )
            released = await storage.image_private_cleanup(
                receipts,
                frozenset(),
                pool=pool,
                deadline=deadline,
                cancellation=cancellation,
            )
            if released.failure is not None:
                raise released.failure
        await files(journal.complete, task_name="retire-recovered-image-capture")
        storage.image_storage_paths.finish_capture_recovery(name)


async def _list_interrupted_captures(context: ApplicationContext) -> tuple[str, ...]:
    deadline = deadline_after(LOCAL_IO_TIMEOUT_SEC)
    cancellation = CancellationToken(create_system_cancellation_id("list-image-captures"))
    async with asyncio.timeout_at(deadline.deadline_monotonic):
        return await run_joined_thread_call(
            list_interrupted_image_captures,
            context.services.storage.image_storage_paths,
            deadline,
            cancellation,
            task_name="list-interrupted-image-captures",
            pool=context.api_runtime_singletons.file_content_pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
        )


async def run_image_capture_recovery(context: ApplicationContext) -> None:
    shutdown = context.runtime.shutdown_event
    metrics = context.services.infrastructure.metrics_manager
    logger = context.logging.logger
    diagnostics = RateLimitedLogger(interval_seconds=BACKGROUND_TIMEOUT_SEC)
    remaining: deque[str] = deque()
    retry_attempt = 0
    failed = False

    while not shutdown.is_set():
        if not remaining:
            failed = False
            try:
                remaining.extend(await _list_interrupted_captures(context))
            except (SoAIError, OSError) as exception:
                failed = True
                emit, suppressed = diagnostics.should_emit()
                if emit:
                    log_handled_exception(
                        logger,
                        exception,
                        message="Private image captures could not be listed and will be retried.",
                        operation=OPERATION,
                        details={"suppressed": suppressed},
                        level="warning",
                    )
        for _ in range(min(_BATCH_SIZE, len(remaining))):
            if shutdown.is_set():
                return
            name = remaining.popleft()
            try:
                await recover_image_capture(context, name)
            except (SoAIError, OSError) as exception:
                failed = True
                emit, suppressed = diagnostics.should_emit()
                if emit:
                    log_handled_exception(
                        logger,
                        exception,
                        message="A private image capture remains pending and will be retried.",
                        operation=OPERATION,
                        details={"capture_id": name, "suppressed": suppressed},
                        level="warning",
                    )
        metrics.set_gauge(
            *ORCHESTRATOR_GAUGE_IMAGE_CAPTURE_RECOVERY_PENDING,
            value=float(bool(remaining) or failed),
        )
        delay: float = LOCAL_IO_TIMEOUT_SEC
        if not remaining:
            retry_attempt = min(retry_attempt + 1, _RETRY_LIMIT) if failed else 0
            delay = compute_exponential_backoff_seconds(
                retry_attempt,
                base_seconds=BACKGROUND_TIMEOUT_SEC,
                maximum_seconds=LONG_REQUEST_TIMEOUT_SEC,
                jitter_ratio=0.1,
            )
        if not await wait_for_periodic_tick(stop_event=shutdown, interval_seconds=delay):
            return
