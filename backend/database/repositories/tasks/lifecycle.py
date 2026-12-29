"""SoAI - Database tasks lifecycle operations [backend/database/repositories/tasks/lifecycle.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError
from core.serialization.json import serialize_json_compact_stable_strict
from core.serialization.json_parsing import parse_json_dict
from core.tasks.image_orchestration_context import merge_image_orchestration_context
from core.tasks.orchestration_context import OrchestrationContext
from core.tasks.status_policy import (
    ACTIVE_TASK_STATUS_VALUES,
    active_task_status_placeholders,
)
from core.tasks.translation_orchestration import select_translation_orchestration_context
from core.tasks.type_catalog import TASK_TYPE_BACKEND_INSTALL, TASK_TYPE_TEXT_TRANSLATION
from core.timing.epoch import epoch_ms
from database.core.query_execution import sync_fetch_one_as_dict
from database.core.savepoints import SQLiteSavepoint
from database.repositories.tasks.backend_install_reboot import sync_wake_cancelled_backend_install
from database.repositories.tasks.image_routing_transition import resolve_conditional_image_routing
from database.repositories.tasks.orchestrator_queue_phases import (
    sync_update_queue_phase_for_status,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from database.repositories.tasks.internal_protocols import (
        DatabaseTasksCoreAndSecretsOwnerProtocol,
    )

__all__ = (
    "update_orchestration_state",
    "update_cancellation_requested_at_ms",
    "update_cancellation_requested_at_ms_for_cancellation_id",
    "sync_update_cancellation_requested_at_ms",
    "sync_update_cancellation_requested_at_ms_for_cancellation_id",
    "sync_update_orchestration_state",
)


def sync_update_orchestration_state(
    conn: sqlite3.Connection,
    task_id: str,
    orchestration_state: JSONDict | None,
    *,
    reject_cancelled: bool = False,
    expected_image_state: JSONDict | None = None,
) -> bool:
    if expected_image_state is not None:
        orchestration_state = resolve_conditional_image_routing(
            conn, task_id, orchestration_state, expected_image_state
        )
        if orchestration_state is None:
            return False
    else:
        orchestration_state = _preserve_image_checkpoint(conn, task_id, orchestration_state)
    state_json = (
        None
        if orchestration_state is None
        else serialize_json_compact_stable_strict(orchestration_state)
    )
    updated_at_ms = epoch_ms()
    cursor = conn.execute(
        f"""
        UPDATE unified_tasks
        SET orchestration_state = ?, updated_at_ms = ?
        WHERE task_id = ? AND status IN ({active_task_status_placeholders()})
          AND (? = 0 OR cancellation_requested_at_ms IS NULL)
        """,
        (state_json, updated_at_ms, task_id, *ACTIVE_TASK_STATUS_VALUES, reject_cancelled),
    )
    if cursor.rowcount > 0 and orchestration_state:
        routing_key = orchestration_state.get("routing_key")
        plugin_name = orchestration_state.get("plugin_name")
        dedup_hash = orchestration_state.get("dedup_hash")
        dedup_lead_task_id = orchestration_state.get("dedup_lead_task_id")
        normalized_routing_key = (
            routing_key if isinstance(routing_key, str) and routing_key else None
        )
        normalized_plugin_name = (
            plugin_name if isinstance(plugin_name, str) and plugin_name else None
        )
        normalized_dedup_hash = dedup_hash if isinstance(dedup_hash, str) and dedup_hash else None
        normalized_dedup_lead_task_id = (
            dedup_lead_task_id
            if isinstance(dedup_lead_task_id, str) and dedup_lead_task_id
            else None
        )
        conn.execute(
            """
            UPDATE orchestrator_queue_items
               SET routing_key = CASE
                       WHEN ? IS NULL THEN routing_key
                       ELSE ?
                   END,
                   plugin_name = ?,
                   dedup_hash = ?,
                   dedup_lead_task_id = ?,
                   updated_at_ms = ?
             WHERE task_id = ?
            """,
            (
                normalized_routing_key,
                normalized_routing_key,
                normalized_plugin_name,
                normalized_dedup_hash,
                normalized_dedup_lead_task_id,
                updated_at_ms,
                task_id,
            ),
        )
    return cursor.rowcount > 0


def _preserve_image_checkpoint(
    connection: sqlite3.Connection,
    task_id: str,
    incoming: JSONDict | None,
) -> JSONDict | None:
    row = sync_fetch_one_as_dict(
        connection.execute(
            f"""
        SELECT task_type, orchestration_state,
               CASE WHEN json_valid(metadata) THEN
                   json_type(metadata, '$.image_recipe') IS NOT NULL
                   OR json_type(metadata, '$.studio_submission') IS NOT NULL
                   ELSE 0 END AS image_metadata,
               CASE WHEN json_valid(orchestration_state) THEN
                   json_type(orchestration_state, '$.image_execution') IS NOT NULL
                   ELSE 0 END AS image_execution
          FROM unified_tasks WHERE task_id = ?
           AND status IN ({active_task_status_placeholders()})
        """,
            (task_id, *ACTIVE_TASK_STATUS_VALUES),
        )
    )
    if row is None:
        return incoming
    if row.get("task_type") == TASK_TYPE_TEXT_TRANSLATION:
        raw_state = row.get("orchestration_state")
        if not isinstance(raw_state, str) or incoming is None:
            raise StateError("Translation work cannot discard its checkpoint.")
        current = OrchestrationContext.from_persisted_dict(
            parse_json_dict(raw_state, reject_duplicate_keys=True)
        )
        proposed = OrchestrationContext.from_persisted_dict(incoming)
        if current.translation_checkpoint is None or proposed.translation_checkpoint is None:
            raise StateError("Translation work requires its accepted checkpoint.")
        if proposed.translation_checkpoint.sequence > current.translation_checkpoint.sequence:
            raise StateError("Translation checkpoints require their conditional writer.")
        return select_translation_orchestration_context(current, proposed).to_persistable_dict()
    if not row.get("image_metadata") and not row.get("image_execution"):
        if incoming is not None and (
            "image_execution" in incoming or "translation_checkpoint" in incoming
        ):
            raise StateError("Image execution requires atomic image admission.")
        return incoming
    raw_current = row.get("orchestration_state")
    if not isinstance(raw_current, str) or incoming is None or not row.get("image_metadata"):
        raise StateError("Accepted image work cannot discard its execution ownership.")
    current = OrchestrationContext.from_persisted_dict(
        parse_json_dict(raw_current, reject_duplicate_keys=True)
    )
    current_execution = current.image_execution
    if current_execution is None:
        raise StateError("Accepted image work is missing its execution ownership.")
    proposed = OrchestrationContext.from_persisted_dict(incoming)
    if (
        proposed.image_execution is not None
        and proposed.image_execution.update_sequence > current_execution.update_sequence
    ):
        raise StateError("Image execution authority requires its conditional transition owner.")
    return merge_image_orchestration_context(current, proposed).to_persistable_dict()


def _settle_cancellation_writes(
    connection: sqlite3.Connection, cursor: sqlite3.Cursor, now_ms: int
) -> int:
    pending_installs = [
        task_id
        for task_id, task_type, status in cursor
        if task_type == TASK_TYPE_BACKEND_INSTALL and status == "input_required"
    ]
    for task_id in pending_installs:
        sync_wake_cancelled_backend_install(connection, task_id, now_ms)
    return cursor.rowcount


def sync_update_cancellation_requested_at_ms(
    conn: sqlite3.Connection,
    task_id: str,
    cancellation_requested_at_ms: int,
) -> bool:
    updated_at_ms = epoch_ms()
    with SQLiteSavepoint(conn, "request_task_cancellation"):
        cursor = conn.execute(
            f"""
            UPDATE unified_tasks
            SET cancellation_requested_at_ms = ?, updated_at_ms = ?
            WHERE task_id = ? AND status IN ({active_task_status_placeholders()})
            RETURNING task_id, task_type, status
            """,
            (cancellation_requested_at_ms, updated_at_ms, task_id, *ACTIVE_TASK_STATUS_VALUES),
        )
        count = _settle_cancellation_writes(conn, cursor, updated_at_ms)
        if count > 0:
            sync_update_queue_phase_for_status(conn, task_id, task_status="queued")
        return count > 0


def sync_update_cancellation_requested_at_ms_for_cancellation_id(
    conn: sqlite3.Connection,
    cancellation_id: str,
    cancellation_requested_at_ms: int,
) -> int:
    updated_at_ms = epoch_ms()
    with SQLiteSavepoint(conn, "request_task_cancellation"):
        cursor = conn.execute(
            f"""
            UPDATE unified_tasks
            SET cancellation_requested_at_ms = ?,
                updated_at_ms = ?
            WHERE cancellation_id = ?
              AND cancellation_requested_at_ms IS NULL
              AND status IN ({active_task_status_placeholders()})
            RETURNING task_id, task_type, status
            """,
            (
                cancellation_requested_at_ms,
                updated_at_ms,
                cancellation_id,
                *ACTIVE_TASK_STATUS_VALUES,
            ),
        )
        return _settle_cancellation_writes(conn, cursor, updated_at_ms)


async def update_orchestration_state(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    task_id: str,
    orchestration_state: JSONDict | None,
    *,
    reject_cancelled: bool = False,
    expected_image_state: JSONDict | None = None,
) -> bool:
    return await self.core.writer.queue_write_operation(
        sync_update_orchestration_state,
        task_id,
        orchestration_state,
        retain_resources_until_complete=True,
        reject_cancelled=reject_cancelled,
        expected_image_state=expected_image_state,
    )


async def update_cancellation_requested_at_ms(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    task_id: str,
    cancellation_requested_at_ms: int,
) -> bool:
    return await self.core.writer.queue_write_operation(
        sync_update_cancellation_requested_at_ms, task_id, cancellation_requested_at_ms
    )


async def update_cancellation_requested_at_ms_for_cancellation_id(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    cancellation_id: str,
    cancellation_requested_at_ms: int,
) -> int:
    return await self.core.writer.queue_write_operation(
        sync_update_cancellation_requested_at_ms_for_cancellation_id,
        cancellation_id,
        cancellation_requested_at_ms,
    )
