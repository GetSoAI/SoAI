"""SoAI - Bounded Studio output page selection and projection [backend/database/repositories/tasks/studio_output_page.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import partial
from typing import TYPE_CHECKING

import aiosqlite

from core.errors.exceptions import NotFoundError, StateError
from core.studio.account_access import resolve_studio_artifact_access, resolve_studio_read_access
from core.studio.artifact_refresh import (
    StudioArtifactOwner,
    StudioOutputRefresh,
    StudioVerificationPage,
    revalidate_studio_output_refreshes,
)
from core.studio.image_artifacts import ImageProducedArtifact, ImagePublicationState
from core.studio.image_publication import studio_output_receipt
from core.studio.output_count import require_studio_output_index
from core.studio.task_projection import (
    project_recorded_image_outcome,
    project_studio_output_progress,
)
from core.studio.workspace_binding import studio_can_project_files
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.users.user_id import require_strict_user_id
from core.validation.strict_numbers import require_int_in_range_strict
from database.core.query_execution import query_one_to_dict, query_to_dicts
from database.core.read_transaction import run_read_transaction
from database.repositories.tasks.account_access import read_human_account_policy
from database.repositories.tasks.studio_follow_ups import attach_studio_follow_ups
from database.repositories.tasks.studio_output_records import (
    build_studio_artifact_owner,
    decode_archived_studio_outcome,
    resolve_owned_studio_image,
)
from database.schema_scripts.unified_tasks import studio_image_history_predicate

if TYPE_CHECKING:
    from core.studio.image_artifacts import ImageArtifactOutcome
    from core.studio.image_execution import ImageExecutionRecord
    from core.studio.image_execution_snapshot import ImageExecutionSnapshot
    from core.studio.workspace_binding import ImageWorkspaceBinding
    from database.repositories.tasks.internal_protocols import (
        DatabaseTasksCoreAndSecretsOwnerProtocol,
    )

__all__ = ("read_owned_studio_outputs", "read_studio_verification_page")


@dataclass(frozen=True, slots=True)
class _StudioOutputPage:
    execution: ImageExecutionRecord
    workspace: ImageWorkspaceBinding | None
    records: tuple[tuple[ImageArtifactOutcome, ImageExecutionSnapshot], ...]
    next_after_index: int | None
    owner: StudioArtifactOwner | None


async def _read_page(
    connection: aiosqlite.Connection,
    user_id: int,
    task_id: str,
    after_index: int,
    limit: int,
    *,
    verify: bool = False,
) -> _StudioOutputPage:
    account, policy = await read_human_account_policy(connection, user_id)
    user, read_files = resolve_studio_read_access(account, policy)
    row = await query_one_to_dict(
        connection,
        f"""SELECT task_id, user_id, created_at_ms, status, metadata, orchestration_state, result
        FROM unified_tasks WHERE task_id = ? AND user_id = ? AND {studio_image_history_predicate()}""",
        (task_id, user_id),
    )
    owned = resolve_owned_studio_image(row)
    if row is None or owned is None:
        raise NotFoundError("This Studio task is unavailable.")
    execution = owned.execution
    workspace = owned.recipe.publication_workspace
    allow_paths = studio_can_project_files(read_files, user.get("workspace_path"), workspace)
    owner = None
    if verify:
        if not read_files:
            resolve_studio_artifact_access(account, policy)
        owner = build_studio_artifact_owner(row, owned, user)
    records: list[tuple[ImageArtifactOutcome, ImageExecutionSnapshot]] = []
    if execution.archived_outputs is not None:
        rows = await query_to_dicts(
            connection,
            """SELECT output_index, outcome, execution_snapshot FROM studio_output_archive
               WHERE task_id = ? AND output_index > ? ORDER BY output_index LIMIT ?""",
            (task_id, after_index, limit + 1),
        )
        records.extend(decode_archived_studio_outcome(entry, owned) for entry in rows)
    for output in execution.outcomes:
        index = execution.global_output_index(output.index)
        if len(records) <= limit and index > after_index:
            records.append((replace(output, index=index), execution.snapshot))
    return _StudioOutputPage(
        execution,
        workspace if allow_paths else None,
        tuple(records[:limit]),
        records[limit - 1][0].index if len(records) > limit else None,
        owner,
    )


async def _project_page(
    connection: aiosqlite.Connection,
    *,
    user_id: int,
    task_id: str,
    after_index: int,
    limit: int,
    verified_page: StudioVerificationPage | None,
    refreshes: tuple[StudioOutputRefresh, ...],
) -> JSONDict:
    page = await _read_page(
        connection, user_id, task_id, after_index, limit, verify=verified_page is not None
    )
    records = page.records
    cursor = page.next_after_index
    if verified_page is not None:
        selected = {index for index, _ in verified_page.outputs}
        records = tuple(record for record in records if record[0].index in selected)
        cursor = verified_page.next_after_index
    outputs: list[JSONValue] = [
        project_recorded_image_outcome(
            output,
            output.index,
            snapshot,
            receipt=(
                studio_output_receipt(task_id, page.workspace, output)
                if page.workspace is not None and isinstance(output, ImageProducedArtifact)
                else None
            ),
        )
        for output, snapshot in records
    ]
    if page.workspace is not None and records:
        indices = tuple(output.index for output, _ in records)
        placeholders = ", ".join("?" for _ in indices)
        removals = await query_to_dicts(
            connection,
            f"""SELECT output_index, state FROM studio_deletion_entries
                WHERE task_id = ? AND output_index IN ({placeholders})""",
            (task_id, *indices),
        )
        states = {entry["output_index"]: entry["state"] for entry in removals}
        for projected, index in zip(outputs, indices, strict=True):
            if is_json_dict(projected) and isinstance(state := states.get(index), str):
                projected["deletion_removal"] = state
    await attach_studio_follow_ups(connection, task_id, outputs)
    result: JSONDict = {
        "outputs": outputs,
        "next_after_index": cursor,
    }
    if verified_page is not None:
        result["output_refresh"] = revalidate_studio_output_refreshes(
            (output for output, _ in records if isinstance(output, ImageProducedArtifact)),
            refreshes,
        )
    if (progress := project_studio_output_progress(page.execution)) is not None:
        result["output_progress"] = progress
    return result


async def read_owned_studio_outputs(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    user_id: int,
    task_id: str,
    *,
    after_index: int | None = None,
    limit: int = 20,
    verified_page: StudioVerificationPage | None = None,
    refreshes: tuple[StudioOutputRefresh, ...] = (),
) -> JSONDict:
    _require_page_parameters(user_id, after_index, limit)
    return await self.core.reader.execute_read(
        run_read_transaction,
        partial(
            _project_page,
            verified_page=verified_page,
            refreshes=refreshes,
            user_id=user_id,
            task_id=task_id,
            after_index=after_index if after_index is not None else -1,
            limit=limit,
        ),
    )


async def _verification_page(
    connection: aiosqlite.Connection, *, user_id: int, task_id: str, after_index: int, limit: int
) -> StudioVerificationPage:
    page = await _read_page(connection, user_id, task_id, after_index, limit, verify=True)
    if page.owner is None:
        raise StateError("Studio verification page has no authorized owner.")
    return StudioVerificationPage(
        page.owner,
        tuple(
            (
                output.index,
                output.publication if isinstance(output, ImageProducedArtifact) else None,
            )
            for output, _ in page.records
        ),
        page.next_after_index,
        tuple(
            output
            for output, _ in page.records
            if isinstance(output, ImageProducedArtifact)
            and output.publication is ImagePublicationState.SAVED
        ),
    )


async def read_studio_verification_page(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    user_id: int,
    task_id: str,
    *,
    after_index: int | None,
    limit: int,
) -> StudioVerificationPage:
    _require_page_parameters(user_id, after_index, limit)
    return await self.core.reader.execute_read(
        run_read_transaction,
        partial(
            _verification_page,
            user_id=user_id,
            task_id=task_id,
            after_index=after_index if after_index is not None else -1,
            limit=limit,
        ),
    )


def _require_page_parameters(user_id: int, after_index: int | None, limit: int) -> None:
    require_strict_user_id(user_id)
    if after_index is not None:
        require_studio_output_index(after_index, error_message="Studio output cursor is invalid.")
    require_int_in_range_strict(
        limit, minimum=1, maximum=50, error_message="Studio output limit must be between 1 and 50."
    )
