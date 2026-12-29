"""SoAI - Resolution of owned Studio comparison originals [backend/database/repositories/tasks/studio_comparison.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

import aiosqlite

from core.errors.exceptions import StateError, ValidationError
from core.studio.artifact_refresh import StudioComparisonSource, missing_comparison_source
from core.studio.follow_up_upscale import requested_follow_up_upscale
from core.studio.image_terminal_result import studio_comparison_original_indices
from core.studio.output_count import require_studio_output_index
from core.studio.submission import StudioSubmissionRecord, build_studio_follow_up_request_id
from core.tasks.identifiers import require_task_id
from core.types.json import JSONValue, is_json_dict
from core.users.user_id import require_strict_user_id
from database.core.query_execution import query_one_to_dict
from database.core.read_transaction import run_read_transaction
from database.repositories.tasks.studio_output_records import (
    load_recorded_studio_artifact,
    owned_studio_output_query,
    read_authorized_studio_output_row,
    resolve_owned_studio_image,
)

if TYPE_CHECKING:
    from database.repositories.tasks.image_task_state import PersistedImageTaskState
    from database.repositories.tasks.internal_protocols import (
        DatabaseTasksCoreAndSecretsOwnerProtocol,
    )

__all__ = ("read_owned_studio_original", "resolve_studio_comparison_source")


async def studio_comparison_source_available(
    connection: aiosqlite.Connection,
    user_id: int,
    task_id: str,
    workspace: JSONValue,
    owned: PersistedImageTaskState,
) -> bool:
    if not isinstance(workspace, str):
        return False
    try:
        source = await resolve_studio_comparison_source(
            connection, user_id, task_id, workspace, owned
        )
    except (StateError, ValidationError):
        return False
    return source is not None


async def _source_task(
    connection: aiosqlite.Connection,
    user_id: int,
    task_id: str,
    owned: PersistedImageTaskState,
) -> PersistedImageTaskState | None:
    if owned.recipe.requested.operation == "image_edit":
        return owned
    if owned.recipe.requested.operation != "image_upscale":
        return None
    submission = StudioSubmissionRecord.from_dict(owned.metadata.get("studio_submission"))
    if submission.task_id(user_id) != task_id:
        return None
    if submission.namespace != "studio_follow_up":
        return owned
    provenance = owned.recipe.provenance
    source = provenance.get("source_output") if provenance is not None else None
    if not is_json_dict(source):
        return None
    parent_id = require_task_id(source.get("task_id"), error_message="Invalid Studio edit parent.")
    parent_index = require_studio_output_index(
        source.get("index"), error_message="Invalid Studio parent output index."
    )
    if submission.request_id != build_studio_follow_up_request_id(parent_id, parent_index):
        return None
    follow_up = await query_one_to_dict(
        connection,
        """SELECT state, child_task_id FROM studio_follow_up_upscales
           WHERE task_id = ? AND output_index = ?""",
        (parent_id, parent_index),
    )
    if follow_up is None or not (
        follow_up["state"] == "pending"
        or (follow_up["state"] == "admitted" and follow_up["child_task_id"] == task_id)
    ):
        return owned
    row = await query_one_to_dict(
        connection, owned_studio_output_query(), (parent_index, parent_id, user_id)
    )
    parent = resolve_owned_studio_image(row)
    if (
        row is None
        or parent is None
        or requested_follow_up_upscale(parent.recipe.requested) is None
    ):
        return owned
    parent_workspace = parent.recipe.publication_workspace
    workspace = owned.recipe.publication_workspace
    if (
        parent_workspace is None
        or workspace is None
        or parent_workspace.reference != workspace.reference
        or parent_workspace.root_path != workspace.root_path
    ):
        return owned
    output = load_recorded_studio_artifact(row, parent, parent_id, parent_index)
    if (
        output is None
        or output.receipt is None
        or output.receipt.sha256_hex != source.get("sha256")
    ):
        return owned
    return parent if parent.recipe.requested.operation == "image_edit" else owned


async def resolve_studio_comparison_source(
    connection: aiosqlite.Connection,
    user_id: int,
    task_id: str,
    workspace_reference: str,
    owned: PersistedImageTaskState,
) -> PersistedImageTaskState | None:
    workspace = owned.recipe.publication_workspace
    if workspace is None or workspace.reference != workspace_reference:
        return None
    source = await _source_task(connection, user_id, task_id, owned)
    if source is None:
        return None
    candidates = (owned,) if source is owned else (source, owned)
    for candidate in candidates:
        if studio_comparison_original_indices(
            candidate.execution,
            candidate.assets,
            failure=candidate.terminal.failure if candidate.terminal is not None else None,
        ):
            return candidate
    return None


async def _read_original(
    connection: aiosqlite.Connection, user_id: int, task_id: str, index: int
) -> StudioComparisonSource:
    row, owned, owner = await read_authorized_studio_output_row(connection, user_id, task_id, index)
    output = load_recorded_studio_artifact(row, owned, task_id, index)
    if output is None or output.receipt is None:
        raise missing_comparison_source()
    source = await resolve_studio_comparison_source(
        connection, user_id, task_id, owner.workspace.reference, owned
    )
    if source is None:
        raise missing_comparison_source()
    return StudioComparisonSource(
        source.assets.inputs[0],
        output.receipt,
        source.recipe.resources.maximum_bytes,
        owner.workspace,
        owner.account,
    )


async def read_owned_studio_original(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol, user_id: int, task_id: str, index: int
) -> StudioComparisonSource:
    require_strict_user_id(user_id)
    require_task_id(task_id, error_message="Invalid Studio task identity.")
    require_studio_output_index(index, error_message="Invalid Studio output index.")
    return await self.core.reader.execute_read(
        run_read_transaction, partial(_read_original, user_id=user_id, task_id=task_id, index=index)
    )
