"""SoAI - People directory invalidation and viewer fences [backend/database/repositories/people_chat/realtime.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

import aiosqlite

from core.events.domain_event_payload import build_domain_event_payload
from core.people_chat.identity import PeopleSession
from core.runtime.boot_id import get_boot_id
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict
from database.core.query_execution import query_one_to_dict
from database.core.row_materialization import sqlite_row_dict_to_json_dict
from database.core.sqlite_numbers import coerce_required_int_from_sqlite_row
from database.repositories.event_outbox.sync_ops import sync_enqueue_domain_event_payload
from database.repositories.people_chat.access import authorize_read, unavailable


def advance_directory(connection: sqlite3.Connection) -> None:
    connection.execute("UPDATE people_directory SET revision = revision + 1 WHERE singleton = 1")
    sync_enqueue_domain_event_payload(
        connection,
        event_type="PeopleDirectoryChangedEvent",
        payload=build_domain_event_payload(fields={}),
        created_at_ms=epoch_ms(),
    )


async def viewer_fences(
    connection: aiosqlite.Connection, session: PeopleSession, thread_id: str | None
) -> JSONDict:
    access = await authorize_read(connection, session)
    catalog = await query_one_to_dict(
        connection, "SELECT revision FROM people_catalogs WHERE user_id = ?", (session.user_id,)
    )
    result: JSONDict = {
        "boot_id": get_boot_id(),
        "directory_revision": access.directory_revision,
        "catalog_revision": (
            coerce_required_int_from_sqlite_row(catalog, "revision") if catalog else 0
        ),
        "notifications": access.notifications,
        "thread": None,
    }
    if thread_id is not None:
        row = await query_one_to_dict(
            connection,
            """SELECT member.thread_id,thread.revision,member.read_position,member.archive_revision,
        COALESCE(draft.revision,0) AS draft_revision FROM people_members member
        JOIN people_threads thread ON thread.id = member.thread_id
        LEFT JOIN people_drafts draft ON draft.thread_id=member.thread_id AND draft.user_id=member.user_id
        WHERE member.thread_id=? AND member.user_id=? AND member.list_order>0""",
            (thread_id, session.user_id),
        )
        if row is None:
            raise unavailable()
        result["thread"] = sqlite_row_dict_to_json_dict(row)
    return result


__all__ = ("advance_directory", "viewer_fences")
