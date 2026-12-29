"""SoAI - Durable queue ready transitions [backend/database/repositories/tasks/orchestrator_queue_ready_transitions.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.tasks.status_policy import (
    ACTIVE_TASK_STATUS_VALUES,
)
from core.types.json import JSONDict
from database.repositories.tasks.image_queue_replay import (
    sync_advance_image_queue_authority,
    sync_image_queue_owner_matches,
    sync_image_queue_replay_permitted,
)
from database.repositories.tasks.orchestrator_queue_phases import (
    QUEUE_PHASE_LEASED,
    QUEUE_PHASE_READY,
)
from database.repositories.tasks.orchestrator_queue_task_predicates import (
    active_task_exists_clause,
)
from database.repositories.tasks.translation_task_state import (
    sync_translation_queue_replay_permitted,
)

__all__ = ("sync_move_orchestrator_queue_item_to_ready",)


def sync_move_orchestrator_queue_item_to_ready(
    conn: sqlite3.Connection,
    *,
    task_id: str,
    enqueue_seq: int,
    available_at_ms: int,
    now_ms: int,
    allowed_source_phases: tuple[str, ...] | None = None,
    expected_image_execution: JSONDict | None = None,
    expected_lease_owner: str | None = None,
) -> bool:
    if allowed_source_phases is not None and not allowed_source_phases:
        return False
    if not sync_translation_queue_replay_permitted(conn, task_id, now_ms=now_ms):
        return False
    if not sync_image_queue_replay_permitted(conn, task_id, now_ms=now_ms):
        return False
    if (
        expected_lease_owner is None or expected_image_execution is not None
    ) and not sync_image_queue_owner_matches(conn, task_id, expected_image_execution):
        return False
    phase_clause = ""
    if allowed_source_phases is not None:
        placeholders = ", ".join("?" for _ in allowed_source_phases)
        phase_clause = f"AND phase IN ({placeholders})"
    updated = (
        conn.execute(
            f"""
            UPDATE orchestrator_queue_items
               SET phase = ?,
                   enqueue_seq = ?,
                   available_at_ms = ?,
                   lease_owner = NULL,
                   lease_expires_at_ms = NULL,
                   updated_at_ms = ?
             WHERE task_id = ?
               {phase_clause}
               AND (? IS NULL OR (lease_owner = ? AND phase = ?))
               {active_task_exists_clause()}
            """,
            (
                QUEUE_PHASE_READY,
                enqueue_seq,
                available_at_ms,
                now_ms,
                task_id,
                *(allowed_source_phases or ()),
                expected_lease_owner,
                expected_lease_owner,
                QUEUE_PHASE_LEASED,
                *ACTIVE_TASK_STATUS_VALUES,
            ),
        ).rowcount
        > 0
    )
    if updated:
        sync_advance_image_queue_authority(conn, task_id)
    return updated
