"""SoAI - Owned conversion output staging and publication [backend/files/conversion_output.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import hashlib
import os
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.cancellation import CancellationToken
from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import NotFoundError, StateError
from core.errors.unexpected_exceptions import TERMINAL_RUNTIME_EXCEPTIONS
from core.files.anchored_directory import (
    ensure_anchored_directory,
    open_anchored_workspace,
)
from core.files.commit_preconditions import FilePublicationRecovery
from core.files.commit_receipt import FilePublicationUncertainError
from core.files.content_errors import FileContentChangedError
from core.files.conversion_publication import (
    ConversionDestination,
    ConversionPublication,
    capture_conversion_receipt,
)
from core.files.managed_file_deletion import clear_managed_directory_descriptor
from core.files.move_with_cancellation import MoveFileCommittedAfterCancellationError
from core.files.posix_anchored_directory import PosixAnchoredDirectory
from core.files.windows_anchored_directory import WindowsAnchoredDirectory
from core.files.windows_directory_removal import clear_windows_anchored_directory
from core.filesystem.operation_errors import build_filesystem_operation_error
from core.logging.trace import get_logger
from core.tasks.type_catalog import FILE_CONVERSION_TASK_PREFIX, TASK_OWNER_FILE_EXPLORER_CONVERT
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.commit_receipt import FileCommitReceipt
    from core.files.conversion_staging import ConvertedFile
    from core.files.file_identity import FileIdentity
    from core.files.protocols_explorer import FileExplorerCoreProtocol, FileSystemRootScopeProtocol
    from core.tasks.protocols import TaskRegistryProtocol
    from core.types.json import JSONDict

__all__ = (
    "capture_conversion_destination",
    "capture_conversion_publication",
    "conversion_task_id",
    "create_conversion_job_directory",
    "notify_saved_conversion",
    "publish_conversion",
    "retire_conversion_job",
)

LOGGER_NAME = "SoAI.files.conversion_output"
OPERATION = "files.convert"
_OWNER = TASK_OWNER_FILE_EXPLORER_CONVERT
_VERIFICATION_SECONDS = 30.0


def conversion_task_id(user_id: int, storage_call_id: str) -> str:
    digest = hashlib.sha256(f"{user_id}:{storage_call_id}".encode()).hexdigest()
    return f"{FILE_CONVERSION_TASK_PREFIX}{digest}"


def create_conversion_job_directory(scratch: str, task_id: str, deadline: MonotonicDeadline) -> str:
    try:
        ensure_anchored_directory(
            os.path.dirname(os.path.dirname(scratch)), scratch, deadline=deadline
        )
        with open_anchored_workspace(scratch, deadline=deadline) as root:
            directory = root.create_directory(task_id)
            try:
                directory.flush()
                root.flush()
            finally:
                directory.close()
    except TimeoutError:
        raise
    except OSError as exception:
        raise build_filesystem_operation_error(exception) from exception
    return os.path.join(scratch, task_id)


async def retire_conversion_job(
    directory: str,
    registry: TaskRegistryProtocol,
    pool: BoundedBlockingPool | None = None,
    *,
    deadline: MonotonicDeadline | None = None,
) -> None:
    task_id = os.path.basename(directory)

    async def retire() -> None:
        await run_joined_thread_call(
            _remove_owned_stage,
            directory,
            task_name="conversion-stage-cleanup",
            pool=pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
        )
        if not await registry.database_tasks.record_conversion_staging_retired(task_id):
            raise StateError("The conversion task could not confirm staging cleanup.")

    try:
        await uncancel_then_cleanup(retire(), retain_resources_until_complete=True)
    except TERMINAL_RUNTIME_EXCEPTIONS as exception:
        log_handled_exception(
            get_logger(LOGGER_NAME),
            exception,
            message="Conversion staging cleanup failed.",
            operation=OPERATION,
            details={"task_id": task_id},
            level="warning",
        )


def _remove_owned_stage(directory: str) -> None:
    scratch, name = os.path.split(directory)
    try:
        os.lstat(scratch)
    except FileNotFoundError:
        return
    with open_anchored_workspace(scratch) as root:
        try:
            owned = root.open_directory(name)
        except FileNotFoundError:
            root.flush()
            return
        try:
            identity = owned.identity
            try:
                publication = ConversionPublication.read(
                    directory, deadline_after(_VERIFICATION_SECONDS)
                )
            except FileNotFoundError:
                publication = None
            if publication is not None and (
                publication.staged.root_path != directory
                or publication.staged.root_identity != identity
            ):
                raise FileContentChangedError(
                    "The retained conversion staging directory was replaced."
                )
            if isinstance(owned, WindowsAnchoredDirectory):
                clear_windows_anchored_directory(owned, directory)
            elif isinstance(owned, PosixAnchoredDirectory):
                clear_managed_directory_descriptor(owned.descriptor)
            else:
                raise StateError("Conversion cleanup requires a native staging directory.")
        finally:
            owned.close()
        root.remove_directory(name, expected_identity=identity)
        root.flush()


async def notify_saved_conversion(
    explorer: FileExplorerCoreProtocol, scope: FileSystemRootScopeProtocol, result: JSONDict
) -> None:
    virtual_path = result.get("file_path")
    if not isinstance(virtual_path, str):
        return
    try:
        async with asyncio.timeout(LOCAL_IO_TIMEOUT_SEC):
            await explorer.notify_upload_complete(scope, virtual_path)
    except TERMINAL_RUNTIME_EXCEPTIONS as exception:
        log_handled_exception(
            get_logger(LOGGER_NAME),
            exception,
            message="Saved conversion notification failed.",
            operation=OPERATION,
        )


async def capture_conversion_publication(
    converted: ConvertedFile,
    destination: ConversionDestination,
    job_directory: str,
    pool: BoundedBlockingPool,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> ConversionPublication:
    def cancel_worker() -> None:
        cancellation.cancel("File conversion cancelled.")

    def record() -> ConversionPublication:
        staged = capture_conversion_receipt(converted, deadline, cancellation)
        publication = ConversionPublication(
            destination, staged, converted.content_type, converted.metadata_changed
        )
        publication.record(job_directory, deadline)
        cancellation.raise_if_cancelled()
        return publication

    return await run_joined_thread_call(
        record,
        task_name="conversion-record-receipt",
        pool=pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        on_cancel=cancel_worker,
    )


def capture_conversion_destination(
    explorer: FileExplorerCoreProtocol,
    scope: FileSystemRootScopeProtocol,
    identity: FileIdentity,
    destination: str,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> ConversionDestination:
    try:
        explorer.get_upload_destination(scope, destination)
    except NotFoundError as exception:
        exception.public_message = (
            "The destination folder does not exist. Create it or choose an existing folder."
        )
        raise
    accepted = ConversionDestination.capture(scope.root_path, destination, deadline, cancellation)
    if not identity.matches_file_object(accepted.workspace_identity):
        raise FileContentChangedError("The conversion workspace was replaced.")
    return accepted


async def publish_conversion(
    explorer: FileExplorerCoreProtocol,
    pool: BoundedBlockingPool,
    scope: FileSystemRootScopeProtocol,
    publication: ConversionPublication,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    *,
    recovery: FilePublicationRecovery = FilePublicationRecovery.NEW,
) -> FileCommitReceipt:
    source = publication.staged
    move = partial(
        explorer.move_staged_upload,
        root_scope=scope,
        temp_path=source.destination_path,
        expected_size=source.file_identity.size,
        expected_sha256=source.sha256_hex,
        file_content_pool=pool,
        virtual_destination=publication.destination.virtual_path,
        create_missing_parents=False,
    )
    try:
        return await move(
            token=cancellation,
            preconditions=publication.preconditions(deadline, recovery),
        )
    except MoveFileCommittedAfterCancellationError as exception:
        if exception.receipt is None:
            raise
        return exception.receipt
    except FilePublicationUncertainError as original:
        if recovery is FilePublicationRecovery.VERIFY:
            raise
        verification = deadline_after(_VERIFICATION_SECONDS)
        try:
            return await uncancel_then_cleanup(
                move(
                    token=CancellationToken(cancellation.cancellation_id, owner=_OWNER),
                    preconditions=publication.preconditions(
                        verification, FilePublicationRecovery.VERIFY
                    ),
                ),
                retain_resources_until_complete=True,
            )
        except TERMINAL_RUNTIME_EXCEPTIONS as exception:
            raise FilePublicationUncertainError(original.message) from exception
