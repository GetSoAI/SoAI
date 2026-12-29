"""SoAI - Studio deletion work and receipt records [backend/core/studio/deletion_work.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.studio.deletion import StudioDeletionPhase
    from core.studio.deletion_journal import StudioRemovalEntry
    from core.types.json import JSONDict

__all__ = (
    "STUDIO_RETAINED_REMOVAL_SUMMARY_LIMIT",
    "StudioDeletionPurge",
    "StudioDeletionReceipt",
    "StudioDeletionTarget",
    "StudioDeletionWork",
)


STUDIO_RETAINED_REMOVAL_SUMMARY_LIMIT = 50


@dataclass(frozen=True, slots=True)
class StudioDeletionReceipt:
    created: bool
    content: JSONDict


@dataclass(frozen=True, slots=True)
class StudioDeletionTarget:
    task_id: str
    phase: StudioDeletionPhase
    entry: StudioRemovalEntry | None
    inventory_ready: bool
    has_retained_entries: bool
    attempt_started_at_ms: int


@dataclass(frozen=True, slots=True)
class StudioDeletionWork:
    request_id: str
    user_id: int
    step: int
    targets: tuple[StudioDeletionTarget, ...]
    after_task_id: str | None
    sweep_progressed: bool


class StudioDeletionPurge(StrEnum):
    PURGED = "purged"
    CONTINUE = "continue"
    BLOCKED = "blocked"
