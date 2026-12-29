"""SoAI - Bootstrap interprocess file lock [backend/core/bootstrap/lock.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import errno
import io
import os
import sys
import time
from collections.abc import Callable, Generator
from contextlib import ExitStack, contextmanager

from core.errors.exceptions import StateError
from core.filesystem.open_files import open_regular_file_descriptor_no_symlink
from core.filesystem.path_coercion import normalize_filesystem_path
from core.meta.paths import join_data_abs
from core.timing.epoch import epoch_seconds
from core.timing.sleep import sleep_seconds

__all__ = (
    "INSTALLATION_TRANSACTION_LOCK_FILENAME",
    "acquire_interprocess_lock",
    "require_no_foreign_install_lock",
)

INSTALLATION_TRANSACTION_LOCK_FILENAME = "soai.installation.transaction.lock"


def require_no_foreign_install_lock(
    base_path: str,
    *,
    inherited_install_lock_validator: Callable[[str], bool] | None = None,
) -> None:
    lock_dir = join_data_abs(base_path, "state", "locks", "soai.install.lock.d")
    if os.path.lexists(normalize_filesystem_path(lock_dir)) and (
        inherited_install_lock_validator is None or not inherited_install_lock_validator(lock_dir)
    ):
        raise StateError("Another installer owns this installation.")


def _is_lock_contended_error(exception: BaseException) -> bool:
    if isinstance(exception, BlockingIOError):
        return True
    if not isinstance(exception, OSError):
        return False
    if exception.errno in (errno.EACCES, errno.EAGAIN):
        return True
    return False


def _write_lock_metadata(handle: io.BufferedIOBase) -> None:
    pid = os.getpid()
    timestamp = int(epoch_seconds())
    payload = f"{pid}\n{timestamp}\n".encode()
    file_handle = handle
    try:
        seek_method = file_handle.seek
    except AttributeError as exception:
        raise TypeError("Lock handle must be a file object.") from exception
    try:
        write_method = file_handle.write
    except AttributeError as exception:
        raise TypeError("Lock handle must be a file object.") from exception
    try:
        flush_method = file_handle.flush
    except AttributeError as exception:
        raise TypeError("Lock handle must be a file object.") from exception
    try:
        truncate_method = file_handle.truncate
    except AttributeError as exception:
        raise TypeError("Lock handle must be a file object.") from exception
    if not (
        callable(seek_method)
        and callable(write_method)
        and callable(flush_method)
        and callable(truncate_method)
    ):
        raise TypeError("Lock handle must be a file object.")
    file_handle.seek(0)
    file_handle.write(payload)
    file_handle.truncate()
    file_handle.flush()


if sys.platform == "win32":
    import msvcrt

    _MSVCRT_LOCK_LEN = 1

    def _lock_file_region(fd: int, mode: int) -> None:
        msvcrt.locking(fd, mode, _MSVCRT_LOCK_LEN)

    def _acquire_lock(file_handle: io.BufferedIOBase) -> None:
        fd = file_handle.fileno()
        file_handle.seek(0)
        _lock_file_region(fd, msvcrt.LK_NBLCK)

    def _release_lock(file_handle: io.BufferedIOBase) -> None:
        fd = file_handle.fileno()
        file_handle.seek(0)
        _lock_file_region(fd, msvcrt.LK_UNLCK)

else:
    import fcntl

    def _acquire_lock(file_handle: io.BufferedIOBase) -> None:
        fcntl.flock(file_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _release_lock(file_handle: io.BufferedIOBase) -> None:
        fcntl.flock(file_handle.fileno(), fcntl.LOCK_UN)


@contextmanager
def acquire_interprocess_lock(
    lock_path: str, *, timeout_sec: float, check_cancelled: Callable[[], None] | None = None
) -> Generator[None]:
    resolved_path = os.path.abspath(lock_path)
    lock_dir = os.path.dirname(resolved_path)
    if lock_dir:
        os.makedirs(normalize_filesystem_path(lock_dir), exist_ok=True)

    start = time.monotonic()
    sleep_delay_seconds = 0.1
    descriptor = open_regular_file_descriptor_no_symlink(
        resolved_path, writable=True, create_missing=True
    )
    with ExitStack() as resources:
        resources.callback(os.close, descriptor)
        with io.open(descriptor, "r+b", closefd=False) as handle:
            if os.fstat(handle.fileno()).st_nlink != 1:
                raise StateError("An interprocess lock must have exactly one filesystem link.")
            acquired = False
            while not acquired:
                if check_cancelled is not None:
                    check_cancelled()
                try:
                    _acquire_lock(handle)
                    acquired = True
                except OSError as exception:
                    if not _is_lock_contended_error(exception):
                        raise
                    elapsed = time.monotonic() - start
                    if elapsed >= timeout_sec:
                        raise TimeoutError(
                            f"Timed out waiting for interprocess lock after {timeout_sec} seconds: {resolved_path}",
                        ) from exception
                    sleep_seconds(min(sleep_delay_seconds, timeout_sec - elapsed))
                    sleep_delay_seconds = min(sleep_delay_seconds * 1.25, 1.0)

            try:
                _write_lock_metadata(handle)
                yield
            finally:
                _release_lock(handle)
