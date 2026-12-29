"""SoAI - Transactional translation workspace persistence [backend/database/repositories/tasks/translation_workspace.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from functools import partial
from typing import TYPE_CHECKING
from uuid import uuid4

import aiosqlite

from core.errors.exceptions import StateError
from core.serialization.json import serialize_json_compact_stable_strict
from core.serialization.json_parsing import parse_json_dict
from core.tasks.enums import TaskStatus
from core.translation.contracts import MAX_SOURCE_BYTES
from core.translation.workspace import (
    WORKSPACE_ITEM_ID,
    TranslationWorkspaceClaim,
    TranslationWorkspaceDraft,
    get_translation_language_codes,
    workspace_conflict,
)
from core.types.json import JSONDict, is_json_dict
from database.core.query_execution import query_one_to_dict, sync_fetch_one_as_dict
from database.core.read_transaction import run_read_transaction
from database.repositories.tasks.account_access import read_human_account_policy
from database.repositories.tasks.translation_account_access import (
    require_translation_account_access,
    require_translation_account_policy,
)

if TYPE_CHECKING:
    from database.core.sqlite_values import SQLiteRowDict
    from database.repositories.tasks.internal_protocols import DatabaseTaskAdmissionOwnerProtocol


__all__ = (
    "claim_translation_workspace",
    "read_translation_workspace",
    "save_translation_workspace",
    "settle_translation_workspace",
)


_WORKSPACE_SQL = """
    SELECT workspace.*, task.cancellation_requested_at_ms
    FROM webui_translation_workspaces AS workspace
    LEFT JOIN unified_tasks AS task ON task.task_id = workspace.task_id
        AND task.user_id = workspace.user_id
    WHERE workspace.user_id = ?
"""


def _snapshot(user_id: int, row: SQLiteRowDict | None) -> JSONDict:
    draft_json = row.get("draft") if row is not None else None
    if row is not None and not isinstance(draft_json, str):
        raise StateError("Saved translation workspace is invalid.")
    draft = (
        TranslationWorkspaceDraft.decode(
            parse_json_dict(draft_json, reject_duplicate_keys=True), stored=True
        )
        if isinstance(draft_json, str)
        else TranslationWorkspaceDraft("", "auto", "en", None)
    )
    return {
        "user_id": user_id,
        "revision": row.get("revision") if row is not None else None,
        "draft": draft.to_dict(),
        "task_id": row.get("task_id") if row is not None else None,
        "cancellation_requested": row is not None
        and row.get("cancellation_requested_at_ms") is not None,
        "outcome": row.get("outcome") if row is not None else None,
        "output": row.get("output") if row is not None else None,
        "source_limit_bytes": MAX_SOURCE_BYTES,
        "language_codes": list(get_translation_language_codes()),
    }


async def _read_workspace(connection: aiosqlite.Connection, user_id: int) -> JSONDict:
    require_translation_account_policy(*await read_human_account_policy(connection, user_id))
    return _snapshot(user_id, await query_one_to_dict(connection, _WORKSPACE_SQL, (user_id,)))


def _save_workspace(
    connection: sqlite3.Connection,
    user_id: int,
    expected_revision: str | None,
    draft: TranslationWorkspaceDraft,
) -> JSONDict:
    require_translation_account_access(connection, user_id)
    draft.validate_languages()
    current = _snapshot(
        user_id, sync_fetch_one_as_dict(connection.execute(_WORKSPACE_SQL, (user_id,)))
    )
    draft_values = draft.to_dict()
    same_draft = current["draft"] == draft_values
    matches_revision = current["revision"] == expected_revision
    active_task = current["task_id"] is not None
    if same_draft and (not matches_revision or active_task):
        return current
    if not matches_revision:
        raise workspace_conflict()
    if active_task:
        raise workspace_conflict(busy=True)
    current_draft = current["draft"]
    preserve_result = same_draft or (
        current["outcome"] == "complete"
        and is_json_dict(current_draft)
        and current_draft == {**draft_values, "model": current_draft["model"]}
    )
    connection.execute(
        """INSERT INTO webui_translation_workspaces (user_id, revision, draft)
           VALUES (?, ?, ?)
           ON CONFLICT(user_id) DO UPDATE SET revision = excluded.revision,
               draft = excluded.draft,
               outcome = CASE WHEN ? THEN outcome END,
               output = CASE WHEN ? THEN output END""",
        (
            user_id,
            uuid4().hex,
            serialize_json_compact_stable_strict(draft_values, ensure_ascii=False),
            preserve_result,
            preserve_result,
        ),
    )
    return _snapshot(
        user_id, sync_fetch_one_as_dict(connection.execute(_WORKSPACE_SQL, (user_id,)))
    )


def claim_translation_workspace(
    connection: sqlite3.Connection, user_id: int, task_id: str, claim: TranslationWorkspaceClaim
) -> None:
    current = _snapshot(
        user_id, sync_fetch_one_as_dict(connection.execute(_WORKSPACE_SQL, (user_id,)))
    )
    claim.draft.validate_languages()
    if current["revision"] != claim.revision or current["draft"] != claim.draft.to_dict():
        raise workspace_conflict()
    if current["task_id"] is not None:
        raise workspace_conflict(busy=True)
    connection.execute(
        """UPDATE webui_translation_workspaces
           SET revision = ?, task_id = ?, outcome = NULL, output = NULL WHERE user_id = ?""",
        (uuid4().hex, task_id, user_id),
    )


def settle_translation_workspace(
    connection: sqlite3.Connection,
    user_id: int,
    task_id: str,
    status: TaskStatus,
    result: JSONDict | None,
) -> None:
    if (
        connection.execute(
            "SELECT 1 FROM webui_translation_workspaces WHERE user_id = ? AND task_id = ?",
            (user_id, task_id),
        ).fetchone()
        is None
    ):
        return
    output = None
    if status is TaskStatus.COMPLETED:
        items = result.get("items") if result is not None else None
        item = items[0] if isinstance(items, list) and len(items) == 1 else None
        if not is_json_dict(item) or item.get("id") != WORKSPACE_ITEM_ID:
            raise StateError("Completed translation workspace has no matching result item.")
        output = item.get("translated_text")
        if not isinstance(output, str):
            raise StateError("Completed translation workspace has no translated text.")
        outcome = "complete"
    elif status is TaskStatus.CANCELLED:
        outcome = "cancelled"
    else:
        outcome = (
            "partial" if result is not None and result.get("outcome") == "partial" else "failed"
        )
    connection.execute(
        """UPDATE webui_translation_workspaces
           SET revision = ?, task_id = NULL, outcome = ?, output = ?
           WHERE user_id = ? AND task_id = ?""",
        (uuid4().hex, outcome, output, user_id, task_id),
    )


async def read_translation_workspace(
    self: DatabaseTaskAdmissionOwnerProtocol, user_id: int
) -> JSONDict:
    return await self.core.reader.execute_read(
        run_read_transaction, partial(_read_workspace, user_id=user_id)
    )


async def save_translation_workspace(
    self: DatabaseTaskAdmissionOwnerProtocol,
    user_id: int,
    expected_revision: str | None,
    draft: TranslationWorkspaceDraft,
) -> JSONDict:
    return await self.core.writer.queue_write_operation(
        _save_workspace, user_id, expected_revision, draft
    )
