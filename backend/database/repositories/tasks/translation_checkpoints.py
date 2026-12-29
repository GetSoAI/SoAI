"""SoAI - Conditional durable translation execution writes [backend/database/repositories/tasks/translation_checkpoints.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError, ValidationError
from core.serialization.json import serialize_json_compact_stable_strict
from core.serialization.json_parsing import parse_json_dict
from core.tasks.enums import TaskStatus
from core.tasks.orchestration_context import OrchestrationContext
from core.tasks.translation_orchestration import select_translation_orchestration_context
from core.tasks.type_catalog import TASK_TYPE_TEXT_TRANSLATION
from core.timing.epoch import epoch_ms
from core.translation.admission import TRANSLATION_MANIFEST_KEY
from core.translation.checkpoint import TranslationInvocationState
from core.translation.execution_contract import (
    select_translation_checkpoint,
    validate_translation_checkpoint,
)
from core.translation.lifecycle import TranslationCheckpointWrite
from core.translation.manifest import TranslationManifest, translation_fingerprint
from core.translation.recovery import TRANSLATION_CLOCK_ROLLBACK_MESSAGE
from core.translation.request_errors import build_translation_request_error
from core.translation.results import build_owned_translation_result
from core.translation.segments import TranslationBatchResult
from core.types.json import JSONDict
from core.users.user_id import require_strict_user_id
from core.validation.strict_numbers import require_non_negative_int_strict
from database.core.query_execution import sync_fetch_one_as_dict
from database.core.savepoints import SQLiteSavepoint
from database.repositories.tasks.orchestrator_queue_phases import (
    NON_TERMINAL_QUEUE_PHASES,
    QUEUE_PHASE_RUNNING,
)
from database.repositories.tasks.orchestrator_queue_ready_transitions import (
    sync_move_orchestrator_queue_item_to_ready,
)
from database.repositories.tasks.orchestrator_queue_sequence import reserve_next_enqueue_sequence
from database.repositories.tasks.translation_account_access import (
    require_translation_account_access,
)

if TYPE_CHECKING:
    from database.repositories.tasks.internal_protocols import DatabaseTasksQueueCoreOwnerProtocol

__all__ = ("sync_write_translation_checkpoint", "write_translation_checkpoint")


_TRANSLATION_OWNER_QUERY = """
    SELECT task.user_id, task.status, task.cancellation_requested_at_ms, task.orchestration_state,
           task.metadata, queue.phase
    FROM unified_tasks AS task
    JOIN orchestrator_queue_items AS queue USING (task_id)
    WHERE task.task_id = ? AND task.task_type = ?
"""


def sync_write_translation_checkpoint(
    connection: sqlite3.Connection, request: TranslationCheckpointWrite
) -> bool:
    with SQLiteSavepoint(connection, "translation_checkpoint"):
        row = sync_fetch_one_as_dict(
            connection.execute(
                _TRANSLATION_OWNER_QUERY, (request.task_id, TASK_TYPE_TEXT_TRANSLATION)
            )
        )
        if row is None or row.get("cancellation_requested_at_ms") is not None:
            return False
        status = row.get("status")
        state_json = row.get("orchestration_state")
        if (
            not isinstance(status, str)
            or TaskStatus(status).is_terminal()
            or not isinstance(state_json, str)
        ):
            return False
        data = parse_json_dict(state_json, reject_duplicate_keys=True)
        context = OrchestrationContext.from_persisted_dict(data)
        expected = request.expected
        next_checkpoint = request.checkpoint
        if context.tracking_id != request.tracking_id or context.translation_checkpoint != expected:
            return False
        metadata_json = row.get("metadata")
        if not isinstance(metadata_json, str):
            raise StateError("Translation checkpoint lost its accepted manifest.")
        metadata = parse_json_dict(metadata_json, reject_duplicate_keys=True)
        manifest = TranslationManifest.from_dict(metadata.get(TRANSLATION_MANIFEST_KEY))
        fingerprint = translation_fingerprint(manifest.to_dict())
        validate_translation_checkpoint(manifest, expected, manifest_fingerprint=fingerprint)
        validate_translation_checkpoint(manifest, next_checkpoint, manifest_fingerprint=fingerprint)
        if (
            next_checkpoint.sequence != expected.sequence + 1
            or select_translation_checkpoint(expected, next_checkpoint) != next_checkpoint
        ):
            raise StateError("Translation checkpoint update has an invalid successor.")
        now = epoch_ms()
        if not expected.observed_at_ms <= next_checkpoint.observed_at_ms <= now:
            raise build_translation_request_error(
                ValidationError(TRANSLATION_CLOCK_ROLLBACK_MESSAGE)
            )
        require_translation_account_access(connection, require_strict_user_id(row.get("user_id")))
        build_owned_translation_result(
            manifest, next_checkpoint, TaskStatus.CANCELLED, manifest_fingerprint=fingerprint
        )
        continuation = request.continuation_state
        if continuation is None:
            if (
                row.get("phase") != QUEUE_PHASE_RUNNING
                or next_checkpoint.generation != expected.generation
            ):
                return False
            claiming = (
                expected.state is TranslationInvocationState.READY
                and next_checkpoint.state is TranslationInvocationState.INVOKED
                and next_checkpoint.calls == expected.calls + 1
            )
            if claiming and next_checkpoint != expected.claim(next_checkpoint.observed_at_ms):
                raise StateError("Translation invocation claim changed accepted evidence.")
            capturing = (
                expected.state is TranslationInvocationState.INVOKED
                and next_checkpoint.state is TranslationInvocationState.CAPTURED
                and next_checkpoint.calls == expected.calls
            )
            if capturing:
                appended = next_checkpoint.provenance[len(expected.provenance) :]
                capture = next_checkpoint.capture
                if (
                    len(appended) > 1
                    or capture is None
                    or next_checkpoint
                    != expected.capture_result(
                        capture,
                        TranslationBatchResult(
                            next_checkpoint.segments[len(expected.segments) :],
                            next_checkpoint.failed_ids,
                        ),
                        next_checkpoint.observed_at_ms,
                        appended[0] if appended else None,
                    )
                ):
                    raise StateError("Translation result capture changed accepted evidence.")
            if claiming and request.prompt_tokens is not None:
                metadata["prompt_tokens"] = require_non_negative_int_strict(
                    request.prompt_tokens,
                    error_message="Translation prompt tokens must be non-negative integers.",
                )
                connection.execute(
                    "UPDATE unified_tasks SET metadata = ? WHERE task_id = ?",
                    (
                        serialize_json_compact_stable_strict(metadata),
                        request.task_id,
                    ),
                )
            if claiming or capturing:
                data["translation_checkpoint"] = next_checkpoint.to_dict()
                return _persist_checkpoint(connection, request.task_id, data, now)
            raise StateError("Translation invocation transition is invalid.")
        successor = expected.continue_after_cleanup(batch_count=len(manifest.batches))
        if successor != next_checkpoint:
            raise StateError("Translation continuation has an invalid batch transition.")
        next_context = OrchestrationContext.from_persisted_dict(continuation)
        select_translation_orchestration_context(context, next_context)
        advances_cycle = (
            expected.state is TranslationInvocationState.CAPTURED
            and next_checkpoint.state is TranslationInvocationState.READY
            and next_checkpoint.generation == expected.generation + 1
            and next_context.translation_checkpoint == next_checkpoint
            and next_context.tracking_id != context.tracking_id
        )
        preserves_binding = (
            next_context.routing_key == context.routing_key
            and next_context.parameter_snapshot == context.parameter_snapshot
        )
        if not advances_cycle or not preserves_binding or request.priority_order_at_ms is None:
            raise StateError("Translation continuation does not preserve accepted execution.")
        _persist_checkpoint(connection, request.task_id, continuation, now, queued=True)
        enqueue_seq = reserve_next_enqueue_sequence(connection)
        if not sync_move_orchestrator_queue_item_to_ready(
            connection,
            task_id=request.task_id,
            enqueue_seq=enqueue_seq,
            available_at_ms=now,
            now_ms=now,
            allowed_source_phases=NON_TERMINAL_QUEUE_PHASES,
        ):
            raise StateError("Translation continuation lost its durable queue row.")
        connection.execute(
            "UPDATE orchestrator_queue_items SET priority_order_at_ms = ? WHERE task_id = ?",
            (request.priority_order_at_ms, request.task_id),
        )
        return True


def _persist_checkpoint(
    connection: sqlite3.Connection,
    task_id: str,
    state: JSONDict,
    now_ms: int,
    *,
    queued: bool = False,
) -> bool:
    cursor = connection.execute(
        """UPDATE unified_tasks SET orchestration_state = ?, updated_at_ms = ?,
                  status = CASE WHEN ? THEN 'queued' ELSE status END
           WHERE task_id = ? AND cancellation_requested_at_ms IS NULL""",
        (serialize_json_compact_stable_strict(state), now_ms, queued, task_id),
    )
    if cursor.rowcount != 1:
        raise StateError("Translation checkpoint did not update its accepted task.")
    return True


async def write_translation_checkpoint(
    self: DatabaseTasksQueueCoreOwnerProtocol, request: TranslationCheckpointWrite
) -> bool:
    return await self.core.writer.queue_write_operation(
        sync_write_translation_checkpoint, request, retain_resources_until_complete=True
    )
