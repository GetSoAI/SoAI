"""SoAI - Viewer-scoped People snapshots [backend/database/repositories/people_chat/queries.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import aiosqlite

from core.errors.exceptions import ConflictError, StateError
from core.people_chat.queries import PEOPLE_PAGE_SIZE
from core.runtime.boot_id import get_boot_id
from core.serialization.json import serialize_json_compact_stable_strict
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict, JSONValue
from database.core.query_execution import query_one_to_dict, query_to_dicts
from database.core.row_materialization import sqlite_row_dict_to_json_dict
from database.core.sqlite_numbers import coerce_required_int_from_sqlite_row
from database.repositories.people_chat.access import PeopleAccess, authorize_read, unavailable
from database.repositories.people_chat.cleanup import ExpiredStaging
from database.repositories.people_chat.drafts import STAGED_IDS_SQL
from database.repositories.people_chat.threads import MEMBERSHIP_SQL, UNREAD_SQL

if TYPE_CHECKING:
    from core.people_chat.identity import PeopleSession
    from core.people_chat.queries import CatalogCursor, MessageWindow
    from database.core.sqlite_values import SQLiteRowDict, SQLiteValue

_PAGE_BYTES = 1_048_576


def _thread_sql(*, detail: bool = False) -> str:
    avatar = (
        "json_extract(account.preferences, '$.chat.user_avatar') AS peer_avatar," if detail else ""
    )
    return f"""SELECT {avatar} member.thread_id, member.list_order, member.archived,
        member.archive_revision, member.read_position, member.cleared_through, member.title, member.color, member.favorite, peer.user_id AS peer_id,
        account.username, account.is_admin, thread.revision, thread.tail,
        {UNREAD_SQL} AS unread {MEMBERSHIP_SQL}"""


def _project_thread(access: PeopleAccess, row: SQLiteRowDict) -> JSONDict:
    result = sqlite_row_dict_to_json_dict(row)
    result["writable"] = result.pop("is_admin") in access.eligible_roles
    result["favorite"] = bool(result["favorite"])
    result["unread"] = bool(result["unread"])
    result["archived"] = bool(result["archived"])
    return result


async def query_catalog(
    connection: aiosqlite.Connection,
    session: PeopleSession,
    archived: bool,
    cursor: CatalogCursor | None,
) -> JSONDict:
    access = await authorize_read(connection, session)
    catalog = await query_one_to_dict(
        connection, "SELECT revision FROM people_catalogs WHERE user_id = ?", (session.user_id,)
    )
    revision = coerce_required_int_from_sqlite_row(catalog, "revision") if catalog else 0
    boot_id = get_boot_id()
    if cursor:
        scope = (session.user_id, boot_id, archived)
        versions = (revision, access.directory_revision)
        if (
            (cursor.viewer_id, cursor.boot_id, cursor.archived) != scope
            or (cursor.revision, cursor.directory_revision) != versions
            or not 1 <= cursor.before <= revision
        ):
            raise ConflictError("Restart the conversation list.")
    rows = await query_to_dicts(
        connection,
        f"""{_thread_sql()}
        AND member.archived = ? AND member.list_order <= ?
        ORDER BY member.list_order DESC, member.thread_id LIMIT ?""",
        (
            session.user_id,
            archived,
            cursor.before - 1 if cursor else revision,
            PEOPLE_PAGE_SIZE + 1,
        ),
    )
    more = len(rows) > PEOPLE_PAGE_SIZE
    if more:
        rows.pop()
    return {
        "boot_id": boot_id,
        "directory_revision": access.directory_revision,
        "revision": revision,
        "threads": [_project_thread(access, row) for row in rows],
        "before": coerce_required_int_from_sqlite_row(rows[-1], "list_order") if more else None,
    }


async def query_thread(
    connection: aiosqlite.Connection, session: PeopleSession, thread_id: str
) -> JSONDict:
    access = await authorize_read(connection, session)
    row = await query_one_to_dict(
        connection,
        f"{_thread_sql(detail=True)} AND member.thread_id = ?",
        (session.user_id, thread_id),
    )
    if row is None:
        raise unavailable()
    result = _project_thread(access, row)
    avatar = result["peer_avatar"]
    if (
        not result["writable"]
        or not isinstance(avatar, str)
        or len(avatar) > 131072
        or not re.fullmatch(r"data:image/png;base64,iVBORw0KGgo[A-Za-z0-9+/]+={0,2}", avatar)
    ):
        result["peer_avatar"] = None
    result.update(boot_id=get_boot_id(), directory_revision=access.directory_revision)
    return result


async def query_membership(
    connection: aiosqlite.Connection, session: PeopleSession, thread_id: str
) -> int:
    await authorize_read(connection, session)
    row = await query_one_to_dict(
        connection,
        f"SELECT member.cleared_through {MEMBERSHIP_SQL} AND member.thread_id=?",
        (session.user_id, thread_id),
    )
    if row is None:
        raise unavailable()
    return coerce_required_int_from_sqlite_row(row, "cleared_through")


async def query_draft(
    connection: aiosqlite.Connection, session: PeopleSession, thread_id: str
) -> JSONDict | ExpiredStaging:
    await query_membership(connection, session, thread_id)
    keys = (thread_id, session.user_id)
    draft = await query_one_to_dict(
        connection,
        "SELECT revision, body FROM people_drafts WHERE thread_id = ? AND user_id = ?",
        keys,
    )
    result: JSONDict = sqlite_row_dict_to_json_dict(draft) if draft else {"revision": 0, "body": ""}
    files = await query_to_dicts(
        connection,
        """SELECT draft.attachment_id, upload.display_name, upload.size_bytes, upload.expires_at_ms,
            upload.state = 'ready' AS available
            FROM people_draft_files draft JOIN people_uploads upload ON draft.attachment_id = upload.attachment_id
            WHERE draft.thread_id = ? AND draft.user_id = ? ORDER BY draft.ordinal""",
        keys,
    )
    staged = await query_to_dicts(connection, STAGED_IDS_SQL, keys)
    now = epoch_ms()
    if any(coerce_required_int_from_sqlite_row(row, "expires_at_ms") <= now for row in staged):
        return ExpiredStaging(session.user_id, now)
    result["staged_ids"] = [str(row["attachment_id"]) for row in staged]
    result["files"] = [sqlite_row_dict_to_json_dict(row) for row in files]
    result["boot_id"] = get_boot_id()
    return result


def _window_selection(
    window: MessageWindow, tail: int, revision: int, viewer_id: int
) -> tuple[str, tuple[SQLiteValue, ...], str]:
    if window.mode == "receipt":
        return "author_id = ? AND request_id = ?", (viewer_id, window.request_id), "position"
    if window.mode == "changes":
        if window.upper is None or window.upper > revision:
            raise ConflictError("Invalid transcript revision.")
        return "revision > ? AND revision <= ?", (window.anchor, window.upper), "revision"
    if window.anchor > tail:
        raise unavailable()
    if window.mode == "around":
        return "position >= ?", (window.anchor,), "position"
    if window.mode == "after":
        return "position > ?", (window.anchor,), "position"
    if window.mode == "before":
        return "position < ?", (window.anchor,), "position DESC"
    return "position > 0", (), "position DESC"


async def _message_files(
    connection: aiosqlite.Connection, thread_id: str, rows: list[SQLiteRowDict]
) -> dict[int, list[JSONValue]]:
    if not rows:
        return {}
    positions = tuple(coerce_required_int_from_sqlite_row(row, "position") for row in rows)
    placeholders = ",".join(["?"] * len(positions))
    files = await query_to_dicts(
        connection,
        f"""SELECT position, attachment_id, display_name, size_bytes FROM people_uploads
            WHERE thread_id = ? AND position IN ({placeholders}) AND state = 'claimed'
            ORDER BY position, ordinal""",
        (thread_id, *positions),
    )
    grouped: dict[int, list[JSONValue]] = {}
    for item in files:
        position = coerce_required_int_from_sqlite_row(item, "position")
        del item["position"]
        if position not in grouped:
            grouped[position] = []
        grouped[position].append(sqlite_row_dict_to_json_dict(item))
    return grouped


async def query_messages(
    connection: aiosqlite.Connection, session: PeopleSession, thread_id: str, window: MessageWindow
) -> JSONDict:
    thread = await query_thread(connection, session, thread_id)
    tail, revision = thread["tail"], thread["revision"]
    if not isinstance(tail, int) or not isinstance(revision, int):
        raise StateError("Invalid People transcript counters.")
    cutoff = thread["cleared_through"]
    if not isinstance(cutoff, int):
        raise StateError("Invalid private history cutoff.")
    if window.mode in ("before", "around", "after") and window.anchor < cutoff + int(
        window.mode != "after"
    ):
        raise unavailable()
    predicate, parameters, ordering = _window_selection(window, tail, revision, session.user_id)
    rows = await query_to_dicts(
        connection,
        f"""SELECT message_id, position, author_id, body, revision, created_at_ms, deleted_at_ms
            FROM people_messages WHERE thread_id = ? AND position > ? AND {predicate} ORDER BY {ordering} LIMIT ?""",
        (thread_id, cutoff, *parameters, PEOPLE_PAGE_SIZE + 1),
    )
    files = await _message_files(connection, thread_id, rows)
    messages: list[JSONValue] = []
    remaining = _PAGE_BYTES
    cursor = None
    for row in rows[:PEOPLE_PAGE_SIZE]:
        message = sqlite_row_dict_to_json_dict(row)
        position = coerce_required_int_from_sqlite_row(row, "position")
        message["files"] = files.get(position, [])
        remaining -= len(serialize_json_compact_stable_strict(message)) + 1
        if remaining < 0:
            if not messages:
                raise StateError("Message exceeds the page limit.")
            break
        messages.append(message)
        cursor = message["revision"] if window.mode == "changes" else position
    if ordering == "position DESC":
        messages.reverse()
    return {
        "thread": thread,
        "messages": messages,
        "cursor": cursor,
        "complete": len(messages) == len(rows),
    }


__all__ = ("query_catalog", "query_thread", "query_draft", "query_membership", "query_messages")
