"""SoAI - Conditional durable image attempt authority [backend/database/repositories/tasks/image_execution_transitions.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from dataclasses import replace
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError
from core.serialization.json import serialize_json_compact_stable_strict
from core.studio.image_attempt_authority import ImageAttemptAuthority
from core.studio.image_execution import ImageExecutionRecord, ImageExecutionSafety
from core.studio.image_execution_snapshot import ImageExecutionSnapshot
from core.studio.image_non_execution import ImageNonExecutionProof
from core.studio.operation_policy import image_execution_expired
from core.tasks.status_policy import ACTIVE_TASK_STATUS_VALUES, RUNNING_TASK_STATUS_VALUES
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict
from database.core.query_execution import sync_fetch_one_as_dict
from database.core.sqlite_values import SQLiteRowDict
from database.repositories.tasks.image_task_state import (
    PersistedImageTaskState,
    decode_image_task_state,
    load_image_task_state,
    store_image_execution_checkpoint,
)
from database.repositories.tasks.orchestrator_queue_acceptance import (
    durable_acceptance_disk_failure,
)
from database.repositories.tasks.orchestrator_queue_phases import QUEUE_PHASE_RUNNING
from database.repositories.tasks.studio_account_access import require_image_account_access

if TYPE_CHECKING:
    from database.repositories.tasks.internal_protocols import (
        DatabaseTaskAdmissionOwnerProtocol,
        DatabaseTasksCoreAndSecretsOwnerProtocol,
    )


__all__ = (
    "begin_image_execution",
    "load_active_image_execution",
    "sync_begin_image_execution",
    "begin_image_attempt",
    "confirm_image_non_execution",
    "sync_begin_image_attempt",
    "sync_confirm_image_non_execution",
)


def load_active_image_execution(
    connection: sqlite3.Connection, task_id: str
) -> tuple[SQLiteRowDict, PersistedImageTaskState] | None:
    row = sync_fetch_one_as_dict(
        connection.execute(
            """
        SELECT unified_tasks.*,
               orchestrator_queue_items.phase AS queue_phase,
               orchestrator_queue_items.lease_owner AS queue_owner
          FROM unified_tasks
          LEFT JOIN orchestrator_queue_items ON orchestrator_queue_items.task_id = unified_tasks.task_id
         WHERE unified_tasks.task_id = ?
        """,
            (task_id,),
        )
    )
    if row is None or row.get("status") not in ACTIVE_TASK_STATUS_VALUES:
        return None
    owned = decode_image_task_state(row)
    if owned is None:
        raise StateError("Accepted image task has no persisted execution state.")
    return row, owned


def _store_image_execution(
    connection: sqlite3.Connection,
    task_id: str,
    state: JSONDict,
    execution: ImageExecutionRecord,
) -> None:
    state["image_execution"] = execution.to_dict()
    connection.execute(
        "UPDATE unified_tasks SET orchestration_state = ?, updated_at_ms = ? WHERE task_id = ?",
        (serialize_json_compact_stable_strict(state), epoch_ms(), task_id),
    )


def sync_begin_image_execution(
    connection: sqlite3.Connection,
    task_id: str,
    tracking_id: str,
    expected: ImageExecutionRecord,
) -> ImageExecutionRecord | None:
    loaded = load_active_image_execution(connection, task_id)
    if loaded is None:
        return None
    row, owned = loaded
    execution = owned.execution
    if execution != expected or owned.orchestration.get("tracking_id") != tracking_id:
        return None
    if (
        row.get("status") not in RUNNING_TASK_STATUS_VALUES
        or row.get("queue_phase") != QUEUE_PHASE_RUNNING
        or not row.get("queue_owner")
        or row.get("cancellation_requested_at_ms") is not None
    ):
        return None
    now = epoch_ms()
    if now < max(owned.deadline.accepted_at_ms, execution.clock_observed_at_ms):
        raise StateError("Image execution clock moved behind its persisted checkpoint.")
    if not execution.can_authorize_attempt or image_execution_expired(execution, now_ms=now):
        return None
    require_image_account_access(connection, row, owned)
    started = replace(
        execution,
        execution_started_at_ms=(
            execution.execution_started_at_ms
            if execution.execution_started_at_ms is not None
            else now
        ),
        clock_observed_at_ms=now,
        update_sequence=execution.update_sequence + 1,
    )
    _store_image_execution(connection, task_id, owned.orchestration, started)
    return started


async def begin_image_execution(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    task_id: str,
    tracking_id: str,
    expected: ImageExecutionRecord,
) -> ImageExecutionRecord | None:
    return await self.core.writer.queue_write_operation(
        sync_begin_image_execution,
        task_id,
        tracking_id,
        expected,
        retain_resources_until_complete=True,
    )


def sync_begin_image_attempt(
    connection: sqlite3.Connection,
    task_id: str,
    tracking_id: str,
    expected: ImageExecutionRecord,
    attempt_authority: ImageAttemptAuthority,
) -> ImageExecutionRecord | None:
    runtime_snapshot = attempt_authority.snapshot
    loaded = load_active_image_execution(connection, task_id)
    if loaded is None:
        return None
    row, owned = loaded
    state, execution = owned.orchestration, owned.execution
    if execution != expected or state.get("tracking_id") != tracking_id:
        return None
    if not execution.can_authorize_attempt or not execution.snapshot.matches_artifact_binding(
        runtime_snapshot
    ):
        return None
    if (
        row.get("status") not in RUNNING_TASK_STATUS_VALUES
        or row.get("queue_phase") != QUEUE_PHASE_RUNNING
        or not isinstance(row.get("queue_owner"), str)
        or not row.get("queue_owner")
        or row.get("cancellation_requested_at_ms") is not None
    ):
        return None
    if execution.execution_started_at_ms is None:
        return None
    deadline = owned.deadline
    now = epoch_ms()
    if now < max(
        deadline.accepted_at_ms, execution.clock_observed_at_ms
    ) or image_execution_expired(execution, now_ms=now):
        return None
    require_image_account_access(connection, row, owned)
    authorized = replace(
        execution,
        snapshot=runtime_snapshot,
        safety=ImageExecutionSafety.MAY_HAVE_EXECUTED,
        attempt_token=attempt_authority.attempt_token,
        authorized_attempts=execution.authorized_attempts + 1,
        clock_observed_at_ms=now,
        update_sequence=execution.update_sequence + 1,
    )
    _store_image_execution(connection, task_id, state, authorized)
    return authorized


def sync_confirm_image_non_execution(
    connection: sqlite3.Connection,
    task_id: str,
    tracking_id: str,
    proof: ImageNonExecutionProof,
) -> ImageExecutionRecord | None:
    loaded = load_image_task_state(connection, task_id)
    if loaded is None:
        return None
    row, owned = loaded
    execution = owned.execution
    owner_tracking_id = (
        owned.terminal.tracking_id
        if owned.terminal is not None
        else owned.orchestration.get("tracking_id")
    )
    if (
        execution.attempt_token != proof.attempt_token
        or execution.snapshot != proof.snapshot
        or owner_tracking_id != tracking_id
    ):
        return None
    if execution.safety is ImageExecutionSafety.NOT_EXECUTED:
        return execution
    if (
        execution.safety is not ImageExecutionSafety.MAY_HAVE_EXECUTED
        or execution.pending_output_stages
    ):
        return None
    settled = replace(
        execution,
        safety=ImageExecutionSafety.NOT_EXECUTED,
        update_sequence=execution.update_sequence + 1,
    )
    return store_image_execution_checkpoint(connection, row, owned, settled)


async def begin_image_attempt(
    self: DatabaseTaskAdmissionOwnerProtocol,
    task_id: str,
    tracking_id: str,
    expected: ImageExecutionRecord,
    *,
    runtime_snapshot: ImageExecutionSnapshot,
    attempt_authority: ImageAttemptAuthority | None = None,
) -> ImageExecutionRecord | None:
    if runtime_snapshot.lifecycle_epoch is None:
        return None
    authority = (
        ImageAttemptAuthority.create(runtime_snapshot)
        if attempt_authority is None
        else attempt_authority
    )
    if authority.snapshot != runtime_snapshot:
        raise StateError("Image attempt authority differs from its runtime snapshot.")
    if expected.global_output_index(0) > 0:
        failure = await durable_acceptance_disk_failure(
            self.durable_acceptance_policy, operation="database.tasks.begin_studio_output"
        )
        if failure is not None:
            raise failure
    return await self.core.writer.queue_write_operation(
        sync_begin_image_attempt,
        task_id,
        tracking_id,
        expected,
        authority,
        retain_resources_until_complete=True,
    )


async def confirm_image_non_execution(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    task_id: str,
    tracking_id: str,
    proof: ImageNonExecutionProof,
) -> ImageExecutionRecord | None:
    return await self.core.writer.queue_write_operation(
        sync_confirm_image_non_execution, task_id, tracking_id, proof
    )
