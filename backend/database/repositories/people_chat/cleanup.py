"""SoAI - Bounded People retention and grant revocation [backend/database/repositories/people_chat/cleanup.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from core.serialization.json import serialize_json_compact_stable_strict
from core.timing.epoch import epoch_ms
from database.core.query_execution import (
    sync_fetch_all_as_dicts,
    sync_fetch_all_first_column,
    sync_fetch_one_scalar,
)
from database.core.sqlite_numbers import (
    coerce_required_int_from_sqlite_row,
    coerce_required_nonempty_str_from_sqlite_row,
)

REVOKE_UPLOAD_SQL = (
    "UPDATE people_uploads SET state='revoked',display_name=NULL,size_bytes=NULL,digest=NULL"
)
_BATCH = 64


@dataclass(frozen=True, slots=True)
class ExpiredStaging:
    user_id: int
    observed: int


def expire_staged(connection: sqlite3.Connection, user_id: int, observed: int) -> set[str]:
    expired = sync_fetch_all_first_column(
        connection.execute(
            f"""{REVOKE_UPLOAD_SQL} WHERE user_id=? AND state='ready' AND expires_at_ms<=?
        RETURNING attachment_id""",
            (user_id, observed),
        )
    )
    return {str(key) for key in expired}


def _reclaim_cleared(connection: sqlite3.Connection, thread_id: str, cutoff: int) -> None:
    positions = sync_fetch_all_first_column(
        connection.execute(
            """UPDATE people_messages SET body='', deleted_at_ms=?
               WHERE thread_id=? AND position IN (
                   SELECT position FROM people_messages
                   WHERE thread_id=? AND deleted_at_ms IS NULL AND position<=?
                     AND author_id IN (SELECT user_id FROM people_members WHERE thread_id=?)
                   LIMIT ?
               ) RETURNING position""",
            (epoch_ms(), thread_id, thread_id, cutoff, thread_id, _BATCH),
        )
    )
    if positions:
        connection.executemany(
            f"{REVOKE_UPLOAD_SQL} WHERE thread_id=? AND position=? AND state='claimed'",
            [(thread_id, position) for position in positions],
        )


def reclaim_threads(connection: sqlite3.Connection, after: str) -> str:
    rows = sync_fetch_all_as_dicts(
        connection.execute(
            """
        SELECT thread.id,thread.first_id,thread.second_id,first.id AS first_live,second.id AS second_live,
          min(CASE WHEN first.id IS NULL THEN thread.tail ELSE sender.cleared_through END,
              CASE WHEN second.id IS NULL THEN thread.tail ELSE recipient.cleared_through END) AS cutoff
        FROM people_threads thread
        JOIN people_members sender ON sender.thread_id=thread.id AND sender.user_id=thread.first_id
        JOIN people_members recipient ON recipient.thread_id=thread.id AND recipient.user_id=thread.second_id
        LEFT JOIN webui_users first ON thread.first_id=first.id
        LEFT JOIN webui_users second ON thread.second_id=second.id
        WHERE thread.id>? ORDER BY thread.id LIMIT ?""",
            (after, _BATCH),
        )
    )
    for row in rows:
        thread = coerce_required_nonempty_str_from_sqlite_row(row, "id")
        for participant in ("first", "second"):
            if row[f"{participant}_live"] is None:
                deleted = coerce_required_int_from_sqlite_row(row, f"{participant}_id")
                connection.execute("DELETE FROM people_catalogs WHERE user_id=?", (deleted,))
                connection.execute(
                    "DELETE FROM people_drafts WHERE thread_id=? AND user_id=?", (thread, deleted)
                )
                connection.execute(
                    f"""{REVOKE_UPLOAD_SQL}
                WHERE attachment_id IN (SELECT attachment_id FROM people_uploads
                WHERE user_id=? AND thread_id=? AND state='ready' LIMIT ?)""",
                    (deleted, thread, _BATCH),
                )
        if row["first_live"] is None and row["second_live"] is None:
            connection.execute(
                """DELETE FROM people_uploads WHERE attachment_id IN
                (SELECT attachment_id FROM people_uploads WHERE thread_id=? LIMIT ?)""",
                (thread, _BATCH),
            )
            if not sync_fetch_one_scalar(
                connection.execute(
                    "SELECT 1 FROM people_uploads WHERE thread_id=? LIMIT 1", (thread,)
                )
            ):
                connection.execute(
                    """DELETE FROM people_messages WHERE thread_id=? AND position IN
                    (SELECT position FROM people_messages WHERE thread_id=? LIMIT ?)""",
                    (thread, thread, _BATCH),
                )
                connection.execute(
                    """DELETE FROM people_threads WHERE id=? AND NOT EXISTS
                    (SELECT 1 FROM people_messages WHERE thread_id=?)""",
                    (thread, thread),
                )
        elif cutoff := coerce_required_int_from_sqlite_row(row, "cutoff"):
            _reclaim_cleared(connection, thread, cutoff)
    return (
        coerce_required_nonempty_str_from_sqlite_row(rows[-1], "id") if len(rows) == _BATCH else ""
    )


def cleanup_batch(connection: sqlite3.Connection, after: tuple[int, str]) -> list[tuple[int, str]]:
    rows = sync_fetch_all_as_dicts(
        connection.execute(
            """
        SELECT expires_at_ms,attachment_id FROM people_uploads
        WHERE state='ready' AND (expires_at_ms,attachment_id)>(?,?) AND expires_at_ms<=?
        UNION ALL SELECT expires_at_ms,attachment_id FROM people_uploads
        WHERE state='revoked' AND (expires_at_ms,attachment_id)>(?,?)
        ORDER BY expires_at_ms,attachment_id LIMIT ?""",
            (*after, epoch_ms(), *after, _BATCH),
        )
    )
    if rows:
        connection.executemany(
            f"{REVOKE_UPLOAD_SQL} WHERE attachment_id=? AND state='ready'",
            [(row["attachment_id"],) for row in rows],
        )
    return [
        (
            coerce_required_int_from_sqlite_row(row, "expires_at_ms"),
            coerce_required_nonempty_str_from_sqlite_row(row, "attachment_id"),
        )
        for row in rows
    ]


def revoke_expired(connection: sqlite3.Connection, key: str) -> bool:
    connection.execute(
        f"""{REVOKE_UPLOAD_SQL}
        WHERE attachment_id=? AND storage_key=? AND state='ready' AND expires_at_ms<=?""",
        (key, key, epoch_ms()),
    )
    return not sync_fetch_one_scalar(
        connection.execute(
            "SELECT 1 FROM people_uploads WHERE storage_key=? AND state!='revoked'", (key,)
        )
    )


def confirm_unlinked(connection: sqlite3.Connection, key: str) -> None:
    connection.execute(
        """UPDATE people_uploads SET state='purged',storage_key=NULL
        WHERE attachment_id=? AND storage_key=? AND state='revoked'""",
        (key, key),
    )


def orphan_candidates(connection: sqlite3.Connection, names: list[str]) -> list[str]:
    rows = sync_fetch_all_as_dicts(
        connection.execute(
            """
        SELECT value AS key FROM json_each(?) WHERE NOT EXISTS
        (SELECT 1 FROM people_uploads WHERE storage_key=value)""",
            (serialize_json_compact_stable_strict([*names]),),
        )
    )
    return [coerce_required_nonempty_str_from_sqlite_row(row, "key") for row in rows]


__all__ = (
    "REVOKE_UPLOAD_SQL",
    "ExpiredStaging",
    "expire_staged",
    "reclaim_threads",
    "cleanup_batch",
    "revoke_expired",
    "confirm_unlinked",
    "orphan_candidates",
)
