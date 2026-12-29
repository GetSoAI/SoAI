"""SoAI - Cancellation-safe temporary directory scope [backend/core/files/temp_directory_scope.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Generator
from contextlib import asynccontextmanager, contextmanager
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import (
    deliver_pending_cancellation,
    uncancel_then_cleanup,
)
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.files.temp_files import create_secure_temp_directory
from core.filesystem.directory_removal import remove_directory_tree_if_present

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline

__all__ = (
    "create_scoped_temp_directory",
    "scoped_temp_directory",
    "scoped_temp_directory_sync",
)


def create_scoped_temp_directory(directory: str | None, prefix: str) -> str:
    return create_secure_temp_directory(directory=directory, prefix=prefix)


@contextmanager
def scoped_temp_directory_sync(*, directory: str | None, prefix: str) -> Generator[str]:
    temp_dir = create_scoped_temp_directory(directory, prefix)
    primary_exception: BaseException | None = None
    try:
        yield temp_dir
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        primary_exception = exception
        raise
    finally:
        try:
            remove_directory_tree_if_present(temp_dir)
        except HANDLED_RUNTIME_EXCEPTIONS as cleanup_exception:
            if primary_exception is None:
                raise
            primary_exception.add_note(f"Temporary directory cleanup failed: {cleanup_exception}")


@asynccontextmanager
async def scoped_temp_directory(
    *,
    directory: str | None,
    prefix: str,
    operation_label: str,
    pool: BoundedBlockingPool | None = None,
    deadline: MonotonicDeadline | None = None,
) -> AsyncGenerator[str]:
    temp_dir = await run_joined_thread_call(
        create_scoped_temp_directory,
        directory,
        prefix,
        task_name=f"{operation_label}-scratch-create",
        cancelled_result_cleanup=remove_directory_tree_if_present,
        cancelled_result_cleanup_pool=pool,
        pool=pool,
        admission_deadline=deadline,
        retain_resources_until_complete=pool is not None,
        preserve_cancellation_requests=pool is not None,
    )
    primary_exception: BaseException | None = None
    try:
        yield temp_dir
    except asyncio.CancelledError as exception:
        primary_exception = exception
        raise
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        primary_exception = exception
        raise
    finally:
        try:
            await uncancel_then_cleanup(
                run_joined_thread_call(
                    remove_directory_tree_if_present,
                    temp_dir,
                    task_name=f"{operation_label}-scratch-remove",
                    pool=pool,
                ),
                retain_resources_until_complete=pool is not None,
            )
        except HANDLED_RUNTIME_EXCEPTIONS as cleanup_exception:
            if primary_exception is None:
                raise
            primary_exception.add_note(f"Temporary directory cleanup failed: {cleanup_exception}")
    await deliver_pending_cancellation()
