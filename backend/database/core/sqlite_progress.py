"""SoAI - Cancellation-safe SQLite progress handler scope [backend/database/core/sqlite_progress.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from threading import Event

import aiosqlite

from core.errors.unexpected_exceptions import UNEXPECTED_RUNTIME_EXCEPTIONS
from core.sqlite.aiosqlite_cleanup import wait_for_aiosqlite_cleanup
from core.state.errors import DatabaseReadCleanupError

__all__ = ("sqlite_progress_handler",)

_PROGRESS_CLEANUP_ERRORS: tuple[type[Exception], ...] = (
    aiosqlite.Error,
    *UNEXPECTED_RUNTIME_EXCEPTIONS,
)


@asynccontextmanager
async def sqlite_progress_handler(
    connection: aiosqlite.Connection,
    should_interrupt: Callable[[], bool],
    instructions: int,
    *,
    cleanup_message: str,
) -> AsyncGenerator[None]:
    stopped = Event()

    def progress() -> int:
        return int(stopped.is_set() or should_interrupt())

    try:
        await connection.set_progress_handler(progress, instructions)
        yield
    finally:
        stopped.set()
        try:
            await wait_for_aiosqlite_cleanup(connection.set_progress_handler(lambda: 0, 0))
        except _PROGRESS_CLEANUP_ERRORS as exception:
            raise DatabaseReadCleanupError(cleanup_message, cause=exception) from exception
