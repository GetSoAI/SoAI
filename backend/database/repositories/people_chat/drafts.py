"""SoAI - Private draft replacement and staging ownership [backend/database/repositories/people_chat/drafts.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.errors.exceptions import ConflictError
from database.core.query_execution import sync_fetch_all_as_dicts
from database.core.sqlite_numbers import coerce_required_nonempty_str_from_sqlite_row
from database.repositories.people_chat.cleanup import REVOKE_UPLOAD_SQL

STAGED_IDS_SQL = """SELECT attachment_id,expires_at_ms FROM people_uploads
    WHERE thread_id=? AND user_id=? AND state='ready' ORDER BY attachment_id"""


def revoke_staged_upload(
    connection: sqlite3.Connection, thread_id: str, user_id: int, attachment_id: str
) -> None:
    connection.execute(
        f"""{REVOKE_UPLOAD_SQL}
        WHERE thread_id=? AND user_id=? AND attachment_id=? AND state='ready'""",
        (thread_id, user_id, attachment_id),
    )


def replace_draft(
    connection: sqlite3.Connection,
    keys: tuple[str, int],
    revision: int,
    body: str,
    files: tuple[str, ...],
) -> int:
    if revision == 0:
        changed = connection.execute(
            """INSERT INTO people_drafts(thread_id, user_id, revision, body) VALUES (?, ?, 1, ?)
               ON CONFLICT(thread_id,user_id) DO NOTHING""",
            (*keys, body),
        )
    else:
        changed = connection.execute(
            """UPDATE people_drafts SET revision = revision + 1, body = ?
               WHERE thread_id = ? AND user_id = ? AND revision = ?""",
            (body, *keys, revision),
        )
    if not changed.rowcount:
        raise ConflictError("The saved draft has changed.")
    previous = sync_fetch_all_as_dicts(
        connection.execute(
            "DELETE FROM people_draft_files WHERE thread_id = ? AND user_id = ? RETURNING attachment_id",
            keys,
        )
    )
    for row in previous:
        attachment_id = coerce_required_nonempty_str_from_sqlite_row(row, "attachment_id")
        if attachment_id not in files:
            revoke_staged_upload(connection, *keys, attachment_id)
    return revision + 1


__all__ = ("STAGED_IDS_SQL", "replace_draft", "revoke_staged_upload")
