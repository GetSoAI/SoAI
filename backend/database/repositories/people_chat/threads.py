"""SoAI - People thread membership and private catalog writes [backend/database/repositories/people_chat/threads.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.conversations.conversation_identifier import parse_conversation_identifier
from core.errors.exceptions import ConflictError, ValidationError
from core.notifications.notification_source_visibility import (
    PEOPLE_NOTIFICATION_SOURCE,
    PEOPLE_ROUTE_PREFIX,
)
from core.people_chat.queries import MemberRemoval
from core.runtime.boot_id import get_boot_id
from core.users.user_id import require_strict_user_id
from database.core.query_execution import (
    sync_fetch_all_as_dicts,
    sync_fetch_all_first_column,
    sync_fetch_one_as_dict,
)
from database.core.sqlite_numbers import (
    coerce_required_int_from_sqlite_row,
    coerce_required_nonempty_str_from_sqlite_row,
)
from database.repositories.event_outbox.library_changes import sync_enqueue_library_changed
from database.repositories.people_chat.access import authorize_write, unavailable
from database.repositories.people_chat.cleanup import REVOKE_UPLOAD_SQL
from database.repositories.people_chat.drafts import STAGED_IDS_SQL, replace_draft

if TYPE_CHECKING:
    from core.people_chat.identity import PeopleSession
    from core.people_chat.queries import MemberSettings
    from core.types.json import JSONDict

UNREAD_SQL = """EXISTS (SELECT 1 FROM people_messages incoming
    WHERE incoming.thread_id = member.thread_id AND incoming.author_id = peer.user_id
      AND incoming.position > member.read_position AND incoming.deleted_at_ms IS NULL)"""

MEMBERSHIP_SQL = """FROM people_members member
    JOIN people_threads thread ON thread.id = member.thread_id
    JOIN people_members peer ON peer.thread_id = member.thread_id AND peer.user_id != member.user_id
    LEFT JOIN webui_users account ON account.id = peer.user_id AND account.account_type = 'human'
    WHERE member.user_id = ? AND member.list_order > 0"""


@dataclass(frozen=True, slots=True)
class Membership:
    thread_id: str
    viewer_id: int
    peer_id: int
    writable: bool
    notify_peer: bool
    tail: int
    cleared_through: int

    def require_writable(self) -> None:
        if not self.writable:
            raise unavailable()


def require_runtime(boot_id: str) -> None:
    if boot_id != get_boot_id():
        raise ConflictError("Refresh the conversation before making changes.")


def membership(
    connection: sqlite3.Connection, session: PeopleSession, thread_id: str
) -> Membership:
    access = authorize_write(connection, session)
    if parse_conversation_identifier(thread_id) != thread_id:
        raise unavailable()
    row = sync_fetch_one_as_dict(
        connection.execute(
            f"""SELECT peer.user_id, account.is_admin, thread.tail, member.cleared_through {MEMBERSHIP_SQL}
            AND member.thread_id = ?""",
            (access.viewer_id, thread_id),
        )
    )
    if row is None:
        raise unavailable()
    role = row["is_admin"]
    return Membership(
        thread_id,
        access.viewer_id,
        coerce_required_int_from_sqlite_row(row, "user_id"),
        role in access.eligible_roles,
        role in access.notification_roles,
        coerce_required_int_from_sqlite_row(row, "tail"),
        coerce_required_int_from_sqlite_row(row, "cleared_through"),
    )


def advance_catalog(connection: sqlite3.Connection, user_id: int) -> int:
    sync_enqueue_library_changed(connection, user_id, "PeopleChatChangedEvent")
    row = sync_fetch_one_as_dict(
        connection.execute(
            """INSERT INTO people_catalogs(user_id, revision) VALUES (?, 1)
           ON CONFLICT(user_id) DO UPDATE SET revision = revision + 1 RETURNING revision""",
            (user_id,),
        )
    )
    if row is None:
        raise unavailable()
    return coerce_required_int_from_sqlite_row(row, "revision")


def open_thread(
    connection: sqlite3.Connection, session: PeopleSession, peer_id: int, boot_id: str
) -> str:
    access = authorize_write(connection, session)
    require_runtime(boot_id)
    viewer_id = access.viewer_id
    if require_strict_user_id(peer_id) == viewer_id:
        raise unavailable()
    peer = sync_fetch_one_as_dict(
        connection.execute(
            "SELECT is_admin FROM webui_users WHERE id = ? AND account_type = 'human'", (peer_id,)
        )
    )
    if peer is None or peer["is_admin"] not in access.eligible_roles:
        raise unavailable()
    first, second = sorted((viewer_id, peer_id))
    row = sync_fetch_one_as_dict(
        connection.execute(
            """SELECT thread.id, member.list_order FROM people_threads thread
           JOIN people_members member ON member.thread_id = thread.id AND member.user_id = ?
           WHERE thread.first_id = ? AND thread.second_id = ?""",
            (viewer_id, first, second),
        )
    )
    if row is None:
        thread_id = f"conv_{uuid.uuid4().hex}"
        connection.execute(
            "INSERT INTO people_threads(id, first_id, second_id) VALUES (?, ?, ?)",
            (thread_id, first, second),
        )
        connection.executemany(
            "INSERT INTO people_members(thread_id, first_id, second_id, user_id) VALUES (?, ?, ?, ?)",
            [(thread_id, first, second, user_id) for user_id in (first, second)],
        )
    else:
        thread_id = coerce_required_nonempty_str_from_sqlite_row(row, "id")
        if row["list_order"]:
            return thread_id
    connection.execute(
        "UPDATE people_members SET list_order = ? WHERE thread_id = ? AND user_id = ?",
        (advance_catalog(connection, viewer_id), thread_id, viewer_id),
    )
    return thread_id


def mark_read(
    connection: sqlite3.Connection,
    session: PeopleSession,
    thread_id: str,
    boot_id: str,
    position: int,
) -> JSONDict:
    member = membership(connection, session, thread_id)
    require_runtime(boot_id)
    if not member.cleared_through < position <= member.tail:
        raise ValidationError("Invalid message position.")
    changed = connection.execute(
        """UPDATE people_members SET read_position = ? WHERE thread_id = ? AND user_id = ?
           AND read_position < ?""",
        (position, thread_id, member.viewer_id, position),
    )
    if changed.rowcount:
        advance_catalog(connection, member.viewer_id)
    row = sync_fetch_one_as_dict(
        connection.execute(
            f"SELECT member.read_position, {UNREAD_SQL} AS unread {MEMBERSHIP_SQL} AND member.thread_id = ?",
            (member.viewer_id, thread_id),
        )
    )
    if row is None:
        raise unavailable()
    return {
        "read_position": coerce_required_int_from_sqlite_row(row, "read_position"),
        "unread": bool(row["unread"]),
    }


def _clear_membership(
    connection: sqlite3.Connection,
    keys: tuple[str, int],
    tail: int,
    revision: int,
    draft_revision: int,
) -> None:
    changed = connection.execute(
        """UPDATE people_members SET list_order=0, archived=0, title=NULL, color=NULL, favorite=0,
           cleared_through=?, read_position=?, archive_revision=archive_revision+1
           WHERE thread_id=? AND user_id=? AND archive_revision=?""",
        (tail, tail, *keys, revision),
    )
    if not changed.rowcount:
        raise ConflictError("The conversation state changed.")
    replace_draft(connection, keys, draft_revision, "", ())
    connection.execute(
        f"{REVOKE_UPLOAD_SQL} WHERE thread_id=? AND user_id=? AND state='ready'", keys
    )


def _clear_notifications(
    connection: sqlite3.Connection, user_id: int, thread_id: str | None
) -> None:
    link = None if thread_id is None else f"{PEOPLE_ROUTE_PREFIX}{thread_id}"
    removed = connection.execute(
        """DELETE FROM webui_notifications WHERE user_id=? AND source=?
           AND (? IS NULL OR json_extract(link_json,'$.value')=?)""",
        (user_id, PEOPLE_NOTIFICATION_SOURCE, link, link),
    )
    if removed.rowcount:
        sync_enqueue_library_changed(connection, user_id, "NotificationsClearedEvent")


def clear_all_memberships(connection: sqlite3.Connection, user_id: int) -> list[str]:
    rows = sync_fetch_all_as_dicts(
        connection.execute(
            """SELECT member.thread_id, thread.tail, member.archive_revision,
                      COALESCE(draft.revision,0) AS draft_revision
               FROM people_members member JOIN people_threads thread ON thread.id=member.thread_id
               LEFT JOIN people_drafts draft USING(thread_id,user_id)
               WHERE member.user_id=? AND member.list_order>0""",
            (user_id,),
        )
    )
    cleared: list[str] = []
    for row in rows:
        thread_id = coerce_required_nonempty_str_from_sqlite_row(row, "thread_id")
        _clear_membership(
            connection,
            (thread_id, user_id),
            coerce_required_int_from_sqlite_row(row, "tail"),
            coerce_required_int_from_sqlite_row(row, "archive_revision"),
            coerce_required_int_from_sqlite_row(row, "draft_revision"),
        )
        cleared.append(thread_id)
    if cleared:
        _clear_notifications(connection, user_id, None)
        advance_catalog(connection, user_id)
    return cleared


def update_member(
    connection: sqlite3.Connection,
    session: PeopleSession,
    thread_id: str,
    boot_id: str,
    revision: int,
    settings: MemberSettings | MemberRemoval,
) -> int:
    member = membership(connection, session, thread_id)
    require_runtime(boot_id)
    keys = (thread_id, member.viewer_id)
    if isinstance(settings, MemberRemoval):
        staged = sync_fetch_all_first_column(connection.execute(STAGED_IDS_SQL, keys))
        if tuple(staged) != settings.staged_ids:
            raise ConflictError("Staged attachments have changed.")
        _clear_membership(connection, keys, member.tail, revision, settings.draft_revision)
        _clear_notifications(connection, member.viewer_id, thread_id)
    else:
        changed = connection.execute(
            """UPDATE people_members SET archived=?, title=?, color=?, favorite=?, archive_revision=archive_revision+1
               WHERE thread_id=? AND user_id=? AND archive_revision=?""",
            (settings.archived, settings.title, settings.color, settings.favorite, *keys, revision),
        )

        if not changed.rowcount:
            raise ConflictError("The conversation state changed.")
    advance_catalog(connection, member.viewer_id)
    return revision + 1


__all__ = (
    "UNREAD_SQL",
    "MEMBERSHIP_SQL",
    "Membership",
    "require_runtime",
    "membership",
    "advance_catalog",
    "open_thread",
    "mark_read",
    "update_member",
    "clear_all_memberships",
)
