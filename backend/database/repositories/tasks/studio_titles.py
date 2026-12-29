"""SoAI - Revision-checked generation title writes [backend/database/repositories/tasks/studio_titles.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from core.errors.exceptions import ConflictError, NotFoundError
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import apply_public_error_payload
from core.studio.account_access import resolve_studio_rename_access
from core.studio.title import StudioTitleEdit, read_studio_title_edit, read_studio_title_edits
from core.types.json import JSONDict, JSONValue
from core.users.user_id import require_strict_user_id
from database.core.savepoints import SQLiteSavepoint
from database.repositories.tasks.account_access import load_human_account_policy
from database.repositories.tasks.studio_deletion_claims import (
    active_studio_deletion_claim_sql,
    build_studio_deletion_conflict,
)
from database.schema_scripts.unified_tasks import studio_image_history_predicate

if TYPE_CHECKING:
    from database.repositories.tasks.internal_protocols import (
        DatabaseTasksCoreAndSecretsOwnerProtocol,
    )

__all__ = ("edit_owned_studio_titles", "rename_owned_studio")


def _write_title(connection: sqlite3.Connection, user_id: int, edit: StudioTitleEdit) -> JSONDict:
    row = connection.execute(
        f"""SELECT studio_title, studio_title_revision,
                   {active_studio_deletion_claim_sql("unified_tasks.task_id")}
            FROM unified_tasks
            WHERE user_id = ? AND task_id = ? AND {studio_image_history_predicate()}""",
        (user_id, edit.task_id),
    ).fetchone()
    if row is None:
        raise NotFoundError("This Studio task is unavailable.")
    current, revision, claimed = row
    if not isinstance(revision, int):
        raise TypeError("Studio title revision must be an integer.")
    result: JSONDict = {"task_id": edit.task_id, "title": edit.title, "title_revision": revision}
    if current == edit.title:
        return result
    if claimed:
        raise build_studio_deletion_conflict((edit.task_id,))
    if revision != edit.expected_revision:
        failure = ConflictError("The generation title changed. Reload it before renaming.")
        apply_public_error_payload(
            failure,
            ErrorPublicPayload(
                code=failure.code,
                message=str(failure),
                details={"reason": "studio_title_conflict", "task_id": edit.task_id},
            ),
        )
        raise failure
    connection.execute(
        """UPDATE unified_tasks SET studio_title = ?, studio_title_revision = ?
           WHERE user_id = ? AND task_id = ?""",
        (edit.title, revision + 1, user_id, edit.task_id),
    )
    return {**result, "title_revision": revision + 1}


def _write_titles(
    connection: sqlite3.Connection, user_id: int, edits: tuple[StudioTitleEdit, ...]
) -> list[JSONDict]:
    with SQLiteSavepoint(connection, "studio_title"):
        resolve_studio_rename_access(*load_human_account_policy(connection, user_id))
        return [_write_title(connection, user_id, edit) for edit in edits]


async def rename_owned_studio(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    user_id: int,
    task_id: str,
    title: JSONValue,
    expected_revision: JSONValue,
) -> JSONDict:
    require_strict_user_id(user_id)
    written = await self.core.writer.queue_write_operation(
        _write_titles,
        user_id,
        (read_studio_title_edit(task_id, title, expected_revision),),
        retain_resources_until_complete=True,
    )
    return {"title": written[0]["title"], "title_revision": written[0]["title_revision"]}


async def edit_owned_studio_titles(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol, user_id: int, payload: JSONDict
) -> JSONDict:
    require_strict_user_id(user_id)
    written = await self.core.writer.queue_write_operation(
        _write_titles,
        user_id,
        read_studio_title_edits(payload),
        retain_resources_until_complete=True,
    )
    items: list[JSONValue] = [*written]
    return {"items": items}
