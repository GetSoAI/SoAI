"""SoAI - Durable image queue replay authority [backend/database/repositories/tasks/image_queue_replay.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from dataclasses import replace

from core.errors.exceptions import StateError, ValidationError
from core.runtime.soai_identifiers import create_prefixed_hex_id
from core.studio.image_execution import ImageExecutionRecord
from core.studio.operation_policy import image_execution_replay_expired
from core.tasks.enums import TaskStatus
from core.tasks.status_policy import ACTIVE_TASK_STATUS_VALUES
from core.types.json import JSONDict
from database.core.query_execution import sync_fetch_one_as_dict, sync_fetch_one_scalar
from database.core.sqlite_values import SQLiteRowDict
from database.repositories.tasks.image_task_state import (
    PersistedImageTaskState,
    decode_image_task_state,
    store_image_execution_checkpoint,
)

__all__ = (
    "image_queue_replay_permitted",
    "sync_image_queue_replay_permitted",
    "sync_image_task_status_write_permitted",
    "sync_image_queue_lease_transition_permitted",
    "sync_image_queue_terminal_phase_permitted",
    "load_image_queue_authority",
    "sync_image_queue_owner_matches",
    "sync_advance_image_queue_authority",
)


def load_image_queue_authority(
    connection: sqlite3.Connection, task_id: str
) -> tuple[SQLiteRowDict, PersistedImageTaskState | None] | None:
    cursor = connection.execute("SELECT * FROM unified_tasks WHERE task_id = ?", (task_id,))
    cursor.row_factory = sqlite3.Row
    row = sync_fetch_one_as_dict(cursor)
    if row is None:
        return None
    try:
        owned = decode_image_task_state(row)
    except ValidationError as exception:
        raise StateError(
            "Durable image queue replay requires a valid persisted record."
        ) from exception
    return row, owned


def image_queue_replay_permitted(
    row: SQLiteRowDict, owned: PersistedImageTaskState | None, now_ms: int
) -> bool:
    if owned is None:
        return True
    if row.get("status") not in ACTIVE_TASK_STATUS_VALUES:
        return False
    if row.get("cancellation_requested_at_ms") is not None:
        return False
    if not max(owned.deadline.accepted_at_ms, owned.execution.clock_observed_at_ms) <= now_ms:
        return False
    return owned.execution.can_replay and not image_execution_replay_expired(
        owned.execution, now_ms=now_ms
    )


def sync_image_queue_replay_permitted(
    connection: sqlite3.Connection, task_id: str, *, now_ms: int
) -> bool:
    loaded = load_image_queue_authority(connection, task_id)
    if loaded is None:
        return False
    row, owned = loaded
    return image_queue_replay_permitted(row, owned, now_ms)


def sync_image_task_status_write_permitted(
    connection: sqlite3.Connection,
    task_id: str,
    *,
    status: str,
    now_ms: int,
    require_running: bool = False,
) -> bool:
    loaded = load_image_queue_authority(connection, task_id)
    if loaded is None:
        return True
    row, owned = loaded
    if owned is None:
        return True
    if status not in ACTIVE_TASK_STATUS_VALUES or status == TaskStatus.DEDUPED.value:
        return False
    if status == TaskStatus.QUEUED.value:
        return image_queue_replay_permitted(row, owned, now_ms)
    owner = sync_fetch_one_scalar(
        connection.execute(
            """SELECT lease_owner FROM orchestrator_queue_items WHERE task_id = ?
               AND (phase IN ('prefetched', 'running')
                    OR (phase = 'leased' AND lease_expires_at_ms > ?))
               AND (? = 0 OR phase = 'running')""",
            (task_id, now_ms, require_running),
        )
    )
    return isinstance(owner, str) and bool(owner)


def sync_image_queue_lease_transition_permitted(
    connection: sqlite3.Connection, task_id: str, lease_owner: str, *, now_ms: int
) -> bool:
    loaded = load_image_queue_authority(connection, task_id)
    if loaded is None:
        return False
    row, owned = loaded
    if owned is None:
        return True
    if not image_queue_replay_permitted(row, owned, now_ms):
        return False
    cursor = connection.execute(
        "SELECT lease_owner, lease_expires_at_ms FROM orchestrator_queue_items WHERE task_id = ?",
        (task_id,),
    )
    cursor.row_factory = sqlite3.Row
    lease = sync_fetch_one_as_dict(cursor)
    if lease is None or lease.get("lease_owner") != lease_owner:
        return False
    expires_at_ms = lease.get("lease_expires_at_ms")
    return isinstance(expires_at_ms, int) and expires_at_ms > now_ms


def sync_image_queue_terminal_phase_permitted(
    connection: sqlite3.Connection, task_id: str, status: str
) -> bool:
    loaded = load_image_queue_authority(connection, task_id)
    if loaded is None:
        return False
    row, owned = loaded
    if owned is None:
        return True
    return owned.terminal is not None and row.get("status") == status


def sync_image_queue_owner_matches(
    connection: sqlite3.Connection,
    task_id: str,
    expected: JSONDict | None,
) -> bool:
    loaded = load_image_queue_authority(connection, task_id)
    if loaded is None:
        return False
    _row, owned = loaded
    if owned is None:
        return expected is None
    return expected is not None and ImageExecutionRecord.from_dict(expected) == owned.execution


def sync_advance_image_queue_authority(connection: sqlite3.Connection, task_id: str) -> None:
    loaded = load_image_queue_authority(connection, task_id)
    if loaded is None:
        return
    row, owned = loaded
    if owned is not None and owned.terminal is None:
        store_image_execution_checkpoint(
            connection,
            row,
            replace(
                owned,
                orchestration={
                    **owned.orchestration,
                    "tracking_id": create_prefixed_hex_id("image-owner"),
                },
            ),
            replace(owned.execution, update_sequence=owned.execution.update_sequence + 1),
        )
