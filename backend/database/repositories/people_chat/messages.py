"""SoAI - People draft and transcript transactions [backend/database/repositories/people_chat/messages.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
import uuid
from typing import TYPE_CHECKING

from core.conversations.conversation_draft_content_validation import CHAT_COMPOSER_TEXT_MAX_LENGTH
from core.errors.exceptions import ConflictError, ValidationError
from core.mutations.identifiers import require_mutation_request_id
from core.mutations.identity_window import validate_mutation_identity_window
from core.people_chat.uploads import PEOPLE_FILE_LIMIT
from core.timing.epoch import epoch_ms
from database.core.query_execution import (
    sync_fetch_one_as_dict,
    sync_fetch_one_scalar,
)
from database.core.sqlite_numbers import (
    coerce_required_int_from_sqlite_row,
    coerce_required_nonempty_str_from_sqlite_row,
)
from database.repositories.event_outbox.library_changes import sync_enqueue_library_changed
from database.repositories.people_chat.access import unavailable
from database.repositories.people_chat.cleanup import REVOKE_UPLOAD_SQL, expire_staged
from database.repositories.people_chat.drafts import replace_draft
from database.repositories.people_chat.notifications import PeoplePresence, notify_incoming_message
from database.repositories.people_chat.threads import (
    advance_catalog,
    membership,
    require_runtime,
)

if TYPE_CHECKING:
    from core.people_chat.identity import PeopleSession
    from database.repositories.people_chat.threads import Membership


def _validate_text(body: str) -> None:
    if len(body) > CHAT_COMPOSER_TEXT_MAX_LENGTH or "\x00" in body:
        raise ValidationError("Invalid message text.")


def save_draft(
    connection: sqlite3.Connection,
    session: PeopleSession,
    thread_id: str,
    boot_id: str,
    revision: int,
    body: str,
    files: tuple[str, ...],
) -> int | None:
    member = membership(connection, session, thread_id)
    require_runtime(boot_id)
    if body or files:
        member.require_writable()
    _validate_text(body)
    if len(set(files)) != len(files) or len(files) > PEOPLE_FILE_LIMIT:
        raise ValidationError("Invalid attachment list.")
    if files and expire_staged(connection, member.viewer_id, epoch_ms()).intersection(files):
        return None
    updated = replace_draft(connection, (thread_id, member.viewer_id), revision, body, files)
    for ordinal, attachment_id in enumerate(files):
        changed = connection.execute(
            """INSERT INTO people_draft_files(thread_id, user_id, ordinal, attachment_id)
               SELECT thread_id, user_id, ?, attachment_id FROM people_uploads
               WHERE thread_id = ? AND user_id = ? AND attachment_id = ? AND state = 'ready'""",
            (
                ordinal,
                thread_id,
                member.viewer_id,
                attachment_id,
            ),
        )
        if not changed.rowcount:
            raise unavailable()
    sync_enqueue_library_changed(connection, member.viewer_id, "PeopleChatChangedEvent")
    return updated


def _next_revision(connection: sqlite3.Connection, thread_id: str, *, sending: bool) -> int:
    row = sync_fetch_one_as_dict(
        connection.execute(
            """UPDATE people_threads SET revision = revision + 1, tail = tail + ?
           WHERE id = ? RETURNING revision""",
            (int(sending), thread_id),
        )
    )
    if row is None:
        raise unavailable()
    return coerce_required_int_from_sqlite_row(row, "revision")


def _claim_files(connection: sqlite3.Connection, member: Membership, position: int) -> bool:
    keys = (member.thread_id, member.viewer_id)
    expected = sync_fetch_one_scalar(
        connection.execute(
            "SELECT COUNT(*) FROM people_draft_files WHERE thread_id = ? AND user_id = ?", keys
        )
    )
    if not expected:
        return False
    changed = connection.execute(
        """UPDATE people_uploads SET state = 'claimed', position = ?, ordinal = draft.ordinal
           FROM people_draft_files draft WHERE draft.thread_id = ? AND draft.user_id = ?
           AND draft.attachment_id = people_uploads.attachment_id AND state = 'ready'""",
        (position, *keys),
    )
    if changed.rowcount != expected:
        raise ConflictError("A draft attachment is no longer available.")
    return True


def send_message(
    connection: sqlite3.Connection,
    session: PeopleSession,
    thread_id: str,
    boot_id: str,
    request_id: str,
    draft_revision: int,
    presence: PeoplePresence,
    notification_limit: int,
) -> str | None:
    member = membership(connection, session, thread_id)
    receipt = sync_fetch_one_as_dict(
        connection.execute(
            "SELECT thread_id, draft_revision, message_id, position FROM people_messages WHERE author_id = ? AND request_id = ?",
            (member.viewer_id, require_mutation_request_id(request_id)),
        )
    )
    if receipt is not None:
        if receipt["thread_id"] != thread_id or receipt["draft_revision"] != draft_revision:
            raise ConflictError("The send identity is already in use.")
        if coerce_required_int_from_sqlite_row(receipt, "position") <= member.cleared_through:
            raise unavailable()
        return coerce_required_nonempty_str_from_sqlite_row(receipt, "message_id")
    require_runtime(boot_id)
    member.require_writable()
    now = epoch_ms()
    validate_mutation_identity_window(request_id, now)
    body = sync_fetch_one_scalar(
        connection.execute(
            "SELECT body FROM people_drafts WHERE thread_id = ? AND user_id = ? AND revision = ?",
            (thread_id, member.viewer_id, draft_revision),
        )
    )
    if not isinstance(body, str):
        raise ConflictError("The submitted draft has changed.")
    expire_staged(connection, member.viewer_id, now)
    if sync_fetch_one_scalar(
        connection.execute(
            """SELECT 1 FROM people_draft_files draft JOIN people_uploads upload
            ON upload.attachment_id=draft.attachment_id WHERE draft.thread_id=? AND draft.user_id=?
            AND upload.state!='ready' LIMIT 1""",
            (thread_id, member.viewer_id),
        )
    ):
        return None
    notify = presence.should_notify(connection, member, now)
    position = member.tail + 1
    revision = _next_revision(connection, thread_id, sending=True)
    message_id = uuid.uuid4().hex
    connection.execute(
        """INSERT INTO people_messages(thread_id, position, message_id, author_id, request_id,
           draft_revision, revision, body, created_at_ms) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            thread_id,
            position,
            message_id,
            member.viewer_id,
            request_id,
            draft_revision,
            revision,
            body,
            now,
        ),
    )
    if not _claim_files(connection, member, position) and not body.strip():
        raise ValidationError("Message is empty.")
    replace_draft(connection, (thread_id, member.viewer_id), draft_revision, "", ())
    for user_id in (member.viewer_id, member.peer_id):
        incoming = user_id == member.peer_id
        connection.execute(
            """UPDATE people_members SET list_order = ?, archived = CASE WHEN ? THEN 0 ELSE archived END,
               archive_revision = archive_revision + 1 WHERE thread_id = ? AND user_id = ?""",
            (advance_catalog(connection, user_id), incoming, thread_id, user_id),
        )
    if notify:
        notify_incoming_message(connection, member, message_id, now, notification_limit)
    return message_id


def delete_message(
    connection: sqlite3.Connection,
    session: PeopleSession,
    thread_id: str,
    boot_id: str,
    message_id: str,
    revision: int,
) -> int:
    member = membership(connection, session, thread_id)
    require_runtime(boot_id)
    member.require_writable()
    row = sync_fetch_one_as_dict(
        connection.execute(
            """SELECT position, revision, deleted_at_ms FROM people_messages
           WHERE thread_id = ? AND message_id = ? AND author_id = ? AND position > ?""",
            (thread_id, message_id, member.viewer_id, member.cleared_through),
        )
    )
    if row is None:
        raise unavailable()
    if row["revision"] != revision or row["deleted_at_ms"] is not None:
        raise ConflictError("The message has changed.")
    position = coerce_required_int_from_sqlite_row(row, "position")
    connection.execute(
        f"""{REVOKE_UPLOAD_SQL}
           WHERE thread_id = ? AND position = ? AND state = 'claimed'""",
        (thread_id, position),
    )
    updated = _next_revision(connection, thread_id, sending=False)
    connection.execute(
        """UPDATE people_messages SET body = '', revision = ?, deleted_at_ms = ?
           WHERE thread_id = ? AND position = ?""",
        (updated, epoch_ms(), thread_id, position),
    )
    for user_id in (member.viewer_id, member.peer_id):
        advance_catalog(connection, user_id)
    return updated


__all__ = ("save_draft", "send_message", "delete_message")
