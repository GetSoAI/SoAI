"""SoAI - Owned conversion inputs [backend/files/conversion_input.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import (
    ConflictError,
    NotFoundError,
    PayloadTooLargeError,
    SoAITimeoutError,
    ValidationError,
)
from core.files.anchored_directory import read_anchored_workspace_identity
from core.files.content_errors import FileContentChangedError
from core.files.content_verification import require_descriptor_content
from core.files.document_type_detection import detect_mime_from_descriptor
from core.files.managed_file_opening import open_managed_file_descriptor
from core.files.path_policy import ensure_path_within_base
from core.files.protected_subtrees import require_unprotected_file_path
from core.files.rooted_paths import resolve_rooted_existing_file
from core.files.storage_root_resolution import resolve_managed_files_storage_root
from core.files.workspace_descriptor import open_workspace_file_descriptor
from core.filesystem.operation_errors import build_filesystem_operation_error
from core.media.media_source import scoped_media_source
from core.validation.strict_numbers import coerce_optional_positive_int_strict
from core.workspaces.user_workspace_path import resolve_user_record_workspace_access
from files.conversion_formats import detected_conversion_format

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.config.protocols import ConfigProtocol
    from core.files.file_identity import FileIdentity
    from core.files.protocols import FilesPathResolverProtocol
    from core.files.protocols_database import DatabaseFilesProtocol
    from core.files.protocols_explorer import FileExplorerCoreProtocol, FileSystemRootScopeProtocol
    from core.media.media_source import MediaFileSource
    from core.users.protocols_database import DatabaseUsersProtocol
    from files.conversion_arguments import ConversionArguments

__all__ = ("ConversionInputCatalog", "OpenedConversionInput")


@dataclass(frozen=True, slots=True)
class OpenedConversionInput:
    media: MediaFileSource
    name: str
    relative_path: str
    format: str
    content_type: str


@dataclass(frozen=True, slots=True)
class ConversionInputCatalog:
    database: DatabaseFilesProtocol
    config: ConfigProtocol
    paths: FilesPathResolverProtocol
    pool: BoundedBlockingPool
    maximum_bytes: int
    users: DatabaseUsersProtocol

    async def require_workspace(
        self,
        workspace: str,
        user_id: int,
        deadline: MonotonicDeadline,
        *,
        expected_revision: int | None = None,
    ) -> int:
        async with asyncio.timeout_at(deadline.deadline_monotonic):
            account = await self.users.get_human_user_by_id(user_id)
            revision = coerce_optional_positive_int_strict(
                account.get("identity_revision") if account is not None else None
            )
            if account is None or revision is None or expected_revision not in (None, revision):
                raise ConflictError("The account workspace changed. Refresh and retry.")

            def require_current_root() -> None:
                root = resolve_user_record_workspace_access(self.paths, account)
                ensure_path_within_base(
                    root, workspace, description="Conversion workspace", error_cls=ValidationError
                )

            await run_joined_thread_call(
                require_current_root,
                task_name="conversion-account-workspace",
                pool=self.pool,
                admission_deadline=deadline,
                retain_resources_until_complete=True,
            )
        return revision

    async def capture_workspace(
        self,
        explorer: FileExplorerCoreProtocol,
        workspace: str,
        user_id: int,
        deadline: MonotonicDeadline,
    ) -> tuple[FileSystemRootScopeProtocol, FileIdentity, int]:
        def capture() -> tuple[FileSystemRootScopeProtocol, FileIdentity]:
            scope = explorer.create_workspace_scope(workspace)
            if os.path.normcase(scope.root_path) != os.path.normcase(os.path.abspath(workspace)):
                raise FileContentChangedError("The conversion workspace changed.")
            return scope, read_anchored_workspace_identity(scope.root_path, deadline=deadline)

        try:
            revision = await self.require_workspace(workspace, user_id, deadline)
            scope, identity = await run_joined_thread_call(
                capture,
                task_name="conversion-workspace",
                pool=self.pool,
                admission_deadline=deadline,
                retain_resources_until_complete=True,
            )
        except TimeoutError as exception:
            raise SoAITimeoutError("File conversion exceeded its deadline.") from exception
        except OSError as exception:
            raise build_filesystem_operation_error(exception) from exception
        return scope, identity, revision

    @asynccontextmanager
    async def open(
        self,
        arguments: ConversionArguments,
        *,
        scope: FileSystemRootScopeProtocol,
        user_id: int,
        deadline: MonotonicDeadline,
        cancellation: CancellationTokenProtocol,
    ) -> AsyncGenerator[OpenedConversionInput]:
        cancellation.raise_if_cancelled()
        if arguments.file_id is not None:
            record = await self.database.get_file_info_with_path(
                arguments.file_id, enforce_owner=True, user_id=user_id
            )
            if record is None:
                raise NotFoundError("The uploaded conversion source is unavailable.")
            if record["size_bytes"] > self.maximum_bytes:
                raise PayloadTooLargeError("The conversion source exceeds the input byte limit.")
            root = resolve_managed_files_storage_root(self.config, self.paths)
            path = record["file_path"]
            name = record["filename"].replace("\\", "/").rsplit("/", 1)[-1]
            relative_path = name

            def open_descriptor(source_path: str) -> int:
                return open_managed_file_descriptor(root, source_path).descriptor

        else:
            relative_path = arguments.file_path or ""
            if not relative_path:
                raise ValidationError("Specify a workspace file path or uploaded file ID.")
            path = os.path.join(scope.root_path, *relative_path.split("/"))
            name = relative_path.rsplit("/", 1)[-1]
            record = None

            def open_descriptor(source_path: str) -> int:
                require_unprotected_file_path(
                    source_path,
                    scope.protected_paths,
                    operation="files.convert",
                    include_descendants=True,
                )
                resolve_rooted_existing_file(
                    source_path,
                    base_path=scope.root_path,
                    description="file_path",
                    error_cls=ValidationError,
                )
                cancellation.raise_if_cancelled()
                try:
                    return open_workspace_file_descriptor(
                        scope.root_path, f"/{relative_path}", error_cls=ValidationError
                    ).descriptor
                except ValidationError as exception:
                    exception.public_message = exception.message
                    raise

        async with scoped_media_source(
            path, deadline=deadline, pool=self.pool, open_descriptor=open_descriptor
        ) as media:
            if media.identity.size > self.maximum_bytes:
                raise PayloadTooLargeError("The conversion source exceeds the input byte limit.")
            if record is not None:
                await run_joined_thread_call(
                    partial(
                        require_descriptor_content,
                        media.descriptor,
                        expected_size=record["size_bytes"],
                        expected_sha256=record["content_sha256"],
                        deadline=deadline,
                        cancellation=cancellation,
                    ),
                    pool=self.pool,
                    admission_deadline=deadline,
                    task_name="conversion-input-content",
                    retain_resources_until_complete=True,
                )
            content_type = await run_joined_thread_call(
                partial(detect_mime_from_descriptor, media.descriptor, name, signature_only=True),
                task_name="conversion-input-type",
                pool=self.pool,
                admission_deadline=deadline,
                retain_resources_until_complete=True,
            )
            yield OpenedConversionInput(
                media,
                name,
                relative_path,
                detected_conversion_format(name, content_type),
                content_type or "application/octet-stream",
            )
