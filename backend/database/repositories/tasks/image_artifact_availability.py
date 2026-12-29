"""SoAI - Conditional recorded artifact availability [backend/database/repositories/tasks/image_artifact_availability.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from dataclasses import replace
from typing import TYPE_CHECKING

from core.concurrency.deadlines import MonotonicDeadline
from core.errors.exceptions import ValidationError
from core.serialization.json import serialize_json_compact_stable_strict
from core.studio.artifact_refresh import (
    StudioArtifactObservation,
    StudioArtifactObservationsWrite,
    build_studio_verification_timeout,
)
from core.studio.image_artifacts import (
    ImageArtifactAvailability,
    ImageProducedArtifact,
    ImagePublicationState,
    encode_image_artifact_outcome,
)
from core.studio.image_execution import ImageExecutionRecord
from core.tasks.enums import TaskStatus
from core.users.user_id import require_strict_user_id
from core.validation.epoch import require_unix_epoch_ms
from core.validation.strict_numbers import require_non_negative_int_strict
from database.core.query_execution import sync_fetch_all_as_dicts, sync_fetch_one_as_dict
from database.core.sqlite_numbers import coerce_required_int_from_sqlite_row
from database.core.sqlite_values import SQLiteRowDict
from database.repositories.event_outbox.studio_changes import sync_enqueue_studio_creations_changed
from database.repositories.tasks.image_task_state import (
    PersistedImageTaskState,
    store_image_execution_checkpoint,
)
from database.repositories.tasks.studio_account_access import require_studio_artifact_access
from database.repositories.tasks.studio_output_records import (
    load_recorded_studio_artifact,
    resolve_owned_studio_image,
)

if TYPE_CHECKING:
    from database.repositories.tasks.internal_protocols import (
        DatabaseTasksCoreAndSecretsOwnerProtocol,
    )

__all__ = ("record_studio_artifact_observations",)

_STUDIO_OBSERVATION_BATCH_LIMIT = 10


async def record_studio_artifact_observations(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    task_id: str,
    user_id: int,
    tracking_id: str,
    expected: ImageExecutionRecord,
    observations: tuple[StudioArtifactObservation, ...],
    deadline: MonotonicDeadline | None,
) -> StudioArtifactObservationsWrite:
    return await self.core.writer.queue_write_operation(
        _record_studio_artifact_observations,
        task_id,
        user_id,
        tracking_id,
        expected,
        observations,
        deadline,
        retain_resources_until_complete=expected.archived_outputs is not None,
    )


def _require_time(deadline: MonotonicDeadline | None) -> None:
    if deadline is not None and deadline.expired():
        raise build_studio_verification_timeout()


def _archive_rows(
    connection: sqlite3.Connection, task_id: str, indices: tuple[int, ...]
) -> dict[int, SQLiteRowDict]:
    if not indices:
        return {}
    placeholders = ", ".join("?" for _ in indices)
    rows = sync_fetch_all_as_dicts(
        connection.execute(
            f"""SELECT output_index, outcome, execution_snapshot FROM studio_output_archive
                WHERE task_id = ? AND output_index IN ({placeholders})""",
            (task_id, *indices),
        )
    )
    return {coerce_required_int_from_sqlite_row(row, "output_index"): row for row in rows}


def _qualifies(
    owned: PersistedImageTaskState,
    expected: ImageExecutionRecord,
    tracking_id: str,
) -> bool:
    if expected.archived_outputs is not None:
        return owned.execution.archived_outputs is not None
    owner = (
        owned.terminal.tracking_id
        if owned.terminal is not None
        else owned.orchestration.get("tracking_id")
    )
    return owner == tracking_id and expected.matches_checkpoint_allowing_availability(
        owned.execution
    )


def _current_matches(
    execution: ImageExecutionRecord, index: int, observed: ImageProducedArtifact
) -> bool:
    return (
        index < len(execution.outcomes)
        and observed.publication is ImagePublicationState.SAVED
        and observed == execution.outcomes[index]
    )


def _record_studio_artifact_observations(
    connection: sqlite3.Connection,
    task_id: str,
    user_id: int,
    tracking_id: str,
    expected: ImageExecutionRecord,
    observations: tuple[StudioArtifactObservation, ...],
    deadline: MonotonicDeadline | None,
) -> StudioArtifactObservationsWrite:
    _require_time(deadline)
    require_strict_user_id(user_id)
    if not 1 <= len(observations) <= _STUDIO_OBSERVATION_BATCH_LIMIT:
        raise ValidationError("Studio observation batches require one to ten outputs.")
    changed: dict[int, ImageProducedArtifact] = {}
    for observation in observations:
        observed = observation.output
        require_unix_epoch_ms(
            observation.observed_at_ms, error_message="Image observation time is invalid."
        )
        require_non_negative_int_strict(
            observed.index, error_message="Image artifact index must be nonnegative."
        )
        if (
            observation.availability is ImageArtifactAvailability.UNVERIFIED
            or observed.index in changed
        ):
            raise ValidationError(
                "Only a distinct and conclusive image observation updates availability."
            )
        changed[observed.index] = replace(
            observed,
            availability=observation.availability,
            verified_at_ms=observation.observed_at_ms,
        )
    row = sync_fetch_one_as_dict(
        connection.execute(
            "SELECT * FROM unified_tasks WHERE task_id = ? AND user_id = ?", (task_id, user_id)
        )
    )
    owned = resolve_owned_studio_image(row)
    if row is None or owned is None or not _qualifies(owned, expected, tracking_id):
        return StudioArtifactObservationsWrite(())
    workspace = owned.recipe.publication_workspace
    if workspace is None:
        return StudioArtifactObservationsWrite(())
    execution = owned.execution
    counted = execution.archived_outputs is not None
    first_current = execution.global_output_index(0)
    archived = _archive_rows(
        connection, task_id, tuple(index for index in changed if index < first_current)
    )
    require_studio_artifact_access(connection, user_id, workspace.reference)
    _require_time(deadline)
    committed: list[int] = []
    current_updates: dict[int, ImageProducedArtifact] = {}
    for observation in observations:
        observed = observation.output
        index = observed.index
        updated = changed[index]
        if observation.observed_at_ms < (observed.verified_at_ms or 0):
            continue
        local_index = index - first_current
        if not counted:
            if _current_matches(expected, index, observed) and _current_matches(
                execution, index, observed
            ):
                current_updates[index] = updated
            continue
        archived_row = archived.get(index)
        record = archived_row if archived_row is not None else row
        if load_recorded_studio_artifact(record, owned, task_id, index) != observed:
            continue
        if archived_row is None:
            current_updates[local_index] = replace(updated, index=local_index)
        elif (
            connection.execute(
                """UPDATE studio_output_archive SET outcome = ?
               WHERE task_id = ? AND output_index = ? AND outcome = ?""",
                (
                    serialize_json_compact_stable_strict(encode_image_artifact_outcome(updated)),
                    task_id,
                    index,
                    archived_row["outcome"],
                ),
            ).rowcount
            == 1
        ):
            committed.append(index)
    current = None
    if current_updates:
        current = store_image_execution_checkpoint(
            connection,
            row,
            owned,
            replace(
                execution,
                outcomes=tuple(
                    current_updates.get(index, output)
                    for index, output in enumerate(execution.outcomes)
                ),
                update_sequence=execution.update_sequence + 1,
            ),
        )
        committed.extend(first_current + index for index in current_updates)
        if (
            row["status"] == TaskStatus.COMPLETED
            and not counted
            and any(
                isinstance(output, ImageProducedArtifact)
                and (updated_output := current_updates.get(output.index)) is not None
                and output.availability is not updated_output.availability
                for output in execution.outcomes
            )
            and connection.execute(
                """SELECT 1 FROM studio_follow_up_upscales
                   WHERE child_task_id = ? AND state = 'admitted' LIMIT 1""",
                (task_id,),
            ).fetchone()
            is not None
        ):
            sync_enqueue_studio_creations_changed(connection, user_id, (task_id,))
    _require_time(deadline)
    return StudioArtifactObservationsWrite(tuple(committed), current)
