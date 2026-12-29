"""SoAI - Owned offline database and finalizer shutdown [backend/app/cli/offline_database.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.concurrency.cancellation_cleanup import wait_for_task_completion
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.database.protocols import DatabaseCoreProtocol
from core.errors.exceptions import DatabaseQuiescenceError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.logging.protocols import LoggerProtocol
from core.tasks.protocols import TaskFinalizerTrackerProtocol
from core.timing.constants import BACKGROUND_TIMEOUT_SEC


async def _shutdown_components(
    core: DatabaseCoreProtocol,
    finalizer_tracker: TaskFinalizerTrackerProtocol,
    logger: LoggerProtocol,
) -> tuple[Exception, ...]:
    failures: list[Exception] = []
    for shutdown in (core.vacuum.shutdown, core.reader.shutdown, core.writer.shutdown):
        try:
            await shutdown()
        except HANDLED_RUNTIME_EXCEPTIONS as exception:
            failures.append(exception)
    if not await finalizer_tracker.await_all_finalizers(
        timeout=BACKGROUND_TIMEOUT_SEC, logger=logger
    ):
        raise DatabaseQuiescenceError(
            "Offline database finalizers did not finish; retain all ownership barriers."
        )
    for failure in failures:
        if isinstance(failure, DatabaseQuiescenceError):
            raise failure
    return tuple(failures)


async def close_offline_database(
    core: DatabaseCoreProtocol,
    *,
    finalizer_tracker: TaskFinalizerTrackerProtocol,
    logger: LoggerProtocol,
) -> tuple[Exception, ...]:
    cleanup = create_ephemeral_task(
        _shutdown_components(core, finalizer_tracker, logger),
        name="offline-database-shutdown",
        log_exceptions=False,
    )
    await wait_for_task_completion(cleanup, retain_resources_until_complete=True)
    return cleanup.result()


__all__ = ("close_offline_database",)
