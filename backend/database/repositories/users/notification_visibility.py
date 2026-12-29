"""SoAI - Snapshot-local private notification visibility [backend/database/repositories/users/notification_visibility.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

import aiosqlite

from core.errors.exceptions import SecurityError
from core.notifications.notification_source_visibility import (
    PEOPLE_NOTIFICATION_PREFIX,
    PEOPLE_ROUTE_PREFIX,
)
from core.people_chat.identity import PeopleSession
from core.serialization.json import serialize_json_compact_stable_strict
from database.core.query_execution import query_to_dicts
from database.core.sqlite_numbers import coerce_required_nonempty_str_from_sqlite_row
from database.repositories.people_chat.access import authorize_read, authorize_write

_HIDE_PEOPLE = " AND source IS NOT ?"


def _message_membership() -> str:
    return f"""
    FROM people_messages message JOIN people_members member ON member.thread_id=message.thread_id
    WHERE member.user_id=webui_notifications.user_id AND member.list_order>0
    AND message.message_id=substr(webui_notifications.id,{len(PEOPLE_NOTIFICATION_PREFIX)+1})
    AND message.position>member.cleared_through AND message.author_id!=member.user_id"""


def _visible_membership() -> str:
    return f""" AND (source IS NOT ? OR EXISTS (
    SELECT 1 {_message_membership()}
    AND json_extract(webui_notifications.link_json,'$.value')='{PEOPLE_ROUTE_PREFIX}'||member.thread_id))"""


async def visible_people_notifications(
    connection: aiosqlite.Connection, session: PeopleSession, identities: tuple[str, ...]
) -> dict[str, str]:
    if not (await authorize_read(connection, session)).notifications:
        return {}
    rows = await query_to_dicts(
        connection,
        f"""
        WITH webui_notifications(user_id,id) AS (SELECT ?, value FROM json_each(?))
        SELECT id, (SELECT member.thread_id {_message_membership()}) AS thread_id
        FROM webui_notifications""",
        (session.user_id, serialize_json_compact_stable_strict(list(identities))),
    )
    return {
        coerce_required_nonempty_str_from_sqlite_row(
            row, "id"
        ): coerce_required_nonempty_str_from_sqlite_row(row, "thread_id")
        for row in rows
        if row["thread_id"] is not None
    }


def notification_write_filter(
    connection: sqlite3.Connection, user_id: int, session: PeopleSession | None
) -> str:
    if session and session.user_id == user_id:
        try:
            if authorize_write(connection, session).notifications:
                return _visible_membership()
        except SecurityError:
            return _HIDE_PEOPLE
    return _HIDE_PEOPLE


async def notification_read_filter(
    connection: aiosqlite.Connection, user_id: int, session: PeopleSession | None
) -> str:
    if session and session.user_id == user_id:
        try:
            if (await authorize_read(connection, session)).notifications:
                return _visible_membership()
        except SecurityError:
            return _HIDE_PEOPLE
    return _HIDE_PEOPLE


__all__ = ("visible_people_notifications", "notification_write_filter", "notification_read_filter")
