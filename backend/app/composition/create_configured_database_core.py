"""SoAI - Configured database core creation [backend/app/composition/create_configured_database_core.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from core.config.protocols import ConfigProtocol
from core.errors.exceptions import StateError, ValidationError
from core.logging.protocols import TraceLogger
from core.plugins.protocols_instance import FilesProtocol
from core.state.errors import DatabaseMissingError, DatabaseUnavailableError
from core.tasks.protocols import (
    TaskCancellationBinderProtocol,
    TaskFinalizerTrackerProtocol,
)
from core.tasks.type_catalog import TaskTypeCatalog
from database.core.core import DatabaseCore
from database.core.factory import create_database_core
from database.core.paths import resolve_database_paths
from database.migrations.runtime import validate_initialized_database_path

if TYPE_CHECKING:
    from core.hardware.protocols_storage import DiskSpaceReservationProviderProtocol

__all__ = ("create_configured_database_core", "require_configured_database_state")


def _resolve_configured_database_path(config: ConfigProtocol, files: FilesProtocol) -> str:
    database_path_value = config.get_str("DATA.DATABASE.PATHS.SYSTEM_DB")
    if not database_path_value:
        raise ValidationError("DATA.DATABASE.PATHS.SYSTEM_DB must be configured.")
    return files.resolve_path(database_path_value)


def require_configured_database_state(config: ConfigProtocol, files: FilesProtocol) -> None:
    paths = resolve_database_paths(_resolve_configured_database_path(config, files))
    if paths.is_shared_memory_mode:
        return
    if not os.path.lexists(paths.db_path):
        raise DatabaseMissingError(
            "The configured SoAI database is missing. Restore a verified backup before starting an existing installation. For a new installation, run the SoAI installer.",
            details={"database_path": paths.db_path},
        )
    try:
        validate_initialized_database_path(paths.db_path)
    except StateError as exception:
        raise DatabaseUnavailableError("Database initialization failed.") from exception


async def create_configured_database_core(
    *,
    config: ConfigProtocol,
    files: FilesProtocol,
    logger: TraceLogger,
    cancellation_binder: TaskCancellationBinderProtocol,
    finalizer_tracker: TaskFinalizerTrackerProtocol,
    task_catalog: TaskTypeCatalog,
    vacuum_reservation_provider: DiskSpaceReservationProviderProtocol,
) -> DatabaseCore:
    return await create_database_core(
        config=config,
        database_path=_resolve_configured_database_path(config, files),
        logger=logger,
        cancellation_binder=cancellation_binder,
        finalizer_tracker=finalizer_tracker,
        metrics_recorder=None,
        task_catalog=task_catalog,
        vacuum_reservation_provider=vacuum_reservation_provider,
    )
