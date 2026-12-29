"""SoAI - Studio deletion file inventory and final record purge [backend/database/repositories/tasks/studio_deletion_purge.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from core.errors.exceptions import StateError
from core.studio.account_access import resolve_studio_deletion_access
from core.studio.deletion import (
    StudioDeletionPhase,
    build_studio_deletion_expired_error,
    studio_deletion_attempt_expired,
)
from core.studio.deletion_journal import StudioRemovalEntry
from core.studio.deletion_work import StudioDeletionPurge
from core.studio.image_artifacts import ImageProducedArtifact
from core.timing.epoch import epoch_ms
from database.core.query_execution import sync_fetch_all_as_dicts, sync_fetch_one_as_dict
from database.core.savepoints import SQLiteSavepoint
from database.core.sqlite_numbers import coerce_required_int_from_sqlite_row
from database.core.sqlite_values import SQLiteRowDict
from database.repositories.event_outbox.studio_changes import sync_enqueue_studio_creations_changed
from database.repositories.tasks.account_access import load_human_account_policy
from database.repositories.tasks.image_task_state import PersistedImageTaskState
from database.repositories.tasks.studio_account_access import require_workspace_reference
from database.repositories.tasks.studio_deletion_invalidations import (
    sync_begin_studio_source_invalidations,
)
from database.repositories.tasks.studio_deletion_progress import (
    decode_studio_removal_entry,
    encode_studio_removal_entry,
)
from database.repositories.tasks.studio_output_records import (
    load_recorded_studio_artifact,
    resolve_owned_studio_image,
)
from database.schema_scripts.unified_tasks import studio_image_history_predicate

__all__ = ("sync_begin_studio_deletion_cleaning", "sync_purge_studio_deletion_target")

_RELATED_CREATION_LIMIT = 100
_INVENTORY_LIMIT = 100


@dataclass(frozen=True, slots=True)
class _DeletionClaim:
    user_id: int
    after_index: int
    inventory_ready: bool
    attempt_started_at_ms: int
    row: SQLiteRowDict | None


def _claimed_task(
    connection: sqlite3.Connection, request_id: str, task_id: str, phase: StudioDeletionPhase
) -> _DeletionClaim | None:
    claim = connection.execute(
        """SELECT request.user_id, evidence.inventory_after_index, evidence.inventory_ready,
                  evidence.attempt_started_at_ms
           FROM studio_deletion_targets AS target
           JOIN studio_deletion_requests AS request ON request.request_id = target.request_id
           JOIN studio_deletion_evidence AS evidence
               ON evidence.task_id = target.task_id AND evidence.user_id = request.user_id
           WHERE target.request_id = ? AND target.task_id = ? AND target.phase = ?""",
        (request_id, task_id, phase.value),
    ).fetchone()
    if claim is None:
        return None
    row = sync_fetch_one_as_dict(
        connection.execute(
            f"""SELECT * FROM unified_tasks WHERE task_id = ? AND user_id = ?
                AND {studio_image_history_predicate()}""",
            (task_id, claim[0]),
        )
    )
    return _DeletionClaim(int(claim[0]), int(claim[1]), claim[2] == 1, int(claim[3]), row)


def _private_settled(row: SQLiteRowDict | None) -> PersistedImageTaskState | None:
    owned = resolve_owned_studio_image(row)
    return owned if owned is not None and owned.private_resources_released_for_purge else None


def _inventory_page(
    connection: sqlite3.Connection,
    row: SQLiteRowDict,
    owned: PersistedImageTaskState,
    after_index: int,
) -> tuple[int, bool, list[ImageProducedArtifact]]:
    task_id = str(row["task_id"])
    execution = owned.execution
    archived = (
        sync_fetch_all_as_dicts(
            connection.execute(
                """SELECT output_index, outcome, execution_snapshot FROM studio_output_archive
                   WHERE task_id = ? AND output_index > ? ORDER BY output_index LIMIT ?""",
                (task_id, after_index, _INVENTORY_LIMIT),
            )
        )
        if execution.archived_outputs is not None
        else []
    )
    outputs: list[ImageProducedArtifact] = []
    for record in archived:
        after_index = coerce_required_int_from_sqlite_row(record, "output_index")
        saved = load_recorded_studio_artifact(record, owned, task_id, after_index)
        if saved is not None:
            outputs.append(saved)
    if len(archived) == _INVENTORY_LIMIT:
        return after_index, False, outputs
    available_slots = _INVENTORY_LIMIT - len(archived)
    current_indices = tuple(
        index
        for output in execution.outcomes
        if (index := execution.global_output_index(output.index)) > after_index
    )
    for index in current_indices[:available_slots]:
        saved = load_recorded_studio_artifact(row, owned, task_id, index)
        if saved is not None:
            outputs.append(saved)
        after_index = index
    return after_index, len(current_indices) <= available_slots, outputs


def _record_removal(
    connection: sqlite3.Connection, task_id: str, output: ImageProducedArtifact
) -> None:
    if output.receipt is None:
        raise StateError("A saved Studio output lost its publication receipt.")
    entry = StudioRemovalEntry(output.index, output.receipt)
    inserted = connection.execute(
        """INSERT INTO studio_deletion_entries (task_id, output_index, record)
           VALUES (?, ?, ?) ON CONFLICT(task_id, output_index) DO NOTHING""",
        (task_id, output.index, encode_studio_removal_entry(entry)),
    ).rowcount
    if inserted == 0:
        existing = connection.execute(
            "SELECT record FROM studio_deletion_entries WHERE task_id = ? AND output_index = ?",
            (task_id, output.index),
        ).fetchone()
        if existing is None or decode_studio_removal_entry(existing[0]).receipt != output.receipt:
            raise StateError("Studio deletion evidence differs from its saved output.")


def sync_begin_studio_deletion_cleaning(
    connection: sqlite3.Connection, request_id: str, task_id: str
) -> bool:
    with SQLiteSavepoint(connection, "studio_deletion_inventory"):
        claimed = _claimed_task(connection, request_id, task_id, StudioDeletionPhase.CANCELLING)
        if claimed is None:
            return False
        owned = _private_settled(claimed.row)
        if claimed.row is None or owned is None:
            return False
        after_index, complete, outputs = _inventory_page(
            connection, claimed.row, owned, claimed.after_index
        )
        for output in outputs:
            _record_removal(connection, task_id, output)
        now = epoch_ms()
        connection.execute(
            """UPDATE studio_deletion_evidence
               SET inventory_after_index = ?, inventory_ready = ?, updated_at_ms = ?
               WHERE task_id = ?""",
            (after_index, int(complete), now, task_id),
        )
        if not complete:
            return True
        connection.execute(
            """UPDATE studio_deletion_targets SET phase = ?,
               updated_at_ms = max(?, updated_at_ms + 1)
               WHERE request_id = ? AND task_id = ?""",
            (StudioDeletionPhase.CLEANING.value, now, request_id, task_id),
        )
        sync_enqueue_studio_creations_changed(connection, claimed.user_id, (task_id,))
        return True


def _finish(
    connection: sqlite3.Connection, request_id: str, user_id: int, task_ids: tuple[str, ...]
) -> StudioDeletionPurge:
    now = epoch_ms()
    connection.execute(
        """INSERT OR IGNORE INTO studio_deletion_tombstones (user_id, task_id, deleted_at_ms)
           VALUES (?, ?, ?)""",
        (user_id, task_ids[0], now),
    )
    connection.execute(
        """UPDATE studio_deletion_targets SET phase = ?, updated_at_ms = max(?, updated_at_ms + 1)
           WHERE request_id = ? AND task_id = ?""",
        (StudioDeletionPhase.DELETED.value, now, request_id, task_ids[0]),
    )
    connection.execute("DELETE FROM studio_deletion_evidence WHERE task_id = ?", (task_ids[0],))
    sync_enqueue_studio_creations_changed(connection, user_id, task_ids)
    return StudioDeletionPurge.PURGED


def _settle_direct_follow_ups(connection: sqlite3.Connection, user_id: int, task_id: str) -> None:
    while parents := connection.execute(
        """UPDATE studio_follow_up_upscales
           SET state = 'cancelled', child_task_id = NULL, error = NULL, updated_at_ms = ?
           WHERE (task_id, output_index) IN (
               SELECT follow_up.task_id, follow_up.output_index
               FROM studio_follow_up_upscales AS follow_up
               JOIN unified_tasks AS parent ON parent.task_id = follow_up.task_id
               WHERE follow_up.child_task_id = ? AND parent.user_id = ?
               ORDER BY follow_up.task_id, follow_up.output_index LIMIT ?
           ) RETURNING task_id""",
        (epoch_ms(), task_id, user_id, _RELATED_CREATION_LIMIT),
    ).fetchall():
        sync_enqueue_studio_creations_changed(
            connection, user_id, tuple(sorted({str(parent[0]) for parent in parents}))
        )


def sync_purge_studio_deletion_target(
    connection: sqlite3.Connection, request_id: str, task_id: str
) -> StudioDeletionPurge:
    with SQLiteSavepoint(connection, "studio_deletion_purge"):
        claimed = _claimed_task(connection, request_id, task_id, StudioDeletionPhase.CLEANING)
        if claimed is None:
            return StudioDeletionPurge.BLOCKED
        if (
            not claimed.inventory_ready
            or connection.execute(
                """SELECT 1 FROM studio_deletion_entries
               WHERE task_id = ? AND state IN ('pending', 'moving', 'captured', 'retained') LIMIT 1""",
                (task_id,),
            ).fetchone()
            is not None
        ):
            return StudioDeletionPurge.BLOCKED
        user_id, row = claimed.user_id, claimed.row
        owned = _private_settled(row)
        if owned is None:
            return StudioDeletionPurge.BLOCKED
        workspace = owned.recipe.publication_workspace
        if workspace is None:
            raise StateError("Studio record purge requires its accepted workspace.")
        account = resolve_studio_deletion_access(*load_human_account_policy(connection, user_id))
        require_workspace_reference(account, workspace.reference)
        if studio_deletion_attempt_expired(claimed.attempt_started_at_ms, now_ms=epoch_ms()):
            raise build_studio_deletion_expired_error()
        _settle_direct_follow_ups(connection, user_id, task_id)
        if (
            connection.execute(
                "DELETE FROM unified_tasks WHERE task_id = ? AND user_id = ?", (task_id, user_id)
            ).rowcount
            != 1
        ):
            raise StateError("The claimed Studio creation could not be purged.")
        sync_begin_studio_source_invalidations(connection, user_id, task_id)
        return _finish(connection, request_id, user_id, (task_id,))
