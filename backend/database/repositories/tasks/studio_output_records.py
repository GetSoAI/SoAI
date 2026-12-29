"""SoAI - Owned current and archived Studio output reads [backend/database/repositories/tasks/studio_output_records.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING

import aiosqlite

from core.errors.exceptions import StateError, ValidationError
from core.serialization.json_parsing import parse_json_dict
from core.studio.account_access import resolve_studio_artifact_access
from core.studio.artifact_refresh import (
    StudioArtifactOwner,
    StudioSavedOutput,
    missing_artifact,
    studio_artifact_workspace_changed,
)
from core.studio.follow_up_upscale import (
    build_studio_follow_up_request,
    requested_follow_up_upscale,
)
from core.studio.image_artifacts import (
    ImageProducedArtifact,
    ImagePublicationState,
    decode_image_artifact_outcome,
)
from core.studio.image_execution import ImageExecutionPolicy
from core.studio.image_execution_snapshot import ImageExecutionSnapshot
from core.studio.image_operations import studio_noise_percent
from core.studio.image_publication import validate_image_publication_receipt
from core.studio.output_count import require_studio_output_index
from core.studio.submission import StudioFollowUpSource
from core.studio.task_metadata import studio_image_scope_matches
from core.types.json import JSONDict
from core.users.user_id import require_strict_user_id
from database.core.query_execution import query_one_to_dict
from database.core.read_transaction import run_read_transaction
from database.core.sqlite_numbers import (
    coerce_required_int_from_sqlite_row,
    coerce_required_nonempty_str_from_sqlite_row,
)
from database.core.sqlite_values import SQLiteRowDict
from database.repositories.tasks.account_access import read_human_account_policy
from database.repositories.tasks.image_task_state import (
    PersistedImageTaskState,
    decode_image_task_state,
)
from database.repositories.tasks.studio_deletion_claims import active_studio_deletion_claim_sql
from database.schema_scripts.unified_tasks import studio_image_history_predicate

if TYPE_CHECKING:
    import sqlite3

    from core.studio.image_artifacts import ImageArtifactOutcome
    from database.repositories.tasks.internal_protocols import (
        DatabaseTasksCoreAndSecretsOwnerProtocol,
    )

__all__ = (
    "owned_studio_output_query",
    "build_studio_artifact_owner",
    "decode_archived_studio_outcome",
    "load_recorded_studio_artifact",
    "read_authorized_studio_output_row",
    "read_owned_studio_artifact",
    "read_studio_follow_up_source",
    "resolve_owned_studio_image",
    "sync_purge_studio_output_archive_batch",
)


def owned_studio_output_query() -> str:
    return f"""
        SELECT task.*, archive.outcome, archive.execution_snapshot, archive.output_index
        FROM unified_tasks AS task
        LEFT JOIN studio_output_archive AS archive ON archive.task_id = task.task_id
            AND archive.output_index = ?
        WHERE task.task_id = ? AND task.user_id = ? AND {studio_image_history_predicate()}
    """


def resolve_owned_studio_image(
    row: SQLiteRowDict | None, *, allow_missing_scope: bool = False
) -> PersistedImageTaskState | None:
    owned = decode_image_task_state(row) if row is not None else None
    if (
        owned is not None
        and owned.execution.policy is ImageExecutionPolicy.STUDIO
        and studio_image_scope_matches(owned.metadata, allow_missing=allow_missing_scope)
    ):
        return owned
    return None


def decode_archived_studio_outcome(
    row: SQLiteRowDict, owned: PersistedImageTaskState
) -> tuple[ImageArtifactOutcome, ImageExecutionSnapshot]:
    outcome = decode_image_artifact_outcome(
        parse_json_dict(
            coerce_required_nonempty_str_from_sqlite_row(row, "outcome"), reject_duplicate_keys=True
        )
    )
    snapshot = ImageExecutionSnapshot.from_dict(
        parse_json_dict(
            coerce_required_nonempty_str_from_sqlite_row(row, "execution_snapshot"),
            reject_duplicate_keys=True,
        )
    )
    if outcome.index != coerce_required_int_from_sqlite_row(row, "output_index"):
        raise StateError("Archived image outcome differs from its indexed identity.")
    if (
        owned.execution.archived_outputs is None
        or outcome.index >= owned.execution.global_output_index(0)
    ):
        raise StateError("Archived image output is outside the task's settled range.")
    owned.recipe.selected_candidate(snapshot)
    return outcome, snapshot


def load_recorded_studio_artifact(
    row: SQLiteRowDict, owned: PersistedImageTaskState, task_id: str, index: int
) -> ImageProducedArtifact | None:
    workspace = owned.recipe.publication_workspace
    if workspace is None:
        return None
    execution = owned.execution
    local_index = index - execution.global_output_index(0)
    if local_index < 0 and row.get("outcome") is not None:
        output, _ = decode_archived_studio_outcome(row, owned)
    elif 0 <= local_index < len(execution.outcomes):
        output = replace(execution.outcomes[local_index], index=index)
    else:
        return None
    if (
        not isinstance(output, ImageProducedArtifact)
        or output.publication is not ImagePublicationState.SAVED
        or output.receipt is None
    ):
        return None
    validate_image_publication_receipt(task_id, execution.policy, workspace, output, output.receipt)
    return output


async def read_authorized_studio_output_row(
    connection: aiosqlite.Connection,
    user_id: int,
    task_id: str,
    index: int,
) -> tuple[SQLiteRowDict, PersistedImageTaskState, StudioArtifactOwner]:
    row = await query_one_to_dict(
        connection, owned_studio_output_query(), (index, task_id, user_id)
    )
    if row is None or (owned := resolve_owned_studio_image(row)) is None:
        raise missing_artifact()
    account, policy = await read_human_account_policy(connection, user_id)
    user = resolve_studio_artifact_access(account, policy)
    return row, owned, build_studio_artifact_owner(row, owned, user)


def build_studio_artifact_owner(
    row: SQLiteRowDict, owned: PersistedImageTaskState, account: JSONDict
) -> StudioArtifactOwner:
    workspace = owned.recipe.publication_workspace
    if workspace is None or account.get("workspace_path") != workspace.reference:
        raise studio_artifact_workspace_changed()
    tracking_id = (
        owned.terminal.tracking_id
        if owned.terminal is not None
        else owned.active_context.tracking_id if owned.active_context is not None else None
    )
    if tracking_id is None:
        raise StateError("Studio artifact has no retained tracking authority.")
    return StudioArtifactOwner(
        coerce_required_nonempty_str_from_sqlite_row(row, "task_id"),
        require_strict_user_id(row["user_id"]),
        coerce_required_int_from_sqlite_row(row, "created_at_ms"),
        tracking_id,
        owned.execution,
        workspace,
        owned.recipe.resources.maximum_bytes,
        account,
    )


async def _read_owned_artifact(
    connection: aiosqlite.Connection, user_id: int, task_id: str, index: int
) -> StudioSavedOutput | None:
    row, owned, owner = await read_authorized_studio_output_row(connection, user_id, task_id, index)
    output = load_recorded_studio_artifact(row, owned, task_id, index)
    if output is None or output.receipt is None:
        return None
    return StudioSavedOutput(owner, output, output.receipt)


async def read_owned_studio_artifact(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol, user_id: int, task_id: str, index: int
) -> StudioSavedOutput | None:
    require_strict_user_id(user_id)
    require_studio_output_index(index, error_message="Studio output index is invalid.")
    return await self.core.reader.execute_read(
        run_read_transaction,
        partial(_read_owned_artifact, user_id=user_id, task_id=task_id, index=index),
    )


async def _read_follow_up_source(
    connection: aiosqlite.Connection, task_id: str, index: int
) -> StudioFollowUpSource | None:
    row = await query_one_to_dict(
        connection,
        f"""SELECT task.*, archive.outcome, archive.execution_snapshot, archive.output_index,
                  {active_studio_deletion_claim_sql("task.task_id")} AS deletion_claimed
           FROM studio_follow_up_upscales AS follow_up
           JOIN unified_tasks AS task ON task.task_id = follow_up.task_id
           LEFT JOIN studio_output_archive AS archive ON archive.task_id = task.task_id
               AND archive.output_index = follow_up.output_index
           WHERE follow_up.task_id = ? AND follow_up.output_index = ?
               AND follow_up.state = 'pending'""",
        (task_id, index),
    )
    if row is None:
        return None
    user_id = require_strict_user_id(row["user_id"])
    if row.get("cancellation_requested_at_ms") is not None or row.get("deletion_claimed"):
        return StudioFollowUpSource(user_id, True, None, None)
    try:
        owned = resolve_owned_studio_image(row)
        if owned is not None and (follow_up := requested_follow_up_upscale(owned.recipe.requested)):
            artifact = load_recorded_studio_artifact(row, owned, task_id, index)
            if artifact is not None:
                return StudioFollowUpSource(
                    user_id,
                    False,
                    build_studio_follow_up_request(
                        follow_up,
                        artifact,
                        parent_task_id=task_id,
                        noise_percent=studio_noise_percent(owned.recipe.requested),
                        delivery_encoding=owned.recipe.delivery_encoding,
                    ),
                    owned.deadline.duration_ms,
                )
    except (StateError, ValidationError):
        return StudioFollowUpSource(user_id, False, None, None)
    return StudioFollowUpSource(user_id, False, None, None)


async def read_studio_follow_up_source(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol, task_id: str, index: int
) -> StudioFollowUpSource | None:
    require_studio_output_index(index, error_message="Studio output index is invalid.")
    return await self.core.reader.execute_read(
        run_read_transaction, partial(_read_follow_up_source, task_id=task_id, index=index)
    )


def sync_purge_studio_output_archive_batch(connection: sqlite3.Connection, task_id: str) -> bool:
    connection.execute(
        """DELETE FROM studio_output_archive WHERE task_id = ? AND output_index IN (
            SELECT output_index FROM studio_output_archive WHERE task_id = ?
            ORDER BY output_index LIMIT 100
        )""",
        (task_id, task_id),
    )
    return (
        connection.execute(
            "SELECT 1 FROM studio_output_archive WHERE task_id = ? LIMIT 1", (task_id,)
        ).fetchone()
        is None
    )
