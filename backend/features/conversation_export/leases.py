"""SoAI - Conversation PDF export worker and artifact leases [backend/features/conversation_export/leases.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections import Counter
from collections.abc import Generator
from contextlib import contextmanager
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.concurrency.lock_registry import TTLAsyncLockRegistry

__all__ = ("ConversationPdfExportLeases",)


class ConversationPdfExportLeases:
    def __init__(self, owners: TTLAsyncLockRegistry[str]) -> None:
        self.owners = owners
        self._readers: Counter[str] = Counter()

    def has_readers(self, task_id: str) -> bool:
        return task_id in self._readers

    @contextmanager
    def read(self, task_id: str) -> Generator[None]:
        self._readers[task_id] += 1
        try:
            yield
        finally:
            self._readers[task_id] -= 1
            if not self._readers[task_id]:
                del self._readers[task_id]
