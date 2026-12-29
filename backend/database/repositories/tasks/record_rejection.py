"""SoAI - Isolated terminal rejection retaining malformed owned task records [backend/database/repositories/tasks/record_rejection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.errors.error_types import ErrorType
from core.errors.exceptions import StateError, ValidationError
from core.serialization.json import serialize_json_compact_stable_strict
from core.serialization.json_parsing import parse_strict_json
from core.studio.rejected_record import IMAGE_RECORD_REJECTION_MESSAGE, ImageRecordRejection
from core.studio.task_metadata import has_image_task_metadata
from core.tasks.enums import TaskStatus
from core.tasks.status_policy import ACTIVE_TASK_STATUS_VALUES
from core.tasks.type_catalog import TASK_TYPE_TEXT_TRANSLATION
from core.timing.epoch import epoch_ms
from core.translation.recovery import TRANSLATION_RECORD_REJECTION_MESSAGE
from core.types.json import JSONDict
from core.users.user_id import require_strict_user_id
from database.core.query_execution import sync_fetch_one_as_dict
from database.core.sqlite_values import SQLiteValue
from database.repositories.tasks.image_task_state import decode_image_task_state
from database.repositories.tasks.orchestrator_queue_phases import QUEUE_PHASE_FAILED
from database.repositories.tasks.translation_workspace import settle_translation_workspace

__all__ = (
    "decode_retained_task_record",
    "has_image_record_sections",
    "sync_reject_invalid_image_records",
    "sync_reject_invalid_owned_record",
)


def decode_retained_task_record(value: SQLiteValue) -> JSONDict | None:
    if value is None:
        return {}
    if not isinstance(value, str):
        return None
    try:
        decoded = parse_strict_json(value, reject_duplicate_keys=True)
        return decoded if isinstance(decoded, dict) else None
    except ValueError:
        return None


def has_image_record_sections(metadata: JSONDict | None, state: JSONDict | None) -> bool:
    return (metadata is not None and has_image_task_metadata(metadata)) or (
        state is not None and "image_execution" in state
    )


def sync_reject_invalid_image_records(
    connection: sqlite3.Connection, task_ids: tuple[str, ...]
) -> None:
    for task_id in task_ids:
        cursor = connection.execute("SELECT * FROM unified_tasks WHERE task_id = ?", (task_id,))
        cursor.row_factory = sqlite3.Row
        row = sync_fetch_one_as_dict(cursor)
        if row is None or row.get("status") not in ACTIVE_TASK_STATUS_VALUES:
            continue
        try:
            decode_image_task_state(row)
        except (ValidationError, StateError):
            if sync_reject_invalid_owned_record(connection, task_id, now_ms=epoch_ms()) is None:
                raise


def sync_reject_invalid_owned_record(
    connection: sqlite3.Connection, task_id: str, *, now_ms: int
) -> str | None:
    cursor = connection.execute("SELECT * FROM unified_tasks WHERE task_id = ?", (task_id,))
    cursor.row_factory = sqlite3.Row
    row = sync_fetch_one_as_dict(cursor)
    if row is None or row.get("status") not in ACTIVE_TASK_STATUS_VALUES:
        return None
    raw_metadata, raw_state, raw_result = (
        row.get("metadata"),
        row.get("orchestration_state"),
        row.get("result"),
    )
    metadata, state = decode_retained_task_record(raw_metadata), decode_retained_task_record(
        raw_state
    )
    translation = row.get("task_type") == TASK_TYPE_TEXT_TRANSLATION
    known_image = has_image_record_sections(metadata, state)
    if (
        not (known_image or translation)
        or (raw_metadata is not None and not isinstance(raw_metadata, str))
        or (raw_result is not None and not isinstance(raw_result, str))
    ):
        return None
    rejection = ImageRecordRejection(raw_metadata if metadata is None else None, raw_result)
    retained_metadata = dict(metadata or {})
    retained_metadata["translation_record_rejected" if translation else "image_record_rejected"] = (
        True
    )
    evidence = (
        {
            "type": "translation_record_rejection",
            "retained_metadata": raw_metadata,
            "retained_result": raw_result,
        }
        if translation
        else rejection.to_dict()
    )
    message = (
        TRANSLATION_RECORD_REJECTION_MESSAGE if translation else IMAGE_RECORD_REJECTION_MESSAGE
    )
    changed = connection.execute(
        """UPDATE unified_tasks SET status = ?, metadata = ?, result = ?,
           error_code = 503, error_type = ?, error_message = ?, public_error_message = ?,
           status_message = ?, completed_at_ms = ?, updated_at_ms = ?
           WHERE task_id = ? AND status = ? AND orchestration_state IS ? AND metadata IS ? AND result IS ?""",
        (
            TaskStatus.FAILED.value,
            serialize_json_compact_stable_strict(retained_metadata),
            serialize_json_compact_stable_strict(evidence),
            "translation_failed" if translation else ErrorType.SERVER_ERROR.value,
            message,
            message,
            message,
            now_ms,
            now_ms,
            task_id,
            row["status"],
            raw_state,
            raw_metadata,
            raw_result,
        ),
    ).rowcount
    if changed != 1:
        return None
    if translation:
        settle_translation_workspace(
            connection, require_strict_user_id(row.get("user_id")), task_id, TaskStatus.FAILED, None
        )
    connection.execute(
        """UPDATE orchestrator_queue_items SET phase = ?, lease_owner = NULL,
           lease_expires_at_ms = NULL, updated_at_ms = ? WHERE task_id = ?""",
        (QUEUE_PHASE_FAILED, now_ms, task_id),
    )
    previous_status = row["status"]
    return previous_status if isinstance(previous_status, str) else None
