"""SoAI - Installation entry copying with preserved metadata and bounded I/O [backend/core/bootstrap/install_payload_copy.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import errno
import os
import shutil
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from functools import cache, partial
from typing import TYPE_CHECKING

from core.files.temp_files import create_secure_temp_directory
from core.filesystem.exclusive_rename import rename_file_without_replacement
from core.filesystem.path_coercion import normalize_filesystem_path
from core.filesystem.windows_access_control import copy_windows_discretionary_acl
from core.filesystem.windows_sharing_conflicts import (
    remove_path_with_sharing_retry,
    retry_windows_sharing_conflicts,
    sharing_conflict_deadline,
)
from core.platform.os import is_windows

if TYPE_CHECKING:
    from core.hardware.protocols_storage import StorageManagerProtocol

__all__ = ("copy_install_entry", "install_entry_copy_size", "retain_staged_install_entry")

INSTALL_COPY_WORKERS = 4
INSTALL_COPY_PENDING_LIMIT = 16


def retain_staged_install_entry(
    source_entry: str,
    target_parent: str,
    *,
    reservation_provider: StorageManagerProtocol,
) -> None:
    source_entry = normalize_filesystem_path(source_entry)
    target_parent = normalize_filesystem_path(target_parent)
    destination = os.path.join(target_parent, os.path.basename(source_entry))

    def publish(staged_entry: str) -> None:
        retry_windows_sharing_conflicts(
            partial(rename_file_without_replacement, staged_entry, destination),
            path=staged_entry,
            deadline=cache(partial(sharing_conflict_deadline, staged_entry)),
        )

    try:
        publish(source_entry)
        return
    except OSError as exception:
        if exception.errno != errno.EXDEV:
            raise
    if os.path.lexists(destination):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), destination)
    required_bytes = install_entry_copy_size(source_entry)
    with reservation_provider.reserve_disk_space(
        path=target_parent,
        required_bytes=required_bytes,
        operation="core.bootstrap.retain_staged_install_entry",
        details={},
    ) as reservation:
        with reservation.claim_write_bytes(required_bytes) as claim:
            staging = create_secure_temp_directory(directory=target_parent, prefix=".retained_")
            try:
                copy_install_entry(source_entry, staging)
                publish(os.path.join(staging, os.path.basename(source_entry)))
                claim.commit()
            finally:
                remove_path_with_sharing_retry(staging)


def install_entry_copy_size(source_entry: str) -> int:
    source_entry = normalize_filesystem_path(source_entry)
    if not os.path.lexists(source_entry):
        return 0
    if os.path.islink(source_entry):
        return os.lstat(source_entry).st_size
    if os.path.isfile(source_entry):
        return os.path.getsize(source_entry)
    total_size = 0
    for directory_path, directory_names, file_names in os.walk(
        source_entry,
        followlinks=False,
    ):
        for directory_name in directory_names:
            directory_entry = os.path.join(directory_path, directory_name)
            if os.path.islink(directory_entry):
                total_size += os.lstat(directory_entry).st_size
        directory_names[:] = [
            directory_name
            for directory_name in directory_names
            if not os.path.islink(os.path.join(directory_path, directory_name))
        ]
        for file_name in file_names:
            file_entry = os.path.join(directory_path, file_name)
            total_size += os.lstat(file_entry).st_size
    return total_size


def copy_install_entry(source_entry: str, target_parent: str) -> None:
    source_entry = normalize_filesystem_path(source_entry)
    target_parent = normalize_filesystem_path(target_parent)
    os.makedirs(target_parent, exist_ok=True)
    target_entry = os.path.join(target_parent, os.path.basename(source_entry))
    if os.path.isdir(source_entry) and not os.path.islink(source_entry):
        if is_windows():
            _copy_install_tree(source_entry, target_entry)
        else:
            shutil.copytree(
                source_entry, target_entry, symlinks=True, copy_function=_copy_install_file
            )
        return
    _copy_install_file(source_entry, target_entry, follow_symlinks=False)


def _copy_install_tree(source: str, destination: str) -> None:
    pending: deque[Future[str]] = deque()
    with ThreadPoolExecutor(
        max_workers=INSTALL_COPY_WORKERS, thread_name_prefix="soai-install-copy"
    ) as executor:

        def enqueue_file(source_file: str, destination_file: str) -> str:
            pending.append(executor.submit(_copy_install_file, source_file, destination_file))
            if len(pending) >= INSTALL_COPY_PENDING_LIMIT:
                pending.popleft().result()
            return destination_file

        shutil.copytree(source, destination, symlinks=True, copy_function=enqueue_file)
        while pending:
            pending.popleft().result()
    for directory, _, _ in os.walk(source, topdown=False, followlinks=False):
        destination_directory = normalize_filesystem_path(
            os.path.join(destination, os.path.relpath(directory, source))
        )
        shutil.copystat(directory, destination_directory, follow_symlinks=False)
        copy_windows_discretionary_acl(directory, destination_directory)


def _copy_install_file(source: str, destination: str, *, follow_symlinks: bool = True) -> str:
    copied_path = shutil.copy2(source, destination, follow_symlinks=follow_symlinks)
    if is_windows() and not os.path.islink(source):
        copy_windows_discretionary_acl(source, copied_path)
    return copied_path
