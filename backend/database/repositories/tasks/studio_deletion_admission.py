"""SoAI - Replay-safe Studio creation deletion admission and receipts [backend/database/repositories/tasks/studio_deletion_admission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

import aiosqlite

from core.errors.exceptions import ConflictError, NotFoundError, StateError, ValidationError
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import apply_public_error_payload
from core.media.image_request_errors import (
    build_image_request_unavailable_error,
    build_image_request_validation_error,
)
from core.mutations.identity_window import (
    IDENTITY_MAX_SKEW_MS,
    IDENTITY_RETENTION_MS,
    MutationIdentityExpiredError,
    validate_mutation_identity_window,
)
from core.serialization.json_parsing import parse_json_dict
from core.studio.account_access import (
    resolve_studio_deletion_access,
    resolve_studio_deletion_receipt_access,
)
from core.studio.deletion import (
    StudioDeletionPhase,
    StudioDeletionRequest,
)
from core.studio.deletion_work import StudioDeletionReceipt
from core.studio.workspace_binding import studio_can_project_files
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict, JSONValue
from database.core.query_execution import query_one_to_dict, query_to_dicts, sync_fetch_all_as_dicts
from database.core.read_transaction import run_read_transaction
from database.core.savepoints import SQLiteSavepoint
from database.core.sqlite_values import SQLiteRowDict
from database.repositories.event_outbox.studio_changes import (
    sync_enqueue_studio_creations_changed,
    sync_ensure_studio_deletion_requested,
)
from database.repositories.tasks.account_access import (
    load_human_account_policy,
    read_human_account_policy,
)
from database.repositories.tasks.studio_deletion_claims import (
    build_studio_deletion_conflict,
    project_studio_deletion_error,
    sync_is_studio_task_tombstoned,
)
from database.repositories.tasks.studio_output_records import resolve_owned_studio_image
from database.schema_scripts.studio_deletions import studio_deletion_active_predicate
from database.schema_scripts.unified_tasks import studio_image_history_predicate

__all__ = (
    "read_studio_deletion_receipt_query",
    "sync_admit_studio_deletion",
)

_TARGETS_QUERY = """SELECT task_id, phase, error, updated_at_ms FROM studio_deletion_targets
    WHERE request_id = ? ORDER BY task_id"""


_ERRORED_TASKS_QUERY = """SELECT task.* FROM studio_deletion_targets AS target
    JOIN unified_tasks AS task ON task.task_id = target.task_id
    WHERE target.request_id = ? AND target.error IS NOT NULL AND task.user_id = ?"""


def _project_target(row: SQLiteRowDict, authorized_targets: set[str]) -> JSONDict:
    task_id = str(row["task_id"])
    error = row.get("error")
    return {
        "task_id": task_id,
        "phase": StudioDeletionPhase(str(row["phase"])).value,
        "updated_at_ms": row["updated_at_ms"],
        "error": (
            project_studio_deletion_error(
                parse_json_dict(error, reject_duplicate_keys=True),
                read_files=task_id in authorized_targets,
            )
            if isinstance(error, str)
            else None
        ),
    }


def _project_receipt(
    request_id: str,
    rows: list[SQLiteRowDict],
    *,
    workspace: JSONValue = None,
    errored_tasks: list[SQLiteRowDict] | None = None,
) -> JSONDict:
    authorized_targets: set[str] = set()
    for row in errored_tasks or ():
        try:
            owned = resolve_owned_studio_image(row)
        except (StateError, ValidationError):
            continue
        if owned is not None and studio_can_project_files(
            True, workspace, owned.recipe.publication_workspace
        ):
            authorized_targets.add(str(row["task_id"]))
    targets: list[JSONValue] = [_project_target(row, authorized_targets) for row in rows]
    return {"request_id": request_id, "targets": targets}


def _identity_conflict() -> ConflictError:
    failure = ConflictError("The deletion request identity was used for other creations.")
    apply_public_error_payload(
        failure,
        ErrorPublicPayload(
            code=failure.code,
            message=(
                "This deletion request was already used for a different selection. "
                "Confirm the deletion again to send a new request."
            ),
            param="request_id",
            details={"reason": "studio_deletion_identity_conflict"},
            http_status=409,
        ),
    )
    return failure


def _require_new_identity(request_id: str, now_ms: int) -> None:
    try:
        validate_mutation_identity_window(request_id, now_ms)
    except MutationIdentityExpiredError as exception:
        raise build_image_request_validation_error(
            "This request_id has expired. Confirm the deletion again to send a new request.",
            param="request_id",
            reason="request_id_expired",
        ) from exception


def _resolve_targets(
    connection: sqlite3.Connection, user_id: int, task_ids: tuple[str, ...]
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    placeholders = ", ".join("?" for _ in task_ids)
    rows = sync_fetch_all_as_dicts(
        connection.execute(
            f"""SELECT * FROM unified_tasks WHERE user_id = ? AND task_id IN ({placeholders})
                AND {studio_image_history_predicate()}""",
            (user_id, *task_ids),
        )
    )
    owned: set[str] = set()
    for row in rows:
        try:
            if resolve_owned_studio_image(row) is not None:
                owned.add(str(row["task_id"]))
        except (StateError, ValidationError):
            continue
    deleted = tuple(
        task_id
        for task_id in task_ids
        if task_id not in owned and sync_is_studio_task_tombstoned(connection, user_id, task_id)
    )
    unavailable = [
        task_id for task_id in task_ids if task_id not in owned and task_id not in deleted
    ]
    if unavailable:
        raise build_image_request_unavailable_error(
            "One or more selected creations are unavailable. Refresh Studio and select them again.",
            param="task_ids",
            reason="studio_creation_unavailable",
            details={"task_ids": [*unavailable]},
        )
    claimed = tuple(
        str(row[0])
        for row in connection.execute(
            f"""SELECT task_id FROM studio_deletion_targets
                WHERE task_id IN ({placeholders}) AND {studio_deletion_active_predicate()}
                ORDER BY task_id""",
            task_ids,
        ).fetchall()
    )
    if claimed:
        raise build_studio_deletion_conflict(claimed)
    return tuple(sorted(owned)), deleted


def _claim_evidence(connection: sqlite3.Connection, user_id: int, task_id: str, now: int) -> None:
    row = connection.execute(
        "SELECT user_id FROM studio_deletion_evidence WHERE task_id = ?", (task_id,)
    ).fetchone()
    if row is None:
        connection.execute(
            """INSERT INTO studio_deletion_evidence
               (task_id, user_id, attempt_started_at_ms, updated_at_ms)
               VALUES (?, ?, ?, ?)""",
            (task_id, user_id, now, now),
        )
        return
    if row[0] != user_id:
        raise StateError("Studio deletion evidence belongs to another account.")
    connection.execute(
        """UPDATE studio_deletion_entries
           SET record = json_set(record, '$.state',
               CASE WHEN capture_name IS NULL THEN 'pending' ELSE 'moving' END,
               '$.retention', NULL)
           WHERE task_id = ? AND state = 'retained'""",
        (task_id,),
    )
    connection.execute(
        """UPDATE studio_deletion_evidence
           SET attempt_started_at_ms = ?, updated_at_ms = ?, inventory_after_index = -1, inventory_ready = 0 WHERE task_id = ?""",
        (now, now, task_id),
    )


def _purge_expired_receipts(connection: sqlite3.Connection, user_id: int, now: int) -> None:
    connection.execute(
        f"""DELETE FROM studio_deletion_requests WHERE request_id IN (
                SELECT request.request_id FROM studio_deletion_requests AS request
                WHERE request.user_id = ? AND request.created_at_ms < ?
                AND NOT EXISTS (
                    SELECT 1 FROM studio_deletion_targets AS target
                    WHERE target.request_id = request.request_id
                    AND target.{studio_deletion_active_predicate()}
                )
                ORDER BY request.created_at_ms LIMIT 100
            )""",
        (user_id, now - IDENTITY_RETENTION_MS - IDENTITY_MAX_SKEW_MS),
    )


def sync_admit_studio_deletion(
    connection: sqlite3.Connection, user_id: int, request: StudioDeletionRequest
) -> StudioDeletionReceipt:
    with SQLiteSavepoint(connection, "studio_deletion_admission"):
        existing = connection.execute(
            "SELECT user_id, target_digest FROM studio_deletion_requests WHERE request_id = ?",
            (request.request_id,),
        ).fetchone()
        if existing is not None:
            if (existing[0], existing[1]) != (user_id, request.target_digest):
                raise _identity_conflict()
            rows = sync_fetch_all_as_dicts(
                connection.execute(_TARGETS_QUERY, (request.request_id,))
            )
            account, read_files = resolve_studio_deletion_receipt_access(
                *load_human_account_policy(connection, user_id)
            )
            errored_tasks = (
                sync_fetch_all_as_dicts(
                    connection.execute(_ERRORED_TASKS_QUERY, (request.request_id, user_id))
                )
                if read_files and any(row["error"] is not None for row in rows)
                else None
            )
            return StudioDeletionReceipt(
                False,
                _project_receipt(
                    request.request_id,
                    rows,
                    workspace=account.get("workspace_path"),
                    errored_tasks=errored_tasks,
                ),
            )
        now = epoch_ms()
        _require_new_identity(request.request_id, now)
        resolve_studio_deletion_access(*load_human_account_policy(connection, user_id))
        pending, deleted = _resolve_targets(connection, user_id, request.task_ids)
        connection.execute(
            """INSERT INTO studio_deletion_requests
               (request_id, user_id, target_digest, step, created_at_ms) VALUES (?, ?, ?, 0, ?)""",
            (request.request_id, user_id, request.target_digest, now),
        )
        for task_id in request.task_ids:
            phase = (
                StudioDeletionPhase.DELETED if task_id in deleted else StudioDeletionPhase.PENDING
            )
            connection.execute(
                """INSERT INTO studio_deletion_targets
                   (request_id, task_id, phase, error, updated_at_ms)
                   VALUES (?, ?, ?, NULL, max(?, COALESCE((
                       SELECT max(updated_at_ms) FROM studio_deletion_targets WHERE task_id = ?
                   ), 0) + 1))""",
                (request.request_id, task_id, phase.value, now, task_id),
            )
        for task_id in pending:
            _claim_evidence(connection, user_id, task_id, now)
        if pending:
            sync_ensure_studio_deletion_requested(connection, user_id, request.request_id, 0, now)
        sync_enqueue_studio_creations_changed(connection, user_id, request.task_ids)
        _purge_expired_receipts(connection, user_id, now)
        rows = sync_fetch_all_as_dicts(connection.execute(_TARGETS_QUERY, (request.request_id,)))
        return StudioDeletionReceipt(True, _project_receipt(request.request_id, rows))


async def read_studio_deletion_receipt_query(
    connection: aiosqlite.Connection, user_id: int, request_id: str
) -> JSONDict:
    async def read(snapshot: aiosqlite.Connection) -> JSONDict:
        account, read_files = resolve_studio_deletion_receipt_access(
            *await read_human_account_policy(snapshot, user_id)
        )
        owner = await query_one_to_dict(
            snapshot,
            "SELECT user_id FROM studio_deletion_requests WHERE request_id = ?",
            (request_id,),
        )
        if owner is None or owner.get("user_id") != user_id:
            raise NotFoundError("This Studio deletion request is unavailable.")
        rows = await query_to_dicts(snapshot, _TARGETS_QUERY, (request_id,))
        errored_tasks = (
            await query_to_dicts(snapshot, _ERRORED_TASKS_QUERY, (request_id, user_id))
            if read_files and any(row["error"] is not None for row in rows)
            else None
        )
        return _project_receipt(
            request_id, rows, workspace=account.get("workspace_path"), errored_tasks=errored_tasks
        )

    return await run_read_transaction(connection, read)
