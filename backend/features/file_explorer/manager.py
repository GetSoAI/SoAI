"""SoAI - File explorer core manager service [backend/features/file_explorer/manager.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.concurrency.bounded_blocking import BoundedBlockingPool, run_bounded_blocking_call
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import StateError, ValidationError
from core.files.commit_preconditions import FileCommitPreconditions
from core.files.commit_receipt import FileCommitReceipt
from core.files.explorer_models import FileMetadata, FileTextPreview, ListDirectoryResult
from core.files.protocols_explorer import FileSystemRootScopeProtocol
from core.logging.trace import get_logger
from features.file_explorer import entry_mutation_service, transfer_service, upload_mutation_service
from features.file_explorer.dependencies import (
    FileExplorerManagerDependencies,
)
from features.file_explorer.entry_queries import (
    build_list_directory_result,
    query_file_metadata,
)
from features.file_explorer.path_resolution import (
    canonicalize_virtual_path,
    resolve_existing_real_path,
    resolve_upload_destination,
)
from features.file_explorer.runtime_settings import resolve_file_explorer_runtime_settings
from features.file_explorer.secure_ops.secure_read_ops import read_text_preview
from features.file_explorer.workspace_hashing import read_workspace_hash
from features.file_explorer.workspace_scope import FileSystemRootScope

__all__ = ("FileExplorerManager",)

LOGGER_NAME = "SoAI.features.file_explorer.manager"


class FileExplorerManager:
    __slots__ = (
        "_allow_symlinks",
        "_deps",
        "_database_path",
        "_directory_search_pool",
        "_file_content_pool",
        "_listing_pagination_limit",
        "_secure_ops",
        "_storage_manager",
        "_temp_dir",
        "_text_preview_limit_bytes",
    )

    def __init__(self, deps: FileExplorerManagerDependencies) -> None:
        self._deps = deps
        self._file_content_pool = deps.file_content_pool
        self._directory_search_pool: BoundedBlockingPool | None = None
        self._storage_manager = deps.storage_manager
        self._secure_ops = deps.secure_ops
        self._allow_symlinks = deps.allow_symlinks
        self._database_path: str | None = None
        self._text_preview_limit_bytes = 0
        self._listing_pagination_limit = 100
        self._temp_dir = ""

    @property
    def protected_paths(self) -> tuple[str, ...]:
        return self._deps.protected_paths

    def initialize(self, *, directory_search_pool: BoundedBlockingPool) -> None:
        logger = get_logger(LOGGER_NAME)
        settings = resolve_file_explorer_runtime_settings(self._deps.config, self._deps.files)
        self._allow_symlinks = settings.allow_symlinks
        self._text_preview_limit_bytes = settings.text_preview_limit_bytes
        self._listing_pagination_limit = settings.listing_pagination_limit
        self._temp_dir = settings.temp_dir
        self._database_path = settings.database_path
        self._directory_search_pool = directory_search_pool
        logger.debug("FileExplorerManager initialized.")

    def _require_directory_search_pool(self) -> BoundedBlockingPool:
        if self._directory_search_pool is None:
            raise StateError("File explorer directory queries have not been initialized.")
        return self._directory_search_pool

    def create_workspace_scope(self, workspace_path: str) -> FileSystemRootScopeProtocol:
        if not isinstance(workspace_path, str) or not workspace_path.strip():
            raise ValidationError("workspace_path must be a non-empty string.")
        resolved_root = self._deps.files.resolve_path(workspace_path)
        root_scope = FileSystemRootScope(
            root_path=resolved_root,
            allow_symlinks=self._allow_symlinks,
            protected_paths=self._deps.protected_paths,
        )
        root_scope.ensure_root_exists()
        return root_scope

    def canonicalize_virtual_path(
        self,
        root_scope: FileSystemRootScopeProtocol,
        virtual_path: str,
    ) -> str:
        return canonicalize_virtual_path(root_scope, virtual_path)

    async def list_directory(
        self,
        root_scope: FileSystemRootScopeProtocol,
        virtual_path: str,
        *,
        offset: int = 0,
        limit: int | None = None,
    ) -> ListDirectoryResult:
        virtual_path = self.canonicalize_virtual_path(root_scope, virtual_path)
        effective_limit = limit if limit is not None else self._listing_pagination_limit
        return await run_bounded_blocking_call(
            self._file_content_pool,
            lambda: build_list_directory_result(
                secure_ops=self._secure_ops,
                real_path=root_scope.resolve(virtual_path),
                virtual_path=virtual_path,
                offset=offset,
                limit=effective_limit,
                protected_paths=self._deps.protected_paths,
            ),
        )

    async def get_metadata(
        self,
        root_scope: FileSystemRootScopeProtocol,
        virtual_path: str,
        *,
        include_hash: bool = False,
    ) -> FileMetadata:
        virtual_path = self.canonicalize_virtual_path(root_scope, virtual_path)
        return await query_file_metadata(
            root_scope,
            virtual_path,
            self._secure_ops,
            self._file_content_pool,
            self._directory_search_pool,
            include_hash=include_hash,
        )

    async def hash_workspace_file(
        self,
        root_scope: FileSystemRootScopeProtocol,
        real_path: str,
    ) -> str:
        return await read_workspace_hash(root_scope, real_path, self._file_content_pool)

    async def read_text_preview(
        self,
        root_scope: FileSystemRootScopeProtocol,
        virtual_path: str,
        *,
        writable: bool,
        windows_1252: bool,
    ) -> FileTextPreview:
        return await run_bounded_blocking_call(
            self._file_content_pool,
            lambda: read_text_preview(
                root_scope,
                self.canonicalize_virtual_path(root_scope, virtual_path),
                self._text_preview_limit_bytes,
                writable=writable,
                windows_1252=windows_1252,
            ),
        )

    async def read_text_file(
        self,
        root_scope: FileSystemRootScopeProtocol,
        virtual_path: str,
    ) -> str:
        virtual_path = self.canonicalize_virtual_path(root_scope, virtual_path)
        return await run_bounded_blocking_call(
            self._file_content_pool,
            lambda: self._secure_ops.read_text(
                root_scope.resolve(virtual_path),
                max_bytes=self._text_preview_limit_bytes,
            ),
        )

    async def write_text_file(
        self,
        root_scope: FileSystemRootScopeProtocol,
        virtual_path: str,
        content: str,
        *,
        expected_sha256: str | None = None,
        overwrite: bool = True,
    ) -> None:
        await entry_mutation_service.write_text_file(
            expected_sha256=expected_sha256,
            overwrite=overwrite,
            maximum_bytes=self._text_preview_limit_bytes,
            pool=self._file_content_pool,
            root_scope=root_scope,
            secure_ops=self._secure_ops,
            storage_manager=self._storage_manager,
            mutation_locks=self._deps.mutation_locks,
            event_bus=self._deps.event_bus,
            virtual_path=virtual_path,
            content=content,
            temp_dir=self._temp_dir,
            database_path=self._database_path,
        )

    async def create_directory(
        self,
        root_scope: FileSystemRootScopeProtocol,
        virtual_path: str,
    ) -> None:
        await entry_mutation_service.create_directory(
            pool=self._file_content_pool,
            root_scope=root_scope,
            secure_ops=self._secure_ops,
            storage_manager=self._storage_manager,
            mutation_locks=self._deps.mutation_locks,
            event_bus=self._deps.event_bus,
            virtual_path=virtual_path,
            database_path=self._database_path,
        )

    async def delete_entry(
        self,
        root_scope: FileSystemRootScopeProtocol,
        virtual_path: str,
    ) -> None:
        await entry_mutation_service.delete_entry(
            pool=self._file_content_pool,
            root_scope=root_scope,
            secure_ops=self._secure_ops,
            mutation_locks=self._deps.mutation_locks,
            event_bus=self._deps.event_bus,
            virtual_path=virtual_path,
            database_path=self._database_path,
        )

    async def move_entry(
        self,
        root_scope: FileSystemRootScopeProtocol,
        source_virtual_path: str,
        destination_virtual_path: str,
        *,
        overwrite: bool = False,
        expected_sha256: str | None = None,
    ) -> None:
        await transfer_service.move_entry(
            expected_sha256=expected_sha256,
            maximum_bytes=self._text_preview_limit_bytes,
            pool=self._file_content_pool,
            root_scope=root_scope,
            secure_ops=self._secure_ops,
            mutation_locks=self._deps.mutation_locks,
            event_bus=self._deps.event_bus,
            source_virtual_path=source_virtual_path,
            destination_virtual_path=destination_virtual_path,
            overwrite=overwrite,
            database_path=self._database_path,
        )

    async def copy_entry(
        self,
        root_scope: FileSystemRootScopeProtocol,
        source_virtual_path: str,
        destination_virtual_path: str,
        *,
        overwrite: bool = False,
    ) -> None:
        await transfer_service.copy_entry(
            directory_search_pool=self._require_directory_search_pool(),
            root_scope=root_scope,
            secure_ops=self._secure_ops,
            mutation_locks=self._deps.mutation_locks,
            event_bus=self._deps.event_bus,
            storage_manager=self._storage_manager,
            source_virtual_path=source_virtual_path,
            destination_virtual_path=destination_virtual_path,
            overwrite=overwrite,
            database_path=self._database_path,
        )

    def resolve_real_path(self, root_scope: FileSystemRootScopeProtocol, virtual_path: str) -> str:
        return resolve_existing_real_path(root_scope, virtual_path)

    def get_upload_destination(
        self,
        root_scope: FileSystemRootScopeProtocol,
        virtual_path: str,
        *,
        create_missing_parents: bool = False,
    ) -> str:
        return resolve_upload_destination(
            root_scope,
            virtual_path,
            create_missing_parents=create_missing_parents,
        )

    async def move_staged_upload(
        self,
        *,
        root_scope: FileSystemRootScopeProtocol,
        temp_path: str,
        expected_size: int,
        expected_sha256: str,
        file_content_pool: BoundedBlockingPool,
        virtual_destination: str,
        token: CancellationTokenProtocol,
        create_missing_parents: bool,
        preconditions: FileCommitPreconditions | None = None,
    ) -> FileCommitReceipt:
        return await upload_mutation_service.move_staged_upload(
            root_scope=root_scope,
            mutation_locks=self._deps.mutation_locks,
            storage_manager=self._storage_manager,
            temp_path=temp_path,
            expected_size=expected_size,
            expected_sha256=expected_sha256,
            file_content_pool=file_content_pool,
            virtual_destination=virtual_destination,
            token=token,
            create_missing_parents=create_missing_parents,
            database_path=self._database_path,
            allow_symlinks=self._allow_symlinks,
            preconditions=preconditions,
        )

    async def cleanup_upload_commit(
        self,
        root_scope: FileSystemRootScopeProtocol,
        receipt: FileCommitReceipt,
    ) -> None:
        await upload_mutation_service.cleanup_upload_commit(
            root_scope=root_scope,
            receipt=receipt,
            mutation_locks=self._deps.mutation_locks,
        )

    async def notify_upload_complete(
        self,
        root_scope: FileSystemRootScopeProtocol,
        virtual_path: str,
    ) -> None:
        await upload_mutation_service.notify_upload_complete(
            pool=self._file_content_pool,
            root_scope=root_scope,
            secure_ops=self._secure_ops,
            mutation_locks=self._deps.mutation_locks,
            event_bus=self._deps.event_bus,
            virtual_path=virtual_path,
        )
