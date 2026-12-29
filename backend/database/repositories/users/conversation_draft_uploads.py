"""SoAI - Transactional draft membership for accepted uploads [backend/database/repositories/users/conversation_draft_uploads.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.attachments.attachment_constants import (
    COMPOSER_UPLOAD_DRAFT_CLIENT_ID,
    COMPOSER_UPLOAD_ORIGINS,
)
from core.attachments.attachment_content_parts import content_part_from_file_attachment
from core.serialization.json import serialize_json_compact_stable
from database.core.query_execution import sync_fetch_one_as_dict
from database.core.sqlite_row_scalars import require_sqlite_row_int
from database.repositories.users.conversation_attachment_file_lookup import (
    fetch_file_attachment_by_id,
)
from database.repositories.users.conversation_draft_row_mapping import (
    parse_conversation_draft_attachment_json,
)

if TYPE_CHECKING:
    import sqlite3

    from core.types.json import JSONDict, JSONValue

__all__ = ("register_composer_upload_in_draft", "preserve_composer_uploads")


def register_composer_upload_in_draft(
    conn: sqlite3.Connection, *, conv_id: str, user_id: int, attachment: JSONDict, at_ms: int
) -> int:
    entry = serialize_json_compact_stable(content_part_from_file_attachment(attachment))
    row = sync_fetch_one_as_dict(
        conn.execute(
            """
            INSERT INTO webui_conversation_drafts (
                conv_id, user_id, text, source_text, attachment_content_json, is_deleted,
                created_at_ms, updated_at_ms, client_id, client_sequence, revision
            ) VALUES (?, ?, '', '', json_array(json(?)), 0, ?, ?, ?, 0, 1)
            ON CONFLICT(conv_id, user_id) DO UPDATE SET
                attachment_content_json = json_insert(
                    CASE WHEN is_deleted = 1 THEN '[]' ELSE attachment_content_json END,
                    '$[#]', json(?)
                ),
                is_deleted = 0,
                updated_at_ms = max(updated_at_ms, excluded.updated_at_ms),
                client_id = excluded.client_id,
                client_sequence = excluded.client_sequence,
                revision = revision + 1
            RETURNING revision
            """,
            (conv_id, user_id, entry, at_ms, at_ms, COMPOSER_UPLOAD_DRAFT_CLIENT_ID, entry),
        )
    )
    return require_sqlite_row_int(
        row or {}, "revision", label="Composer upload draft revision", minimum=1
    )


def preserve_composer_uploads(
    conn: sqlite3.Connection,
    *,
    conv_id: str,
    user_id: int,
    entries: list[JSONValue],
    previous_json: str,
) -> list[JSONValue]:
    merged = list(entries)
    seen = {
        attachment_id
        for entry in entries
        if isinstance(entry, dict)
        and entry.get("type") == "soai_file"
        and isinstance(attachment_id := entry.get("attachment_id"), str)
    }
    for entry in parse_conversation_draft_attachment_json(previous_json):
        if not isinstance(entry, dict) or entry.get("type") != "soai_file":
            continue
        attachment_id = entry.get("attachment_id")
        if not isinstance(attachment_id, str) or attachment_id in seen:
            continue
        row = fetch_file_attachment_by_id(
            conn, conv_id=conv_id, user_id=user_id, attachment_id=attachment_id
        )
        if (
            row is None
            or row.get("state") != "staged"
            or row.get("conversation_input_id") is not None
        ):
            continue
        origin = row.get("upload_origin")
        if isinstance(origin, str) and origin in COMPOSER_UPLOAD_ORIGINS:
            merged.append(content_part_from_file_attachment(row))
            seen.add(attachment_id)
    return merged
