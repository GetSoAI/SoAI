"""SoAI - Secure ZIP archive writing and cleanup [backend/core/archives/zip_writing.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import re
import stat
import sys
from collections.abc import Callable, Generator
from contextlib import contextmanager
from io import BufferedRandom
from threading import Event
from typing import TYPE_CHECKING
from zipfile import ZIP_DEFLATED, ZipFile

from core.archives.zip_creation_models import (
    ZipArchiveDirectory,
    ZipArchivePlan,
    ZipArchiveResult,
)
from core.archives.zip_member_writing import build_zip_info, write_regular_zip_file
from core.concurrency.cancellation import check_cancellation_deadline
from core.concurrency.deadlines import MonotonicDeadline
from core.errors.exceptions import SecurityError, StateError
from core.files.anchored_directory import open_anchored_workspace
from core.files.directory_snapshot import (
    verify_directory_snapshot,
)
from core.files.file_identity import FileIdentity
from core.files.managed_storage_traversal import close_file_descriptor_stack
from core.files.path_policy import ensure_path_within_base_lexical
from core.files.posix_anchored_directory import PosixAnchoredDirectory
from core.files.temp_files import create_secure_temp_binary_handle
from core.files.windows_handle_operations import mark_windows_file_descriptor_for_deletion
from core.filesystem.file_sync import flush_and_fsync_file
from core.filesystem.path_coercion import normalize_filesystem_path

if TYPE_CHECKING:
    from core.files.protocols_anchored import AnchoredDirectoryProtocol

__all__ = (
    "LOGS_EXPORT_ARCHIVE_PREFIX",
    "write_zip_archive",
    "remove_completed_zip_archive",
    "remove_stale_zip_archives",
)

_STAGING_DIRECTORY = ".soai-download-archives"
_FILE_EXPLORER_PREFIX = "soai-file-explorer-"
LOGS_EXPORT_ARCHIVE_PREFIX = ".tmp.logs-export-"


def write_zip_archive(
    *,
    plan: ZipArchivePlan,
    root_path: str,
    temp_directory: str,
    cancellation_event: Event,
    deadline: MonotonicDeadline | None = None,
    operation: str = "file_explorer.download_archive",
    prefix: str = _FILE_EXPLORER_PREFIX,
) -> ZipArchiveResult:
    check_cancellation_deadline(cancellation_event, deadline, operation=operation)
    try:
        staging_path = _staging_path(temp_directory)
        native_staging_path = normalize_filesystem_path(staging_path)
        try:
            os.mkdir(native_staging_path, 0o700)
        except FileExistsError as exception:
            if not stat.S_ISDIR(os.lstat(native_staging_path).st_mode):
                raise StateError(
                    "ZIP archive staging path must be a regular directory."
                ) from exception
        with _open_archive_directory(staging_path) as directory:
            return _write_staged_archive(
                directory,
                staging_path,
                plan=plan,
                root_path=root_path,
                cancellation_event=cancellation_event,
                deadline=deadline,
                operation=operation,
                prefix=prefix,
            )
    except OSError as exception:
        raise StateError(
            "File explorer download archive could not be written.",
            operation=f"{operation}.write",
            cause=exception,
        ) from exception


def _staging_path(temp_directory: str) -> str:
    return os.path.join(os.path.realpath(temp_directory), _STAGING_DIRECTORY)


@contextmanager
def _open_archive_directory(path: str) -> Generator[AnchoredDirectoryProtocol]:
    with open_anchored_workspace(path) as directory:
        if isinstance(directory, PosixAnchoredDirectory):
            directory_status = os.fstat(directory.descriptor)
            if directory_status.st_uid != os.geteuid() or directory_status.st_mode & (
                stat.S_IRWXG | stat.S_IRWXO
            ):
                raise StateError("ZIP archive staging requires an owner-only directory.")
        yield directory


def _write_staged_archive(
    directory: AnchoredDirectoryProtocol,
    staging_path: str,
    *,
    plan: ZipArchivePlan,
    root_path: str,
    cancellation_event: Event,
    deadline: MonotonicDeadline | None,
    operation: str,
    prefix: str,
) -> ZipArchiveResult:
    directory_identity = directory.identity
    file_handle, archive_path = create_secure_temp_binary_handle(
        directory=staging_path, prefix=prefix, suffix=".zip", directory_authority=directory
    )
    initial_identity: FileIdentity | None = None
    completed = False
    try:
        with file_handle:
            initial_identity = FileIdentity.from_stat(os.fstat(file_handle.fileno()))
            result = _populate_archive(
                file_handle,
                plan=plan,
                root_path=root_path,
                cancellation_event=cancellation_event,
                deadline=deadline,
                operation=operation,
            )
        check_cancellation_deadline(cancellation_event, deadline, operation=operation)
        archive = ZipArchiveResult(archive_path, plan.download_filename, result, directory_identity)
        completed = True
        return archive
    finally:
        if not completed and initial_identity is not None:
            primary_exception = sys.exception()
            matches_file_object = initial_identity.matches_file_object
            try:
                _remove_staged_archive(
                    directory,
                    os.path.basename(archive_path),
                    lambda current: matches_file_object(FileIdentity.from_stat(current)),
                )
            except (OSError, StateError, SecurityError) as cleanup_exception:
                if primary_exception is None:
                    raise
                primary_exception.add_note(
                    f"Incomplete download archive cleanup failed: {cleanup_exception}"
                )


def _populate_archive(
    file_handle: BufferedRandom,
    *,
    plan: ZipArchivePlan,
    root_path: str,
    cancellation_event: Event,
    deadline: MonotonicDeadline | None,
    operation: str,
) -> FileIdentity:
    with ZipFile(
        file_handle,
        mode="w",
        compression=ZIP_DEFLATED,
        allowZip64=True,
        strict_timestamps=False,
    ) as archive:
        for entry in plan.entries:
            check_cancellation_deadline(cancellation_event, deadline, operation=operation)
            if entry.is_directory:
                archive.writestr(build_zip_info(entry, plan.compression_level), b"")
            else:
                write_regular_zip_file(
                    archive,
                    entry,
                    root_path=root_path,
                    cancellation_event=cancellation_event,
                    deadline=deadline,
                    operation=operation,
                    compression_level=plan.compression_level,
                )
        _verify_directories(
            plan.directories,
            root_path=root_path,
            cancellation_event=cancellation_event,
            deadline=deadline,
            operation=operation,
        )
    check_cancellation_deadline(cancellation_event, deadline, operation=operation)
    flush_and_fsync_file(file_handle)
    archive_status = os.fstat(file_handle.fileno())
    if archive_status.st_size > plan.required_bytes:
        raise StateError(
            "ZIP archive exceeded its validated disk reservation.",
            details={"required_bytes": plan.required_bytes, "actual_bytes": archive_status.st_size},
            operation=f"{operation}.write",
        )
    return FileIdentity.from_stat(archive_status)


def _verify_directories(
    directories: tuple[ZipArchiveDirectory, ...],
    *,
    root_path: str,
    cancellation_event: Event,
    deadline: MonotonicDeadline | None = None,
    operation: str = "file_explorer.download_archive",
) -> None:
    for directory in directories:
        check_cancellation_deadline(cancellation_event, deadline, operation=operation)
        validated_path = ensure_path_within_base_lexical(
            root_path,
            directory.source_path,
            description="File explorer archive directory",
            error_cls=SecurityError,
        )
        verify_directory_snapshot(
            root_path,
            validated_path,
            expected_identity=directory.identity,
            expected_child_names=directory.child_names,
            cancellation_event=cancellation_event,
            deadline=deadline,
            operation=f"{operation}.verify",
        )


def _remove_staged_archive(
    directory: AnchoredDirectoryProtocol,
    name: str,
    should_remove: Callable[[os.stat_result], bool],
) -> None:
    try:
        if isinstance(directory, PosixAnchoredDirectory):
            current = os.stat(name, dir_fd=directory.descriptor, follow_symlinks=False)
            if stat.S_ISREG(current.st_mode) and should_remove(current):
                directory.remove_file(name)
            return
        descriptor = directory.open_file(name, delete=True)
        try:
            if should_remove(os.fstat(descriptor)):
                mark_windows_file_descriptor_for_deletion(descriptor)
        finally:
            close_file_descriptor_stack([descriptor], primary_exception=sys.exception())
    except FileNotFoundError:
        return


def remove_completed_zip_archive(result: ZipArchiveResult) -> None:
    with _open_archive_directory(os.path.dirname(result.archive_path)) as directory:
        if directory.identity != result.directory_identity:
            raise StateError("ZIP archive staging directory was replaced before cleanup.")
        _remove_staged_archive(
            directory,
            os.path.basename(result.archive_path),
            lambda current: result.identity.matches_descriptor_snapshot(
                FileIdentity.from_stat(current)
            ),
        )


def remove_stale_zip_archives(temp_directory: str, *, older_than: float) -> None:
    staging_path = _staging_path(temp_directory)
    try:
        os.lstat(normalize_filesystem_path(staging_path))
    except FileNotFoundError:
        return
    archive_name = re.compile(
        rf"(?:{re.escape(_FILE_EXPLORER_PREFIX)}|{re.escape(LOGS_EXPORT_ARCHIVE_PREFIX)})[0-9a-f]{{32}}\.zip"
    )
    with _open_archive_directory(staging_path) as directory:
        for name in directory.names():
            if archive_name.fullmatch(name) is not None:
                _remove_staged_archive(
                    directory, name, lambda current: current.st_mtime < older_than
                )
