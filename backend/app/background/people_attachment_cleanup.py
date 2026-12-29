"""SoAI - Leased private attachment reclamation [backend/app/background/people_attachment_cleanup.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import re
from collections.abc import Generator
from itertools import islice

from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.database.protocols import DatabaseCoreProtocol
from core.errors.exception_logging import log_exception
from core.errors.exceptions import PreconditionError, SecurityError, StateError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.files.anchored_directory import open_anchored_workspace
from core.files.private_storage import PrivateStorage
from core.logging.trace import get_logger
from core.people_chat.content import attachment_path, private_identity
from core.timing.constants import CONTROL_TIMEOUT_SEC
from database.repositories.people_chat.cleanup import (
    cleanup_batch,
    confirm_unlinked,
    orphan_candidates,
    reclaim_threads,
    revoke_expired,
)

LOGGER_NAME = "SoAI.app.background.people_attachment_cleanup"
OPERATION_CLEANUP = "people.cleanup"
CLEANUP_ERRORS: tuple[type[Exception], ...] = (
    OSError,
    StateError,
    PreconditionError,
    SecurityError,
    *RECOVERABLE_EXCEPTIONS,
)


def _scan(root: str) -> Generator[str]:
    with open_anchored_workspace(root) as directory:
        with os.scandir(root) as entries:
            metadata = os.stat(root, follow_symlinks=False)
            if directory.identity != (metadata.st_dev, metadata.st_ino):
                raise StateError("Private file root changed.")
            for entry in entries:
                yield entry.name


def _remove(root: str, key: str) -> None:
    if not os.path.lexists(root):
        return
    with open_anchored_workspace(root) as directory:
        try:
            descriptor = directory.open_file(key)
            try:
                private_identity(descriptor)
            finally:
                os.close(descriptor)
            directory.remove_file(key)
        except FileNotFoundError:
            if os.path.lexists(attachment_path(root, key)):
                raise
        directory.flush()


class PeopleAttachmentCleanup:
    def __init__(self, storage: PrivateStorage, database: DatabaseCoreProtocol) -> None:
        self.storage = storage
        self.database = database
        self._threads = ""
        self._after = (0, "")
        self._entries: Generator[str] | None = None

    def close(self) -> None:
        if self._entries is not None:
            self._entries.close()
            self._entries = None

    def _next_files(self) -> list[str]:
        if self._entries is None:
            if not os.path.lexists(self.storage.people_root):
                return []
            self._entries = _scan(self.storage.people_root)
        names = list(islice(self._entries, 64))
        if len(names) < 64:
            self.close()
        return [name for name in names if re.fullmatch("[0-9a-f]{32}", name)]

    async def run(self) -> None:
        write = self.database.writer.queue_write_operation
        self._threads = await write(reclaim_threads, self._threads)
        batch = await write(cleanup_batch, self._after)
        self._after = batch[-1] if batch else (0, "")
        keys = [key for _, key in batch]
        deadline = deadline_after(CONTROL_TIMEOUT_SEC)
        names = await run_joined_thread_call(
            self._next_files,
            task_name="people-orphan-scan",
            pool=self.storage.pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
        )
        if names:
            keys.extend(await write(orphan_candidates, names))
        for key in keys:
            try:
                path = attachment_path(self.storage.people_root, key)
                async with self.storage.locks.lock_many_before((path,), deadline):
                    if await write(
                        revoke_expired,
                        key,
                        retain_resources_until_complete=True,
                        return_committed_result=True,
                    ):
                        await run_joined_thread_call(
                            _remove,
                            self.storage.people_root,
                            key,
                            task_name="people-file-reclamation",
                            pool=self.storage.pool,
                            admission_deadline=deadline,
                            retain_resources_until_complete=True,
                        )
                        await write(confirm_unlinked, key)
            except CLEANUP_ERRORS as exception:
                log_exception(
                    get_logger(LOGGER_NAME),
                    exception,
                    message="Private attachment cleanup deferred.",
                    operation=OPERATION_CLEANUP,
                    level="warning",
                )
                if isinstance(exception, TimeoutError):
                    break


__all__ = ("PeopleAttachmentCleanup",)
