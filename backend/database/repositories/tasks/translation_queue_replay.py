"""SoAI - Translation queue rejection and recovery authority [backend/database/repositories/tasks/translation_queue_replay.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from core.database.task_requests import DurableQueueRejection
from core.errors.exceptions import StateError, ValidationError
from core.tasks.status_policy import ACTIVE_TASK_STATUS_VALUES, active_task_status_placeholders
from core.tasks.type_catalog import TASK_TYPE_TEXT_TRANSLATION
from core.timing.epoch import epoch_ms
from core.translation.lifecycle import TranslationFinalizationClaim
from core.translation.recovery import (
    TRANSLATION_CLOCK_ROLLBACK_MESSAGE,
    TRANSLATION_INTERRUPTED_MESSAGE,
)
from database.core.query_execution import sync_fetch_all_as_dicts
from database.core.sqlite_values import SQLiteRowDict
from database.repositories.tasks.record_rejection import sync_reject_invalid_owned_record
from database.repositories.tasks.terminal_commit import sync_interrupt_owned_task
from database.repositories.tasks.translation_task_state import (
    decode_translation_task_state,
    translation_queue_replay_permitted,
)

if TYPE_CHECKING:
    from database.repositories.tasks.internal_protocols import DatabaseTasksQueueCoreOwnerProtocol

__all__ = (
    "reject_invalid_translation_records",
    "sync_reject_invalid_translation_records",
    "sync_resolve_translation_queue_replay",
)


def sync_resolve_translation_queue_replay(
    connection: sqlite3.Connection, row: SQLiteRowDict, now_ms: int
) -> tuple[bool, DurableQueueRejection | None]:
    task_id = row.get("task_id")
    if not isinstance(task_id, str):
        raise StateError("Translation queue requires its accepted task identity.")
    try:
        owned = decode_translation_task_state(row)
        if owned is None:
            raise StateError("Translation queue lost its accepted operation.")
    except (StateError, ValidationError):
        rejected_status = sync_reject_invalid_owned_record(connection, task_id, now_ms=now_ms)
        return False, (
            DurableQueueRejection(task_id, rejected_status) if rejected_status is not None else None
        )
    clock_rollback = now_ms < owned.checkpoint.observed_at_ms
    if clock_rollback or owned.checkpoint.may_have_executed:
        message = (
            TRANSLATION_CLOCK_ROLLBACK_MESSAGE
            if clock_rollback
            else TRANSLATION_INTERRUPTED_MESSAGE
        )
        if sync_interrupt_owned_task(
            connection,
            row,
            message,
            translation_claim=TranslationFinalizationClaim(
                owned.context.tracking_id, owned.checkpoint
            ),
        ):
            previous = row.get("status")
            if not isinstance(previous, str):
                raise StateError("Interrupted translation lost its previous task status.")
            return False, DurableQueueRejection(task_id, previous)
        return False, None
    return translation_queue_replay_permitted(row, owned, now_ms), None


def sync_reject_invalid_translation_records(connection: sqlite3.Connection) -> int:
    rows = sync_fetch_all_as_dicts(
        connection.execute(
            f"SELECT * FROM unified_tasks WHERE task_type = ? AND status IN ({active_task_status_placeholders()})",
            (TASK_TYPE_TEXT_TRANSLATION, *ACTIVE_TASK_STATUS_VALUES),
        )
    )
    rejected = 0
    for row in rows:
        try:
            decode_translation_task_state(row)
        except (StateError, ValidationError) as exception:
            task_id = row.get("task_id")
            if not isinstance(task_id, str):
                raise StateError("Malformed translation lost its accepted identity.") from exception
            if sync_reject_invalid_owned_record(connection, task_id, now_ms=epoch_ms()) is not None:
                rejected += 1
    return rejected


async def reject_invalid_translation_records(self: DatabaseTasksQueueCoreOwnerProtocol) -> int:
    return await self.core.writer.queue_write_operation(sync_reject_invalid_translation_records)
