"""SoAI - Database core factory helpers [backend/database/core/factory.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.config.protocols import ConfigProtocol
from core.database.protocols import DatabaseMetricsRecorderProtocol
from core.errors.exceptions import DatabaseQuiescenceError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.logging.protocols import StandardLogger
from core.tasks.type_catalog import TaskTypeCatalog
from database.core.core import DatabaseCore
from database.core.feature_gate import DatabaseFeatureGate
from database.core.manager_config import resolve_database_manager_settings
from database.core.paths import resolve_database_paths
from database.core.reader import DatabaseReader, DatabaseReaderDependencies
from database.core.vacuum_runtime import DatabaseVacuum, DatabaseVacuumDependencies
from database.core.writer import DatabaseWriter, DatabaseWriterDependencies

if TYPE_CHECKING:
    from core.hardware.protocols_storage import DiskSpaceReservationProviderProtocol
    from core.tasks.protocols import (
        TaskCancellationBinderProtocol,
        TaskFinalizerTrackerProtocol,
    )

__all__ = ("create_database_core",)

FACTORY_CLEANUP_EXCEPTIONS: tuple[type[BaseException], ...] = (
    asyncio.CancelledError,
    *HANDLED_RUNTIME_EXCEPTIONS,
)


async def create_database_core(
    *,
    config: ConfigProtocol,
    database_path: str,
    logger: StandardLogger,
    cancellation_binder: TaskCancellationBinderProtocol,
    finalizer_tracker: TaskFinalizerTrackerProtocol,
    metrics_recorder: DatabaseMetricsRecorderProtocol | None = None,
    task_catalog: TaskTypeCatalog,
    full_durability: bool = False,
    vacuum_reservation_provider: DiskSpaceReservationProviderProtocol | None = None,
) -> DatabaseCore:
    paths = resolve_database_paths(database_path)
    settings = resolve_database_manager_settings(config, logger=logger)
    feature_gate = DatabaseFeatureGate()
    writer = DatabaseWriter(
        DatabaseWriterDependencies(
            paths=paths,
            config=config,
            settings=settings,
            metrics_recorder=metrics_recorder,
            task_catalog=task_catalog,
            full_durability=full_durability,
        ),
    )
    cleanup = AsyncExitStack()
    quiescence_failure: DatabaseQuiescenceError | None = None

    async def retain_quiescence_failure(shutdown: Callable[[], Awaitable[None]]) -> None:
        nonlocal quiescence_failure
        try:
            await shutdown()
        except DatabaseQuiescenceError as failure:
            quiescence_failure = failure

    cleanup.push_async_callback(retain_quiescence_failure, writer.shutdown)
    try:
        await writer.initialize()
        reader = DatabaseReader(
            DatabaseReaderDependencies(
                paths=paths,
                writer=writer,
                connect_timeout=settings.sqlite_connect_timeout,
                max_pool_size=settings.read_pool_max_size,
                read_mmap_size_mb=settings.read_mmap_size_mb,
            ),
        )
        cleanup.push_async_callback(retain_quiescence_failure, reader.shutdown)
        vacuum = DatabaseVacuum(
            DatabaseVacuumDependencies(
                paths=paths,
                writer=writer,
                vacuum_interval_hours=settings.vacuum_interval_hours,
                cancellation_binder=cancellation_binder,
                finalizer_tracker=finalizer_tracker,
                reservation_provider=vacuum_reservation_provider,
            ),
        )
        cleanup.push_async_callback(retain_quiescence_failure, vacuum.shutdown)
        result = DatabaseCore(
            reader=reader,
            writer=writer,
            vacuum=vacuum,
            features=feature_gate,
        )
    except FACTORY_CLEANUP_EXCEPTIONS as exception:
        try:
            await uncancel_then_cleanup(cleanup.aclose(), retain_resources_until_complete=True)
        finally:
            if quiescence_failure is not None:
                raise quiescence_failure from exception
        raise
    cleanup.pop_all()
    return result
