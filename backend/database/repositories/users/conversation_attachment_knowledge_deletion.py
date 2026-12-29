"""SoAI - Knowledge attachment deletion transactions [backend/database/repositories/users/conversation_attachment_knowledge_deletion.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from core.errors.exceptions import ConflictError
from database.core.query_execution import sync_fetch_one_as_dict
from database.repositories.users.conversation_attachment_rows import (
    format_knowledge_attachment_row,
)
from database.repositories.users.conversation_knowledge_extraction import KNOWLEDGE_SUMMARY_COLUMNS

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("sync_delete_knowledge_attachment_by_id",)


def sync_delete_knowledge_attachment_by_id(
    conn: sqlite3.Connection,
    conv_id: str,
    user_id: int,
    knowledge_attachment_id: str,
    expires_through_ms: int,
) -> JSONDict | None:
    row = sync_fetch_one_as_dict(
        conn.execute(
            f"""
            DELETE FROM webui_conversation_knowledge_attachments
            WHERE conv_id = ? AND user_id = ? AND id = ?
              AND state = 'unused' AND expires_at_ms <= ?
            RETURNING {KNOWLEDGE_SUMMARY_COLUMNS}
            """,
            (conv_id, user_id, knowledge_attachment_id, expires_through_ms),
        ),
    )
    if row is None:
        return None
    deleted = format_knowledge_attachment_row(row)
    if deleted is None:
        raise ConflictError("Knowledge attachment is no longer available.")
    return deleted
