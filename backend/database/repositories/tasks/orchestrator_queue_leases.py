"""SoAI - Durable orchestrator queue leasing [backend/database/repositories/tasks/orchestrator_queue_leases.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.database.task_requests import (
    DurableQueueClaim,
    DurableQueueClaimResult,
    DurableQueueRecoveryResult,
    DurableQueueRejection,
    durable_queue_claim_scheduling_key,
)
from core.errors.error_types import ErrorType
from core.errors.exceptions import StateError, ValidationError
from core.orchestrator.request_priority import RequestPriority
from core.studio.image_terminal_result import ImageFinalizationClaim
from core.studio.operation_deadline import IMAGE_OPERATION_EXPIRED_MESSAGE
from core.studio.operation_policy import image_execution_replay_expired
from core.tasks.enums import TaskStatus
from core.tasks.status_policy import (
    ACTIVE_TASK_STATUS_VALUES,
    active_task_status_placeholders,
)
from core.tasks.type_catalog import TASK_TYPE_TEXT_TRANSLATION
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict
from database.core.query_execution import sync_fetch_all_as_dicts
from database.core.sqlite_numbers import (
    coerce_required_int_from_sqlite_row,
    coerce_required_nonempty_str_from_sqlite_row,
)
from database.repositories.tasks.finalization import sync_finalize_unified_task
from database.repositories.tasks.image_queue_replay import (
    image_queue_replay_permitted,
    load_image_queue_authority,
    sync_advance_image_queue_authority,
)
from database.repositories.tasks.orchestrator_queue_phases import (
    QUEUE_PHASE_LEASED,
    QUEUE_PHASE_PREFETCHED,
    QUEUE_PHASE_READY,
    QUEUE_PHASE_RUNNING,
    sync_count_prefetched_by_priority,
)
from database.repositories.tasks.orchestrator_queue_ready_transitions import (
    sync_move_orchestrator_queue_item_to_ready,
)
from database.repositories.tasks.orchestrator_queue_sequence import (
    reserve_enqueue_sequences,
)
from database.repositories.tasks.orchestrator_queue_task_predicates import (
    active_task_exists_clause,
    ready_plugin_clauses,
)
from database.repositories.tasks.record_rejection import sync_reject_invalid_owned_record
from database.repositories.tasks.translation_queue_replay import (
    sync_resolve_translation_queue_replay,
)

__all__ = (
    "sync_claim_orchestrator_queue_items",
    "sync_recover_expired_orchestrator_queue_items",
    "sync_release_orchestrator_queue_item_lease",
)


def sync_claim_orchestrator_queue_items(
    conn: sqlite3.Connection,
    now_ms: int,
    lease_owner: str,
    lease_ttl_ms: int,
    limit: int,
    request_priority: RequestPriority,
    represented_plugins: tuple[str, ...] = (),
    unrepresented_only: bool = False,
) -> DurableQueueClaimResult:
    if limit <= 0:
        return DurableQueueClaimResult()
    selected_ids, rejected_ids = _select_replayable_claim_ids(
        conn, now_ms, request_priority, limit, represented_plugins, unrepresented_only
    )
    if not selected_ids:
        return DurableQueueClaimResult(rejected=rejected_ids)
    selected_placeholders = ", ".join("?" for _ in selected_ids)
    lease_expires_at_ms = int(now_ms) + max(0, int(lease_ttl_ms))
    rows = sync_fetch_all_as_dicts(
        conn.execute(
            f"""
            WITH claimable AS (
                SELECT oq.task_id, oq.enqueue_seq, oq.priority_order_at_ms
                  FROM orchestrator_queue_items AS oq
                 JOIN unified_tasks AS ut ON ut.task_id = oq.task_id
                 WHERE oq.phase = ?
                   AND oq.available_at_ms <= ?
                   AND oq.request_priority = ?
                   AND ut.status IN ({active_task_status_placeholders()})
                   AND oq.task_id IN ({selected_placeholders})
                 ORDER BY oq.priority_order_at_ms ASC, oq.enqueue_seq ASC
                 LIMIT ?
            )
            UPDATE orchestrator_queue_items
               SET phase = ?,
                   lease_owner = ?,
                   lease_expires_at_ms = ?,
                   attempt_count = attempt_count + 1,
                   updated_at_ms = ?
             WHERE task_id IN (SELECT task_id FROM claimable)
               AND phase = ?
               AND available_at_ms <= ?
               {active_task_exists_clause()}
         RETURNING task_id, enqueue_seq, priority_order_at_ms
            """,
            (
                QUEUE_PHASE_READY,
                now_ms,
                request_priority.value,
                *ACTIVE_TASK_STATUS_VALUES,
                *selected_ids,
                limit,
                QUEUE_PHASE_LEASED,
                lease_owner,
                lease_expires_at_ms,
                now_ms,
                QUEUE_PHASE_READY,
                now_ms,
                *ACTIVE_TASK_STATUS_VALUES,
            ),
        ),
    )
    for row in rows:
        sync_advance_image_queue_authority(
            conn, coerce_required_nonempty_str_from_sqlite_row(row, "task_id")
        )
    claimed_items = [
        DurableQueueClaim(
            priority_order_at_ms=coerce_required_int_from_sqlite_row(row, "priority_order_at_ms"),
            enqueue_seq=coerce_required_int_from_sqlite_row(row, "enqueue_seq"),
            task_id=coerce_required_nonempty_str_from_sqlite_row(row, "task_id"),
        )
        for row in rows
    ]
    claimed_items.sort(key=durable_queue_claim_scheduling_key)
    return DurableQueueClaimResult(tuple(claimed_items), rejected_ids)


def _select_replayable_claim_ids(
    connection: sqlite3.Connection,
    now_ms: int,
    request_priority: RequestPriority,
    limit: int,
    represented_plugins: tuple[str, ...],
    unrepresented_only: bool,
) -> tuple[tuple[str, ...], tuple[DurableQueueRejection, ...]]:
    plugin_filter, plugin_order = ready_plugin_clauses(represented_plugins, unrepresented_only)
    selected: list[str] = []
    rejected: list[DurableQueueRejection] = []
    offset = 0
    while len(selected) < limit:
        page_size = limit - len(selected)
        rows = sync_fetch_all_as_dicts(
            connection.execute(
                f"""SELECT ut.task_id FROM (
                    SELECT task_id, priority_order_at_ms, enqueue_seq
                      FROM orchestrator_queue_items
                     WHERE phase = ? AND available_at_ms <= ? AND request_priority = ?
                       {plugin_filter}
                     ORDER BY {plugin_order} priority_order_at_ms, enqueue_seq LIMIT ? OFFSET ?
                ) AS candidates
                LEFT JOIN unified_tasks AS ut ON ut.task_id = candidates.task_id
                    AND ut.status IN ({active_task_status_placeholders()})
                ORDER BY candidates.priority_order_at_ms, candidates.enqueue_seq""",
                (
                    QUEUE_PHASE_READY,
                    now_ms,
                    request_priority.value,
                    *represented_plugins,
                    page_size,
                    offset,
                    *ACTIVE_TASK_STATUS_VALUES,
                ),
            )
        )
        if not rows:
            break
        offset += len(rows)
        for row in rows:
            if row["task_id"] is None:
                continue
            task_id = coerce_required_nonempty_str_from_sqlite_row(row, "task_id")
            permitted, rejection = _resolve_image_queue_replay(connection, task_id, now_ms)
            if rejection is not None:
                rejected.append(rejection)
                offset -= 1
                continue
            if permitted:
                selected.append(task_id)
        if len(rows) < page_size:
            break
    return tuple(selected), tuple(rejected)


def _resolve_image_queue_replay(
    connection: sqlite3.Connection, task_id: str, now_ms: int
) -> tuple[bool, DurableQueueRejection | None]:
    try:
        loaded = load_image_queue_authority(connection, task_id)
    except (StateError, ValidationError):
        previous_status = sync_reject_invalid_owned_record(connection, task_id, now_ms=now_ms)
        if previous_status is None:
            raise
        return False, DurableQueueRejection(task_id, previous_status)
    if loaded is None:
        return False, None
    row, owned = loaded
    if row.get("task_type") == TASK_TYPE_TEXT_TRANSLATION:
        return sync_resolve_translation_queue_replay(connection, row, now_ms)
    if (
        owned is not None
        and owned.execution.can_replay
        and row.get("cancellation_requested_at_ms") is None
        and image_execution_replay_expired(owned.execution, now_ms=now_ms)
    ):
        previous_status = coerce_required_nonempty_str_from_sqlite_row(row, "status")
        tracking_id = owned.orchestration.get("tracking_id")
        if not isinstance(tracking_id, str):
            raise StateError("Expired image replay lost its recorded queue authority.")
        result = sync_finalize_unified_task(
            connection,
            (),
            task_id,
            TaskStatus.FAILED.value,
            error_code=504,
            error_type=ErrorType.TIMEOUT_ERROR.value,
            error_message=IMAGE_OPERATION_EXPIRED_MESSAGE,
            public_error_message=IMAGE_OPERATION_EXPIRED_MESSAGE,
            status_message=IMAGE_OPERATION_EXPIRED_MESSAGE,
            image_finalization=ImageFinalizationClaim(
                owned.execution, tracking_id, previous_status
            ),
        )
        if result.updated:
            return False, DurableQueueRejection(task_id, previous_status, deadline_expired=True)
    return image_queue_replay_permitted(row, owned, now_ms), None


def sync_recover_expired_orchestrator_queue_items(
    conn: sqlite3.Connection,
    now_ms: int,
    sweep_ready: bool = True,
) -> DurableQueueRecoveryResult:
    rows = sync_fetch_all_as_dicts(
        conn.execute(
            f"""
            SELECT oq.task_id, oq.phase
              FROM orchestrator_queue_items AS oq
              JOIN unified_tasks AS ut ON ut.task_id = oq.task_id
             WHERE ((oq.phase = ? AND oq.lease_expires_at_ms <= ?)
                    OR (oq.phase = ? AND ut.cancellation_requested_at_ms IS NULL
                        AND CASE WHEN NOT json_valid(ut.metadata) THEN 0
                                 WHEN json_type(ut.metadata, '$.image_recipe') IS NOT 'object' THEN 0
                                 WHEN json_valid(ut.orchestration_state)
                            THEN json_extract(ut.orchestration_state, '$.image_execution.execution_started_at_ms') + json_extract(ut.orchestration_state, '$.image_execution.execution_duration_ms') <= ?
                            ELSE 0 END))
               AND ut.status IN ({active_task_status_placeholders()})
             ORDER BY oq.enqueue_seq ASC
            """,
            (
                QUEUE_PHASE_LEASED,
                now_ms,
                QUEUE_PHASE_READY if sweep_ready else None,
                now_ms,
                *ACTIVE_TASK_STATUS_VALUES,
            ),
        ),
    )
    task_ids = [coerce_required_nonempty_str_from_sqlite_row(row, "task_id") for row in rows]
    enqueue_values = iter(
        reserve_enqueue_sequences(conn, sum(row["phase"] == QUEUE_PHASE_LEASED for row in rows))
    )
    recovered = 0
    rejected: list[DurableQueueRejection] = []
    for task_id, row in zip(task_ids, rows, strict=True):
        permitted, rejection = _resolve_image_queue_replay(conn, task_id, now_ms)
        if rejection is not None:
            rejected.append(rejection)
        if row["phase"] != QUEUE_PHASE_LEASED:
            continue
        enqueue_seq = next(enqueue_values)
        if not permitted:
            continue
        updated = conn.execute(
            f"""
            UPDATE orchestrator_queue_items
               SET phase = ?,
                   enqueue_seq = ?,
                   lease_owner = NULL,
                   lease_expires_at_ms = NULL,
                   updated_at_ms = ?
             WHERE task_id = ?
               AND phase = ?
               AND lease_expires_at_ms IS NOT NULL
               AND lease_expires_at_ms <= ?
               {active_task_exists_clause()}
            """,
            (
                QUEUE_PHASE_READY,
                enqueue_seq,
                now_ms,
                task_id,
                QUEUE_PHASE_LEASED,
                now_ms,
                *ACTIVE_TASK_STATUS_VALUES,
            ),
        ).rowcount
        if updated > 0:
            sync_advance_image_queue_authority(conn, task_id)
            recovered += 1
    return DurableQueueRecoveryResult(
        recovered, tuple(rejected), sync_count_prefetched_by_priority(conn)
    )


def sync_release_orchestrator_queue_item_lease(
    conn: sqlite3.Connection,
    task_id: str,
    available_at_ms: int,
    *,
    expected_image_execution: JSONDict | None = None,
    expected_lease_owner: str | None = None,
) -> bool:
    now = epoch_ms()
    enqueue_seq = reserve_enqueue_sequences(conn, 1)[0]
    return sync_move_orchestrator_queue_item_to_ready(
        conn,
        task_id=task_id,
        enqueue_seq=enqueue_seq,
        available_at_ms=available_at_ms,
        now_ms=now,
        allowed_source_phases=(
            QUEUE_PHASE_LEASED,
            QUEUE_PHASE_RUNNING,
            QUEUE_PHASE_PREFETCHED,
        ),
        expected_image_execution=expected_image_execution,
        expected_lease_owner=expected_lease_owner,
    )
