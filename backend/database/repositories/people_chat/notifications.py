"""SoAI - People unread episodes and focused sessions [backend/database/repositories/people_chat/notifications.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from threading import Lock
from time import monotonic
from typing import TYPE_CHECKING

from core.notifications.notification_contracts import (
    NotificationLinkType,
    NotificationTemplateId,
    NotificationType,
)
from core.notifications.notification_link_validation import validate_notification_link
from core.notifications.notification_record_models import NotificationRecord
from core.notifications.notification_source_visibility import (
    PEOPLE_NOTIFICATION_PREFIX,
    PEOPLE_NOTIFICATION_SOURCE,
    PEOPLE_ROUTE_PREFIX,
)
from core.notifications.notification_text_models import notification_text_from_template
from database.core.query_execution import sync_fetch_one_scalar
from database.repositories.people_chat.threads import MEMBERSHIP_SQL, UNREAD_SQL
from database.repositories.users.notifications_sync_creation import sync_create_notification_record
from database.repositories.users.webui_session_queries import ACTIVE_SESSION_SQL

if TYPE_CHECKING:
    from core.people_chat.identity import PeopleSession
    from database.repositories.people_chat.threads import Membership


class PeoplePresence:
    def __init__(self) -> None:
        self._lock = Lock()
        self._viewers: dict[int, dict[str, tuple[PeopleSession, str, float]]] = {}

    def focus(self, session: PeopleSession, connection_id: str, thread_id: str | None) -> None:
        with self._lock:
            if thread_id is not None:
                if session.user_id not in self._viewers:
                    self._viewers[session.user_id] = {}
                self._viewers[session.user_id][connection_id] = (
                    session,
                    thread_id,
                    monotonic() + 45,
                )
            elif viewers := self._viewers.get(session.user_id):
                viewers.pop(connection_id, None)
                if not viewers:
                    del self._viewers[session.user_id]

    def should_notify(self, connection: sqlite3.Connection, member: Membership, now: int) -> bool:
        if not member.notify_peer:
            return False
        unread = sync_fetch_one_scalar(
            connection.execute(
                f"SELECT {UNREAD_SQL} {MEMBERSHIP_SQL} AND member.thread_id = ?",
                (member.peer_id, member.thread_id),
            )
        )
        if unread is None:
            return True
        if unread and sync_fetch_one_scalar(
            connection.execute(
                """SELECT 1 FROM webui_notifications notice
                JOIN people_messages message ON notice.id = ? || message.message_id
                JOIN people_members member ON member.thread_id = message.thread_id
                  AND member.user_id = notice.user_id
                WHERE notice.user_id = ? AND notice.source = ? AND message.thread_id = ?
                  AND message.position > member.read_position
                  AND message.deleted_at_ms IS NULL LIMIT 1""",
                (
                    PEOPLE_NOTIFICATION_PREFIX,
                    member.peer_id,
                    PEOPLE_NOTIFICATION_SOURCE,
                    member.thread_id,
                ),
            )
        ):
            return False
        with self._lock:
            sessions = {
                session
                for session, thread_id, expires in self._viewers.get(member.peer_id, {}).values()
                if thread_id == member.thread_id and expires > monotonic()
            }
        return not any(
            sync_fetch_one_scalar(
                connection.execute(
                    f"SELECT 1 FROM ({ACTIVE_SESSION_SQL})",
                    (session.jti, session.user_id, session.username, now),
                )
            )
            for session in sessions
        )


def notify_incoming_message(
    connection: sqlite3.Connection, member: Membership, message_id: str, now: int, limit: int
) -> None:
    notice = NotificationRecord(
        id=f"{PEOPLE_NOTIFICATION_PREFIX}{message_id}",
        user_id=member.peer_id,
        created_at_ms=now,
        type=NotificationType.INFO,
        title=notification_text_from_template(NotificationTemplateId.PEOPLE_TITLE),
        message=notification_text_from_template(NotificationTemplateId.PEOPLE_MESSAGE),
        source=PEOPLE_NOTIFICATION_SOURCE,
        link=validate_notification_link(
            NotificationLinkType.URL, f"{PEOPLE_ROUTE_PREFIX}{member.thread_id}"
        ),
    )
    sync_create_notification_record(connection, notice, limit)


__all__ = ("PeoplePresence", "notify_incoming_message")
