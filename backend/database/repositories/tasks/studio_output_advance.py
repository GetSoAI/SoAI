"""SoAI - Atomic rollover of one settled Studio output [backend/database/repositories/tasks/studio_output_advance.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from dataclasses import replace
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError
from core.serialization.json import serialize_json_compact_stable_strict
from core.studio.image_artifacts import encode_image_artifact_outcome
from core.studio.image_execution import ImageExecutionRecord, ImageExecutionSafety
from core.studio.output_progress import can_continue_studio_output
from core.tasks.status_policy import RUNNING_TASK_STATUS_VALUES
from core.timing.epoch import epoch_ms
from database.core.savepoints import SQLiteSavepoint
from database.repositories.tasks.image_execution_transitions import load_active_image_execution
from database.repositories.tasks.orchestrator_queue_phases import QUEUE_PHASE_RUNNING
from database.repositories.tasks.orchestrator_queue_ready_transitions import (
    sync_move_orchestrator_queue_item_to_ready,
)
from database.repositories.tasks.orchestrator_queue_sequence import reserve_next_enqueue_sequence
from database.repositories.tasks.studio_account_access import require_image_account_access
from database.repositories.tasks.studio_deletion_claims import (
    sync_has_active_studio_deletion_claim,
)

if TYPE_CHECKING:
    from core.orchestrator.request_priority import RequestPriorityAssignment
    from database.repositories.tasks.internal_protocols import DatabaseTasksQueueCoreOwnerProtocol

__all__ = ("advance_studio_output",)


async def advance_studio_output(
    self: DatabaseTasksQueueCoreOwnerProtocol,
    task_id: str,
    tracking_id: str,
    expected: ImageExecutionRecord,
    priority: RequestPriorityAssignment,
) -> bool:
    return await self.core.writer.queue_write_operation(
        _advance, task_id, tracking_id, expected, priority, retain_resources_until_complete=True
    )


def _advance(
    connection: sqlite3.Connection,
    task_id: str,
    tracking_id: str,
    expected: ImageExecutionRecord,
    priority: RequestPriorityAssignment,
) -> bool:
    with SQLiteSavepoint(connection, "studio_output_advance"):
        loaded = load_active_image_execution(connection, task_id)
        if loaded is None:
            return False
        row, owned = loaded
        execution = owned.execution
        archived = execution.archived_outputs
        queue_owned = row.get("queue_phase") == QUEUE_PHASE_RUNNING and bool(row.get("queue_owner"))
        if (
            not queue_owned
            or row.get("status") not in RUNNING_TASK_STATUS_VALUES
            or row.get("cancellation_requested_at_ms") is not None
            or owned.orchestration.get("tracking_id") != tracking_id
            or not expected.matches_checkpoint_allowing_availability(execution)
        ):
            return False
        if sync_has_active_studio_deletion_claim(connection, task_id):
            return False
        if (
            archived is None
            or execution.safety is not ImageExecutionSafety.OUTPUTS_STAGED
            or archived.settled + 1 >= archived.total
            or not can_continue_studio_output(execution.outcomes[0])
        ):
            return False
        require_image_account_access(connection, row, owned)
        now_ms = epoch_ms()
        if now_ms < execution.clock_observed_at_ms:
            raise StateError("Studio output settlement clock moved behind its checkpoint.")
        context = owned.active_context
        if context is None:
            raise StateError("Studio output settlement requires an active orchestration context.")
        if priority.priority != context.priority_assignment.priority:
            raise StateError("Studio output settlement cannot change its service tier.")
        output = execution.outcomes[0]
        output_index = archived.settled
        connection.execute(
            """INSERT INTO studio_output_archive (task_id, output_index, outcome, execution_snapshot)
               VALUES (?, ?, ?, ?)""",
            (
                task_id,
                output_index,
                serialize_json_compact_stable_strict(
                    encode_image_artifact_outcome(replace(output, index=output_index))
                ),
                serialize_json_compact_stable_strict(execution.snapshot.to_dict()),
            ),
        )
        selected_id = execution.snapshot.universal_id
        next_execution = replace(
            execution,
            execution_started_at_ms=None,
            clock_observed_at_ms=now_ms,
            safety=ImageExecutionSafety.UNATTEMPTED,
            attempt_token=None,
            authorized_attempts=0,
            outcomes=(),
            archived_outputs=archived.include(output),
            update_sequence=execution.update_sequence + 1,
        )
        successor = replace(
            context,
            execution_universal_ids=(
                selected_id,
                *(
                    candidate.snapshot.universal_id
                    for candidate in owned.recipe.accepted_candidates
                    if candidate.snapshot.universal_id != selected_id
                ),
            ),
            excluded_universal_ids=frozenset(),
            execution_generation=context.execution_generation + 1,
            image_execution=next_execution,
            priority_assignment=priority,
            is_requeued=True,
        )
        changed = connection.execute(
            """UPDATE unified_tasks SET status = 'queued', orchestration_state = ?,
                      status_message = NULL, progress_details = NULL, updated_at_ms = ?
               WHERE task_id = ? AND orchestration_state = ? AND cancellation_requested_at_ms IS NULL
                 AND EXISTS (SELECT 1 FROM orchestrator_queue_items
                             WHERE task_id = ? AND phase = ? AND lease_owner = ?)""",
            (
                serialize_json_compact_stable_strict(successor.to_persistable_dict()),
                now_ms,
                task_id,
                row["orchestration_state"],
                task_id,
                QUEUE_PHASE_RUNNING,
                row["queue_owner"],
            ),
        ).rowcount
        if changed != 1 or not sync_move_orchestrator_queue_item_to_ready(
            connection,
            task_id=task_id,
            enqueue_seq=reserve_next_enqueue_sequence(connection),
            available_at_ms=now_ms,
            now_ms=now_ms,
            allowed_source_phases=(QUEUE_PHASE_RUNNING,),
            expected_image_execution=next_execution.to_dict(),
        ):
            raise StateError("Studio output settlement lost its durable queue owner.")
        connection.execute(
            """UPDATE orchestrator_queue_items SET priority_order_at_ms = ?, attempt_count = 0
               WHERE task_id = ?""",
            (round(priority.priority_order * 1000), task_id),
        )
        return True
