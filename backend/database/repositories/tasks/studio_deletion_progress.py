"""SoAI - Durable Studio deletion phase and evidence checkpoints [backend/database/repositories/tasks/studio_deletion_progress.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

import aiosqlite

from core.errors.exceptions import StateError
from core.serialization.json import serialize_json_compact_stable_strict
from core.serialization.json_parsing import parse_json_dict
from core.studio.account_access import resolve_studio_deletion_access
from core.studio.deletion import StudioDeletionPhase
from core.studio.deletion_journal import StudioRemovalEntry
from core.studio.deletion_work import (
    STUDIO_RETAINED_REMOVAL_SUMMARY_LIMIT,
    StudioDeletionTarget,
    StudioDeletionWork,
)
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict, is_json_dict
from core.users.user_id import require_strict_user_id
from database.core.query_execution import query_one_to_dict, query_to_dicts
from database.core.read_transaction import run_read_transaction
from database.core.sqlite_numbers import (
    coerce_optional_str_from_sqlite_row,
    coerce_required_bool_from_sqlite_row,
    coerce_required_int_from_sqlite_row,
)
from database.core.sqlite_values import SQLiteValue
from database.repositories.event_outbox.studio_changes import (
    sync_enqueue_studio_creations_changed,
    sync_ensure_studio_deletion_requested,
)
from database.repositories.tasks.account_access import read_human_account_policy
from database.repositories.tasks.studio_account_access import require_workspace_reference
from database.repositories.tasks.studio_output_records import resolve_owned_studio_image
from database.schema_scripts.studio_deletions import studio_deletion_active_predicate

__all__ = (
    "decode_studio_removal_entry",
    "encode_studio_removal_entry",
    "read_studio_retained_removals_query",
    "read_studio_account_evidence_query",
    "read_studio_deletion_work_query",
    "require_studio_removal_authority_query",
    "sync_begin_studio_deletion_cancelling",
    "sync_checkpoint_studio_removal",
    "sync_continue_studio_deletion",
    "sync_fail_studio_deletion_target",
    "sync_settle_studio_account_evidence",
)


def decode_studio_removal_entry(value: SQLiteValue) -> StudioRemovalEntry:
    if not isinstance(value, str):
        raise StateError("Studio deletion evidence requires canonical JSON.")
    return StudioRemovalEntry.from_dict(parse_json_dict(value, reject_duplicate_keys=True))


def encode_studio_removal_entry(entry: StudioRemovalEntry) -> str:
    return serialize_json_compact_stable_strict(entry.to_dict())


async def read_studio_deletion_work_query(
    connection: aiosqlite.Connection, request_id: str
) -> StudioDeletionWork | None:
    async def read(snapshot: aiosqlite.Connection) -> StudioDeletionWork | None:
        request = await query_one_to_dict(
            snapshot,
            "SELECT user_id, step, after_task_id, sweep_progressed FROM studio_deletion_requests WHERE request_id = ?",
            (request_id,),
        )
        if request is None:
            return None
        rows = await query_to_dicts(
            snapshot,
            f"""SELECT target.task_id, target.phase, evidence.inventory_ready,
                       evidence.attempt_started_at_ms, evidence.user_id AS evidence_user_id,
                       coalesce(
                           (SELECT record FROM studio_deletion_entries
                             WHERE task_id = target.task_id AND state IN ('moving', 'captured')
                             ORDER BY output_index LIMIT 1),
                           (SELECT record FROM studio_deletion_entries
                             WHERE task_id = target.task_id AND state = 'pending'
                             ORDER BY output_index LIMIT 1)
                       ) AS next_removal,
                       EXISTS (SELECT 1 FROM studio_deletion_entries
                               WHERE task_id = target.task_id AND state = 'retained') AS has_retained
                FROM studio_deletion_targets AS target
                LEFT JOIN studio_deletion_evidence AS evidence
                    ON evidence.task_id = target.task_id
                WHERE target.request_id = ? AND target.{studio_deletion_active_predicate()}
                ORDER BY target.task_id""",
            (request_id,),
        )
        user_id = require_strict_user_id(request["user_id"])
        targets: list[StudioDeletionTarget] = []
        for row in rows:
            if row.get("evidence_user_id") != user_id:
                raise StateError("An active Studio deletion lost its owned evidence.")
            targets.append(
                StudioDeletionTarget(
                    str(row["task_id"]),
                    StudioDeletionPhase(str(row["phase"])),
                    (
                        decode_studio_removal_entry(entry)
                        if (entry := row.get("next_removal")) is not None
                        else None
                    ),
                    row.get("inventory_ready") == 1,
                    row.get("has_retained") == 1,
                    coerce_required_int_from_sqlite_row(row, "attempt_started_at_ms"),
                )
            )
        step = coerce_required_int_from_sqlite_row(request, "step")
        return StudioDeletionWork(
            request_id,
            user_id,
            step,
            tuple(targets),
            coerce_optional_str_from_sqlite_row(request, "after_task_id"),
            coerce_required_bool_from_sqlite_row(request, "sweep_progressed"),
        )

    return await run_read_transaction(connection, read)


def _request_owner(connection: sqlite3.Connection, request_id: str) -> int | None:
    row = connection.execute(
        "SELECT user_id FROM studio_deletion_requests WHERE request_id = ?", (request_id,)
    ).fetchone()
    return require_strict_user_id(row[0]) if row is not None else None


def sync_begin_studio_deletion_cancelling(
    connection: sqlite3.Connection, request_id: str, task_id: str
) -> bool:
    changed = connection.execute(
        """UPDATE studio_deletion_targets SET phase = ?, updated_at_ms = max(?, updated_at_ms + 1)
           WHERE request_id = ? AND task_id = ? AND phase = ?""",
        (
            StudioDeletionPhase.CANCELLING.value,
            epoch_ms(),
            request_id,
            task_id,
            StudioDeletionPhase.PENDING.value,
        ),
    ).rowcount
    user_id = _request_owner(connection, request_id)
    if changed == 1 and user_id is not None:
        sync_enqueue_studio_creations_changed(connection, user_id, (task_id,))
    return changed == 1


def _cleaning_claim_exists(connection: sqlite3.Connection, request_id: str, task_id: str) -> bool:
    return (
        connection.execute(
            """SELECT 1 FROM studio_deletion_targets
               WHERE request_id = ? AND task_id = ? AND phase = ?""",
            (request_id, task_id, StudioDeletionPhase.CLEANING.value),
        ).fetchone()
        is not None
    )


def _replace_removal(
    connection: sqlite3.Connection,
    task_id: str,
    expected: StudioRemovalEntry,
    updated: StudioRemovalEntry,
) -> bool:
    if expected.index != updated.index or expected.receipt != updated.receipt:
        raise StateError("Studio deletion checkpoints cannot replace a saved receipt.")
    return (
        connection.execute(
            """UPDATE studio_deletion_entries SET record = ?
               WHERE task_id = ? AND output_index = ? AND record = ?""",
            (
                encode_studio_removal_entry(updated),
                task_id,
                expected.index,
                encode_studio_removal_entry(expected),
            ),
        ).rowcount
        == 1
    )


def sync_checkpoint_studio_removal(
    connection: sqlite3.Connection,
    request_id: str,
    task_id: str,
    expected: StudioRemovalEntry,
    updated: StudioRemovalEntry,
) -> bool:
    return _cleaning_claim_exists(connection, request_id, task_id) and _replace_removal(
        connection, task_id, expected, updated
    )


async def read_studio_retained_removals_query(
    connection: aiosqlite.Connection, task_id: str
) -> tuple[StudioRemovalEntry, ...]:
    rows = await query_to_dicts(
        connection,
        """SELECT record FROM studio_deletion_entries
           WHERE task_id = ? AND state = 'retained' ORDER BY output_index LIMIT ?""",
        (task_id, STUDIO_RETAINED_REMOVAL_SUMMARY_LIMIT + 1),
    )
    return tuple(decode_studio_removal_entry(row["record"]) for row in rows)


def sync_fail_studio_deletion_target(
    connection: sqlite3.Connection, request_id: str, task_id: str, error: JSONDict
) -> bool:
    evidence = connection.execute(
        "SELECT inventory_ready FROM studio_deletion_evidence WHERE task_id = ?", (task_id,)
    ).fetchone()
    if evidence is not None and evidence[0] == 1:
        count = connection.execute(
            "SELECT count(*) FROM studio_deletion_entries WHERE task_id = ? AND state = 'removed'",
            (task_id,),
        ).fetchone()
        if count is None:
            raise StateError("Studio deletion evidence could not be counted.")
        details = error.get("details")
        error = {
            **error,
            "details": {
                **(details if is_json_dict(details) else {}),
                "removed_count": int(count[0]),
            },
        }
    changed = connection.execute(
        f"""UPDATE studio_deletion_targets SET phase = ?, error = ?,
            updated_at_ms = max(?, updated_at_ms + 1)
            WHERE request_id = ? AND task_id = ? AND {studio_deletion_active_predicate()}""",
        (
            StudioDeletionPhase.FAILED.value,
            serialize_json_compact_stable_strict(error),
            epoch_ms(),
            request_id,
            task_id,
        ),
    ).rowcount
    user_id = _request_owner(connection, request_id)
    if changed == 1 and user_id is not None:
        sync_enqueue_studio_creations_changed(connection, user_id, (task_id,))
    return changed == 1


def sync_continue_studio_deletion(
    connection: sqlite3.Connection,
    request_id: str,
    expected_step: int,
    after_task_id: str | None,
    sweep_progressed: bool,
    defer: bool,
) -> None:
    row = connection.execute(
        """UPDATE studio_deletion_requests
           SET step = step + ?, after_task_id = ?, sweep_progressed = ?
           WHERE request_id = ? AND step = ? RETURNING user_id, step""",
        (int(not defer), after_task_id, int(sweep_progressed), request_id, expected_step),
    ).fetchone()
    if row is not None and not defer:
        sync_ensure_studio_deletion_requested(
            connection, require_strict_user_id(row[0]), request_id, int(row[1]), epoch_ms()
        )


async def require_studio_removal_authority_query(
    connection: aiosqlite.Connection, user_id: int, task_id: str
) -> None:
    async def read(snapshot: aiosqlite.Connection) -> None:
        user = resolve_studio_deletion_access(*await read_human_account_policy(snapshot, user_id))
        row = await query_one_to_dict(
            snapshot,
            "SELECT * FROM unified_tasks WHERE task_id = ? AND user_id = ?",
            (task_id, user_id),
        )
        owned = resolve_owned_studio_image(row)
        workspace = owned.recipe.publication_workspace if owned is not None else None
        if workspace is None:
            raise StateError("Studio file removal requires its accepted workspace.")
        require_workspace_reference(user, workspace.reference)

    await run_read_transaction(connection, read)


async def read_studio_account_evidence_query(
    connection: aiosqlite.Connection, task_id: str
) -> StudioRemovalEntry | None:
    row = await query_one_to_dict(
        connection,
        """SELECT record FROM studio_deletion_entries
           WHERE task_id = ? AND capture_name IS NOT NULL
           ORDER BY state = 'retained', output_index LIMIT 1""",
        (task_id,),
    )
    return decode_studio_removal_entry(row["record"]) if row is not None else None


def sync_settle_studio_account_evidence(
    connection: sqlite3.Connection,
    task_id: str,
    expected: StudioRemovalEntry | None,
    updated: StudioRemovalEntry | None,
) -> bool:
    owner = connection.execute(
        """SELECT NOT EXISTS (SELECT 1 FROM webui_users WHERE webui_users.id = evidence.user_id)
           FROM studio_deletion_evidence AS evidence WHERE task_id = ?""",
        (task_id,),
    ).fetchone()
    if owner is None:
        return True
    if not owner[0]:
        return False
    if expected is not None:
        if updated is None or not _replace_removal(connection, task_id, expected, updated):
            return False
    return (
        connection.execute(
            """DELETE FROM studio_deletion_evidence WHERE task_id = ? AND NOT EXISTS (
               SELECT 1 FROM studio_deletion_entries WHERE task_id = ? AND capture_name IS NOT NULL
           )""",
            (task_id, task_id),
        ).rowcount
        == 1
    )
