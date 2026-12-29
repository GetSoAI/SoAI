"""SoAI - Directory size calculation helper [backend/core/files/directory_size.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import stat
from contextlib import ExitStack
from functools import partial
from threading import Event

from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.concurrency.cancellation import check_cancellation_deadline
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.files.managed_path_access import open_managed_directory_descriptor
from core.files.managed_storage_errors import FileStorageSecurityError
from core.files.windows_managed_path_handles import open_windows_managed_path_handles
from core.files.workspace_descriptor import is_disallowed_workspace_link

__all__ = ("read_directory_size_bytes",)


def _calculate_directory_size_bytes(
    root_path: str, directory_path: str, cancellation: Event
) -> int:
    total_size = 0
    pending = [directory_path]
    while pending:
        check_cancellation_deadline(cancellation, None, operation="directory-size")
        current = pending.pop()
        try:
            with ExitStack() as resources:
                scan_target: str | int
                if os.name == "nt":
                    opened = resources.enter_context(
                        open_windows_managed_path_handles(
                            root_path, current, require_directory=True
                        )
                    )
                    scan_target = opened.path
                else:
                    scan_target = resources.enter_context(
                        open_managed_directory_descriptor(root_path, current)
                    )
                with os.scandir(scan_target) as entries:
                    for entry in entries:
                        check_cancellation_deadline(cancellation, None, operation="directory-size")
                        try:
                            entry_stat = entry.stat(follow_symlinks=False)
                        except OSError:
                            continue
                        if is_disallowed_workspace_link(entry_stat):
                            continue
                        if stat.S_ISDIR(entry_stat.st_mode):
                            pending.append(os.path.join(current, entry.name))
                        else:
                            total_size += entry_stat.st_size
        except (OSError, FileStorageSecurityError):
            continue
    return total_size


async def read_directory_size_bytes(
    root_path: str, directory_path: str, pool: BoundedBlockingPool
) -> int:
    cancellation = Event()
    return await run_joined_thread_call(
        partial(_calculate_directory_size_bytes, root_path, directory_path, cancellation),
        task_name="file-explorer-directory-size",
        pool=pool,
        on_cancel=cancellation.set,
        retain_resources_until_complete=True,
    )
