"""SoAI - File services dependency contracts [backend/files/dependencies.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.config.protocols import ConfigProtocol
from core.database.protocols import DatabaseOperationStatusProtocol
from core.di.validation import require_dependencies
from core.events.protocols import EventBusProtocol
from core.files.protocols import DatabaseFilesProtocol
from core.hardware.protocols_storage import StorageManagerProtocol
from core.tasks.protocols import (
    CancellationCoordinatorProtocol,
    CancellationEventBusProtocol,
    CancellationHistoryProtocol,
    TaskCancellationBinderProtocol,
    TaskRegistryProtocol,
    TokenCollectionProtocol,
)

if TYPE_CHECKING:
    from core.concurrency.protocols import AsyncLockRegistryProtocol
    from core.files.protocols_explorer import FileExplorerCoreProtocol
    from core.tool_calls.protocols import DatabaseToolCallsProtocol
    from files.conversion_input import ConversionInputCatalog
    from files.parsers.document_conversion import DocumentConversionResources

__all__ = ("FileConversionServiceDependencies", "FileManagerDependencies")


@dataclass(frozen=True, slots=True)
class FileManagerDependencies:
    protected_paths: tuple[str, ...]
    config: ConfigProtocol
    database_files: DatabaseFilesProtocol
    database_operation_status: DatabaseOperationStatusProtocol
    storage_manager: StorageManagerProtocol
    event_bus: EventBusProtocol
    shutdown_event: asyncio.Event
    storage_root: str
    perform_startup_cleanup: bool
    reconciliation_concurrency: int
    file_content_pool: BoundedBlockingPool
    directory_scan_timeout_seconds: float
    cancellation_coordinator: CancellationCoordinatorProtocol
    cancellation_history: CancellationHistoryProtocol
    cancellation_event_bus: CancellationEventBusProtocol
    token_collection: TokenCollectionProtocol
    cancellation_binder: TaskCancellationBinderProtocol
    task_registry: TaskRegistryProtocol

    def __post_init__(self) -> None:
        require_dependencies(
            owner="FileManagerDependencies",
            protected_paths=self.protected_paths,
            cancellation_binder=self.cancellation_binder,
            cancellation_coordinator=self.cancellation_coordinator,
            cancellation_event_bus=self.cancellation_event_bus,
            cancellation_history=self.cancellation_history,
            config=self.config,
            database_files=self.database_files,
            database_operation_status=self.database_operation_status,
            storage_manager=self.storage_manager,
            directory_scan_timeout_seconds=self.directory_scan_timeout_seconds,
            event_bus=self.event_bus,
            file_content_pool=self.file_content_pool,
            perform_startup_cleanup=self.perform_startup_cleanup,
            reconciliation_concurrency=self.reconciliation_concurrency,
            shutdown_event=self.shutdown_event,
            storage_root=self.storage_root,
            task_registry=self.task_registry,
            token_collection=self.token_collection,
        )


@dataclass(frozen=True, slots=True)
class FileConversionServiceDependencies:
    explorer: FileExplorerCoreProtocol
    inputs: ConversionInputCatalog
    database_operation_status: DatabaseOperationStatusProtocol
    documents: DocumentConversionResources
    registry: TaskRegistryProtocol
    binder: TaskCancellationBinderProtocol
    database_tool_calls: DatabaseToolCallsProtocol
    workspace_locks: AsyncLockRegistryProtocol[int]

    def __post_init__(self) -> None:
        require_dependencies(
            owner="FileConversionServiceDependencies",
            explorer=self.explorer,
            inputs=self.inputs,
            database_operation_status=self.database_operation_status,
            documents=self.documents,
            registry=self.registry,
            binder=self.binder,
            database_tool_calls=self.database_tool_calls,
            workspace_locks=self.workspace_locks,
        )
