"""SoAI - Bounded account-owned Studio task reads [backend/database/repositories/tasks/studio_reads.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from functools import partial
from typing import TYPE_CHECKING

import aiosqlite

from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.errors.exceptions import NotFoundError, StateError, ValidationError
from core.media.image_outcome_fields import encode_image_failure
from core.state.errors import DatabaseTimeoutError
from core.studio.account_access import resolve_studio_artifact_access, resolve_studio_read_access
from core.studio.artifact_refresh import (
    StudioOutputRefresh,
    StudioVerificationPage,
    missing_artifact,
    revalidate_studio_output_refreshes,
    studio_artifact_workspace_changed,
)
from core.studio.history_cursor import StudioHistoryCursor
from core.studio.history_filters import StudioHistoryFilters
from core.studio.image_artifacts import ImagePublicationState
from core.studio.image_publication import global_image_artifact
from core.studio.rejected_record import IMAGE_RECORD_REJECTION_MESSAGE
from core.studio.task_metadata import studio_image_scope_matches
from core.studio.task_projection import (
    project_image_terminal_cleanup,
    project_studio_image,
    resolve_active_image_cleanup_message,
)
from core.studio.title import normalize_studio_title
from core.studio.workspace_binding import studio_can_project_files
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from core.types.json import JSONDict, is_json_dict
from core.users.user_id import require_strict_user_id
from core.validation.strict_numbers import require_int_in_range_strict
from database.core.query_execution import query_one_to_dict
from database.core.read_transaction import run_read_transaction
from database.core.sqlite_values import SQLiteRowDict
from database.repositories.tasks.account_access import read_human_account_policy
from database.repositories.tasks.image_task_state import (
    PersistedImageTaskState,
    decode_image_task_state,
)
from database.repositories.tasks.studio_comparison import studio_comparison_source_available
from database.repositories.tasks.studio_deletion_claims import (
    STUDIO_DELETION_PROJECTION_SQL,
    decode_studio_deletion_projection,
)
from database.repositories.tasks.studio_follow_ups import attach_studio_follow_ups
from database.repositories.tasks.studio_history_page import (
    STUDIO_CONVERSATION_ID_SQL,
    history_query_digest,
    read_studio_history_page,
)
from database.repositories.tasks.studio_output_records import build_studio_artifact_owner
from database.repositories.tasks.studio_search import read_studio_search_term
from database.schema_scripts.unified_tasks import studio_image_recovery_predicate

if TYPE_CHECKING:
    from database.repositories.tasks.internal_protocols import (
        DatabaseTasksCoreAndSecretsOwnerProtocol,
    )

__all__ = (
    "read_owned_studio",
    "read_studio_verification_detail",
    "list_owned_studio",
    "require_studio_catalog_access",
)


def _studio_columns(*, detail: bool) -> str:
    return f"""SELECT unified_tasks.task_id, unified_tasks.status, unified_tasks.created_at_ms,
    unified_tasks.user_id, unified_tasks.updated_at_ms, unified_tasks.completed_at_ms, unified_tasks.cancellation_requested_at_ms,
    unified_tasks.error_type, unified_tasks.public_error_message, unified_tasks.studio_title,
    unified_tasks.studio_title_revision, unified_tasks.metadata, unified_tasks.result,
    unified_tasks.orchestration_state, unified_tasks.progress_details,
    {STUDIO_CONVERSATION_ID_SQL if detail else "NULL AS studio_conversation_id"},
    {STUDIO_DELETION_PROJECTION_SQL}"""


async def _read_policy(connection: aiosqlite.Connection, user_id: int) -> tuple[JSONDict, bool]:
    return resolve_studio_read_access(*await read_human_account_policy(connection, user_id))


async def require_studio_catalog_access(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol, user_id: int
) -> None:
    await self.core.reader.execute_read(_read_policy, user_id)


def _decode_for_projection(row: SQLiteRowDict) -> PersistedImageTaskState | None:
    try:
        return decode_image_task_state(row)
    except (StateError, ValidationError):
        return None


def _project(
    row: SQLiteRowDict, owned: PersistedImageTaskState | None, *, detail: bool, read_files: bool
) -> JSONDict:
    result: JSONDict = {
        key: row.get(key)
        for key in (
            "task_id",
            "status",
            "created_at_ms",
            "updated_at_ms",
            "completed_at_ms",
            "cancellation_requested_at_ms",
            "error_type",
            "public_error_message",
        )
    }
    result.update(
        title=normalize_studio_title(row.get("studio_title")),
        title_revision=row.get("studio_title_revision", 0),
        deletion=decode_studio_deletion_projection(
            row.get("studio_deletion"), read_files=read_files
        ),
    )
    result["public_error"] = None
    if owned is None:
        result.update(image_unavailable=True, public_error_message=IMAGE_RECORD_REJECTION_MESSAGE)
        return result
    if owned.terminal is not None:
        result.update(project_image_terminal_cleanup(owned.terminal))
        if failure := owned.terminal.failure:
            result["public_error"] = encode_image_failure(failure)
            result["error_type"] = failure.code
            result["public_error_message"] = failure.message
    elif isinstance(progress_details := row.get("progress_details"), str):
        if cleanup_message := resolve_active_image_cleanup_message(progress_details):
            result.update(cleanup_pending=True, status_message=cleanup_message)
    result.update(
        project_studio_image(
            str(row["task_id"]),
            owned.recipe,
            owned.execution,
            detail=detail,
            read_files=read_files,
            terminal=owned.terminal is not None,
        )
    )
    result["files_accessible"] = read_files
    origin = owned.recipe.provenance.get("origin") if owned.recipe.provenance is not None else None
    if is_json_dict(origin):
        origin_type = origin.get("type")
        if origin_type == "chat":
            result["origin"] = {
                "type": "chat",
                "conversation_id": row.get("studio_conversation_id"),
            }
        elif origin_type in ("studio", "tool"):
            result["origin"] = {"type": origin_type}
    return result


async def _load_owned_row(
    connection: aiosqlite.Connection, user_id: int, task_id: str
) -> SQLiteRowDict:
    row = await query_one_to_dict(
        connection,
        f"{_studio_columns(detail=True)} FROM unified_tasks WHERE user_id = ? AND {studio_image_recovery_predicate()} AND task_id = ?",
        (user_id, task_id),
    )
    if row is None:
        raise NotFoundError("This Studio task is unavailable.")
    return row


async def _read_owned(
    connection: aiosqlite.Connection,
    user_id: int,
    task_id: str,
    *,
    verification: tuple[StudioOutputRefresh, ...] | None,
) -> JSONDict:
    account, policy = await read_human_account_policy(connection, user_id)
    user, read_files = resolve_studio_read_access(account, policy)
    row = await _load_owned_row(connection, user_id, task_id)
    owned = _decode_for_projection(row)
    workspace = user.get("workspace_path")
    allow_paths = (
        owned is not None
        and studio_image_scope_matches(owned.metadata)
        and studio_can_project_files(read_files, workspace, owned.recipe.publication_workspace)
    )
    if verification is not None:
        if owned is None:
            raise missing_artifact()
        if not allow_paths:
            resolve_studio_artifact_access(account, policy)
            raise studio_artifact_workspace_changed()
    result = _project(row, owned, detail=True, read_files=allow_paths)
    if verification is not None and owned is not None:
        result["output_refresh"] = revalidate_studio_output_refreshes(
            (
                global_image_artifact(owned.execution, output)
                for output in owned.execution.produced_artifacts
            ),
            verification,
        )
    if read_files and owned is not None:
        result["comparison_source_available"] = (
            allow_paths
            and await studio_comparison_source_available(
                connection, user_id, task_id, workspace, owned
            )
        )
    await attach_studio_follow_ups(connection, task_id, result.get("outputs"))
    return result


async def _list_owned(
    connection: aiosqlite.Connection,
    user_id: int,
    limit: int,
    cursor: StudioHistoryCursor | None,
    term: str,
    query_digest: str | None,
    exact_task_id: bool,
    *,
    hide_upscaled_originals: bool,
    deadline: MonotonicDeadline | None,
    filters: StudioHistoryFilters,
) -> JSONDict:
    user, read_files = await _read_policy(connection, user_id)
    workspace = user.get("workspace_path")

    def project(row: SQLiteRowDict) -> JSONDict:
        owned = _decode_for_projection(row)
        allow_paths = owned is not None and studio_can_project_files(
            read_files, workspace, owned.recipe.publication_workspace
        )
        return _project(row, owned, detail=False, read_files=allow_paths)

    return await read_studio_history_page(
        connection,
        user_id,
        limit,
        _studio_columns(detail=False),
        cursor,
        term,
        query_digest,
        exact_task_id=exact_task_id,
        hide_upscaled_originals=hide_upscaled_originals,
        filters=filters,
        deadline=deadline,
        project_row=project,
    )


async def read_owned_studio(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    user_id: int,
    task_id: str,
    *,
    verification: tuple[StudioOutputRefresh, ...] | None = None,
) -> JSONDict:
    require_strict_user_id(user_id)

    return await self.core.reader.execute_read(
        run_read_transaction,
        partial(_read_owned, user_id=user_id, task_id=task_id, verification=verification),
    )


async def _verification_detail(
    connection: aiosqlite.Connection, *, user_id: int, task_id: str
) -> StudioVerificationPage | JSONDict:
    account, policy = await read_human_account_policy(connection, user_id)
    user, read_files = resolve_studio_read_access(account, policy)
    row = await _load_owned_row(connection, user_id, task_id)
    owned = _decode_for_projection(row)
    if owned is None:
        return _project(row, None, detail=True, read_files=False)
    if not studio_image_scope_matches(owned.metadata):
        raise missing_artifact()
    if not read_files:
        resolve_studio_artifact_access(account, policy)
    owner = build_studio_artifact_owner(row, owned, user)
    outputs = tuple(
        global_image_artifact(owned.execution, output)
        for output in owned.execution.produced_artifacts
    )
    return StudioVerificationPage(
        owner,
        tuple((output.index, output.publication) for output in outputs),
        None,
        tuple(output for output in outputs if output.publication is ImagePublicationState.SAVED),
    )


async def read_studio_verification_detail(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol, user_id: int, task_id: str
) -> StudioVerificationPage | JSONDict:
    require_strict_user_id(user_id)
    return await self.core.reader.execute_read(
        run_read_transaction, partial(_verification_detail, user_id=user_id, task_id=task_id)
    )


async def list_owned_studio(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    user_id: int,
    *,
    limit: int = 20,
    cursor: str | None = None,
    query: str | None = None,
    hide_upscaled_originals: bool = False,
    filters: StudioHistoryFilters | None = None,
) -> JSONDict:
    require_strict_user_id(user_id)
    require_int_in_range_strict(
        limit, minimum=1, maximum=50, error_message="Studio history limit must be between 1 and 50."
    )
    term, exact_task_id = read_studio_search_term(query, history_user_id=user_id)
    resolved_filters = filters if filters is not None else StudioHistoryFilters()
    digest = history_query_digest(term, hide_upscaled_originals, resolved_filters)
    decoded = StudioHistoryCursor.decode(cursor, user_id, digest, exact_task_id=exact_task_id)

    deadline = (
        deadline_after(LOCAL_IO_TIMEOUT_SEC) if term or resolved_filters.is_filtered else None
    )
    try:
        async with asyncio.timeout_at(deadline.deadline_monotonic if deadline else None):
            return await self.core.reader.execute_read(
                run_read_transaction,
                partial(
                    _list_owned,
                    user_id=user_id,
                    limit=limit,
                    cursor=decoded,
                    term=term,
                    query_digest=digest,
                    exact_task_id=exact_task_id,
                    hide_upscaled_originals=hide_upscaled_originals,
                    deadline=deadline,
                    filters=resolved_filters,
                ),
            )
    except TimeoutError as exception:
        raise DatabaseTimeoutError("Studio history search reached its deadline.") from exception
