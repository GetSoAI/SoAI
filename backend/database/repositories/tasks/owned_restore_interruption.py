"""SoAI - Transactional interruption of restored owned operations [backend/database/repositories/tasks/owned_restore_interruption.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.errors.exceptions import StateError, ValidationError
from core.studio.image_terminal_result import ImageFinalizationClaim
from core.tasks.status_policy import ACTIVE_TASK_STATUS_VALUES, active_task_status_placeholders
from core.tasks.type_catalog import TASK_TYPE_TEXT_TRANSLATION
from core.timing.epoch import epoch_ms
from core.translation.lifecycle import TranslationFinalizationClaim
from core.translation.recovery import TRANSLATION_RESTORE_MESSAGE
from database.core.query_execution import sync_fetch_all_as_dicts
from database.repositories.tasks.image_task_state import decode_image_task_state
from database.repositories.tasks.record_rejection import sync_reject_invalid_owned_record
from database.repositories.tasks.terminal_commit import sync_interrupt_owned_task
from database.repositories.tasks.translation_task_state import decode_translation_task_state
from database.schema_version import (
    ensure_supported_database_schema_version,
    read_database_schema_version,
)

__all__ = ("sync_interrupt_restored_owned_tasks",)

_RESTORE_INTERRUPTION_MESSAGE = "This image operation was interrupted by database restore and cannot be resumed safely. Review its saved outputs before submitting a new request."


def sync_interrupt_restored_owned_tasks(connection: sqlite3.Connection) -> int:
    version = read_database_schema_version(connection)
    ensure_supported_database_schema_version(version)
    if version < 5:
        return 0
    rows = sync_fetch_all_as_dicts(
        connection.execute(
            f"SELECT * FROM unified_tasks WHERE status IN ({active_task_status_placeholders()})",
            ACTIVE_TASK_STATUS_VALUES,
        )
    )
    interrupted = 0
    for row in rows:
        task_id = row["task_id"]
        if not isinstance(task_id, str):
            raise StateError("Restored image interruption requires its persisted task identity.")
        try:
            if row.get("task_type") == TASK_TYPE_TEXT_TRANSLATION:
                translation = decode_translation_task_state(row)
                if translation is None or not sync_interrupt_owned_task(
                    connection,
                    row,
                    TRANSLATION_RESTORE_MESSAGE,
                    translation_claim=TranslationFinalizationClaim(
                        translation.context.tracking_id, translation.checkpoint
                    ),
                ):
                    raise StateError("Restored translation could not retain its terminal result.")
                interrupted += 1
                continue
            owned = decode_image_task_state(row)
        except (StateError, ValidationError) as exception:
            if sync_reject_invalid_owned_record(connection, task_id, now_ms=epoch_ms()) is None:
                raise StateError(
                    "Restored active task ownership could not be reconciled safely."
                ) from exception
            interrupted += 1
            continue
        if owned is None:
            continue
        tracking_id, status = owned.orchestration.get("tracking_id"), row["status"]
        if not isinstance(tracking_id, str) or not isinstance(status, str):
            raise StateError("Restored image interruption lost its recorded routing owner.")
        updated = sync_interrupt_owned_task(
            connection,
            row,
            _RESTORE_INTERRUPTION_MESSAGE,
            image_claim=ImageFinalizationClaim(
                owned.execution, tracking_id, status, owner_settlement_required=True
            ),
        )
        if not updated:
            raise StateError("Restored image interruption lost its conditional terminal owner.")
        interrupted += 1
    return interrupted
