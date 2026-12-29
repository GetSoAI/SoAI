"""SoAI - Conversation draft read queries [backend/database/repositories/users/conversation_draft_queries.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

import aiosqlite

from core.attachments.attachment_content_parts import content_part_from_file_attachment
from core.conversations.conversation_draft_state import ConversationDraftState
from core.errors.exceptions import StateError
from database.core.query_execution import (
    query_one_to_dict,
    query_to_dicts,
    sync_fetch_all_as_dicts,
    sync_fetch_one_as_dict,
)
from database.core.sqlite_row_scalars import require_sqlite_row_int
from database.repositories.users.conversation_attachment_rows import (
    format_attachment_row,
)
from database.repositories.users.conversation_draft_attachment_content import (
    is_restorable_draft_file,
)
from database.repositories.users.conversation_draft_row_mapping import (
    format_conversation_draft_row,
    parse_conversation_draft_attachment_json,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue
    from database.core.sqlite_values import SQLiteRowDict

__all__ = (
    "async_query_conversation_draft_state",
    "query_conversation_draft_state",
)


_DRAFT_ROW_SQL = """
    SELECT * FROM webui_conversation_drafts WHERE conv_id = ? AND user_id = ?
"""
_DRAFT_FILES_SQL = """
    SELECT a.*
    FROM json_each(?) AS entry
    JOIN webui_conversation_attachments AS a
      ON a.id = json_extract(entry.value, '$.attachment_id')
     AND a.conv_id = ? AND a.user_id = ?
    WHERE json_extract(entry.value, '$.type') = 'soai_file'
"""


def _draft_content(
    row: SQLiteRowDict | None,
) -> tuple[int, SQLiteRowDict | None, str | None]:
    if row is None:
        return 0, None, None
    revision = require_sqlite_row_int(
        row, "revision", label="Conversation draft revision", minimum=1
    )
    is_deleted = require_sqlite_row_int(
        row, "is_deleted", label="Conversation draft deletion state", minimum=0
    )
    if is_deleted == 1:
        return revision, None, None
    if is_deleted != 0:
        raise StateError("Conversation draft deletion state is invalid.")
    content = row.get("attachment_content_json")
    if not isinstance(content, str):
        raise StateError("Conversation draft attachment_content_json is invalid.")
    return revision, row, content


def _has_file_entries(entries: list[JSONValue]) -> bool:
    return any(isinstance(entry, dict) and entry.get("type") == "soai_file" for entry in entries)


def _hydrate_draft(
    row: SQLiteRowDict,
    revision: int,
    entries: list[JSONValue],
    rows: list[SQLiteRowDict],
) -> ConversationDraftState:
    available = {
        attachment_id: attachment
        for raw in rows
        if (attachment := format_attachment_row(raw)) is not None
        and is_restorable_draft_file(attachment)
        and isinstance(attachment_id := attachment.get("attachment_id"), str)
    }
    hydrated: list[JSONValue] = []
    attachments: list[JSONDict] = []
    dropped = 0
    for entry in entries:
        if not isinstance(entry, dict):
            raise StateError("Validated draft entry is not an object.")
        if entry.get("type") == "soai_path_record":
            hydrated.append(dict(entry))
            continue
        if entry.get("type") != "soai_file":
            raise StateError("Validated draft entry type is unsupported.")
        attachment_id = entry.get("attachment_id")
        attachment = available.get(attachment_id) if isinstance(attachment_id, str) else None
        if attachment is None:
            dropped += 1
            continue
        hydrated.append(content_part_from_file_attachment(attachment))
        attachments.append(attachment)
    return ConversationDraftState(
        draft=format_conversation_draft_row(
            row,
            attachment_content=hydrated,
            attachments=attachments,
            dropped_attachment_count=dropped,
        ),
        revision=revision,
    )


def query_conversation_draft_state(
    conn: sqlite3.Connection,
    conv_id: str,
    user_id: int,
) -> ConversationDraftState:
    revision, row, content = _draft_content(
        sync_fetch_one_as_dict(conn.execute(_DRAFT_ROW_SQL, (conv_id, user_id)))
    )
    if row is None or content is None:
        return ConversationDraftState(draft=None, revision=revision)
    entries = parse_conversation_draft_attachment_json(content)
    rows = (
        sync_fetch_all_as_dicts(conn.execute(_DRAFT_FILES_SQL, (content, conv_id, user_id)))
        if _has_file_entries(entries)
        else []
    )
    return _hydrate_draft(row, revision, entries, rows)


async def async_query_conversation_draft_state(
    database: aiosqlite.Connection,
    conv_id: str,
    user_id: int,
) -> ConversationDraftState:
    revision, row, content = _draft_content(
        await query_one_to_dict(database, _DRAFT_ROW_SQL, (conv_id, user_id))
    )
    if row is None or content is None:
        return ConversationDraftState(draft=None, revision=revision)
    entries = parse_conversation_draft_attachment_json(content)
    rows = (
        await query_to_dicts(database, _DRAFT_FILES_SQL, (content, conv_id, user_id))
        if _has_file_entries(entries)
        else []
    )
    return _hydrate_draft(row, revision, entries, rows)
