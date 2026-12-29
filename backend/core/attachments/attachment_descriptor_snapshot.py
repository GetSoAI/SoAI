"""SoAI - Digest-bound attachment descriptor snapshots [backend/core/attachments/attachment_descriptor_snapshot.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from core.attachments.physical_attachment_files import open_authorized_soai_file_descriptor
from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import PayloadTooLargeError, ValidationError
from core.files.content_errors import FileContentChangedError
from core.files.content_snapshot import iter_snapshot_chunks
from core.files.content_verification import require_descriptor_content
from core.files.file_identity import FileIdentity
from core.files.generated_names import normalize_upload_suffix
from core.files.staged_transfer import write_chunks_to_descriptor
from core.files.temp_files import create_secure_temp_file_descriptor, system_temp_directory
from core.filesystem.descriptor_io import open_descriptor
from core.filesystem.operation_errors import build_filesystem_operation_error
from core.hardware.reservation_claims import claim_reserved_write
from core.logging.trace import get_logger
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.files.database_types import FileCatalogRecordWithPath
    from core.hardware.protocols_storage import DiskSpaceReservationProviderProtocol
    from core.types.json import JSONDict

__all__ = (
    "AttachmentDescriptorSnapshot",
    "close_attachment_descriptor_snapshot",
    "load_attachment_descriptor_snapshot",
    "load_physical_attachment_snapshot",
)

LOGGER_NAME = "SoAI.core.attachments.attachment_descriptor_snapshot"
OPERATION_PROVIDER_DESCRIPTOR_SNAPSHOT = "webui.attachments.attachment_descriptor_snapshot"


@dataclass(frozen=True, slots=True)
class AttachmentDescriptorSnapshot:
    descriptor: int
    temp_path: str


def _remove_temp_path(temp_path: str) -> None:
    try:
        os.remove(temp_path)
    except OSError as exception:
        log_handled_exception(
            get_logger(LOGGER_NAME),
            exception,
            message="Failed to remove temporary WebUI provider snapshot.",
            operation=OPERATION_PROVIDER_DESCRIPTOR_SNAPSHOT,
            details={"temp_path": temp_path},
            level="debug",
        )


def _close_descriptor(descriptor: int, *, temp_path: str) -> None:
    try:
        os.close(descriptor)
    except OSError as exception:
        log_handled_exception(
            get_logger(LOGGER_NAME),
            exception,
            message="Failed to close WebUI provider snapshot.",
            operation=OPERATION_PROVIDER_DESCRIPTOR_SNAPSHOT,
            details={"temp_path": temp_path},
            level="debug",
        )


def close_attachment_descriptor_snapshot(snapshot: AttachmentDescriptorSnapshot | None) -> None:
    if snapshot is None:
        return
    _close_descriptor(snapshot.descriptor, temp_path=snapshot.temp_path)
    _remove_temp_path(snapshot.temp_path)


def load_attachment_descriptor_snapshot(
    *,
    source_descriptor: int,
    filename: str,
    expected_size_bytes: int,
    expected_sha256: str,
    storage_manager: DiskSpaceReservationProviderProtocol,
    deadline: MonotonicDeadline | None = None,
) -> AttachmentDescriptorSnapshot | None:
    deadline = deadline or deadline_after(float(INTERACTIVE_TIMEOUT_SEC))
    temp_path: str | None = None
    snapshot_descriptor: int | None = None
    completed = False
    try:
        identity = FileIdentity.from_stat(os.fstat(source_descriptor))
        if not identity.is_regular_file or identity.size != expected_size_bytes:
            return None
        directory = system_temp_directory()
        with storage_manager.reserve_disk_space(
            path=directory,
            required_bytes=expected_size_bytes,
            operation=OPERATION_PROVIDER_DESCRIPTOR_SNAPSHOT,
        ) as reservation:
            writer, temp_path = create_secure_temp_file_descriptor(
                directory=directory,
                prefix="soai-attachment-",
                suffix=normalize_upload_suffix(filename),
            )
            try:
                written = write_chunks_to_descriptor(
                    writer,
                    iter_snapshot_chunks(source_descriptor, identity, None, deadline),
                    on_chunk_write_scope=lambda count: claim_reserved_write(
                        reservation, size_bytes=count
                    ),
                    max_bytes=expected_size_bytes,
                    expected_sha256=expected_sha256,
                    build_content_mismatch_error=FileContentChangedError,
                )
                if written.size_bytes != expected_size_bytes:
                    return None
            finally:
                _close_descriptor(writer, temp_path=temp_path)
        snapshot_descriptor = open_descriptor(temp_path, os.O_RDONLY)
        require_descriptor_content(
            snapshot_descriptor,
            expected_size=expected_size_bytes,
            expected_sha256=expected_sha256,
            deadline=deadline,
        )
        completed = True
        return AttachmentDescriptorSnapshot(descriptor=snapshot_descriptor, temp_path=temp_path)
    except (FileContentChangedError, PayloadTooLargeError):
        return None
    except TimeoutError:
        raise
    except OSError as exception:
        raise build_filesystem_operation_error(exception) from exception
    except ValidationError as exception:
        if isinstance(exception.__cause__, OSError):
            raise build_filesystem_operation_error(exception.__cause__) from exception
        raise
    finally:
        if not completed and temp_path is not None:
            if snapshot_descriptor is not None:
                _close_descriptor(snapshot_descriptor, temp_path=temp_path)
            _remove_temp_path(temp_path)


async def load_physical_attachment_snapshot(
    storage_root: str,
    *,
    file_content_pool: BoundedBlockingPool,
    storage_manager: DiskSpaceReservationProviderProtocol,
    record: FileCatalogRecordWithPath,
    attachment: JSONDict,
) -> AttachmentDescriptorSnapshot | None:
    deadline = deadline_after(float(INTERACTIVE_TIMEOUT_SEC))
    try:
        managed = await open_authorized_soai_file_descriptor(
            storage_root, record, attachment, file_content_pool=file_content_pool, deadline=deadline
        )
    except TimeoutError:
        raise
    except OSError as exception:
        raise build_filesystem_operation_error(exception) from exception
    try:
        snapshot_loader = partial(
            load_attachment_descriptor_snapshot,
            deadline=deadline,
            storage_manager=storage_manager,
            source_descriptor=managed.descriptor,
            filename=str(attachment.get("filename") or ""),
            expected_size_bytes=record["size_bytes"],
            expected_sha256=record["content_sha256"],
        )
        return await run_joined_thread_call(
            snapshot_loader,
            admission_deadline=deadline,
            task_name="webui-physical-attachment-snapshot",
            pool=file_content_pool,
            retain_resources_until_complete=True,
            cancelled_result_cleanup=close_attachment_descriptor_snapshot,
        )
    finally:
        os.close(managed.descriptor)
