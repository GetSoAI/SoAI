"""SoAI - WebSocket notification page projection [backend/features/api/routes/system/events/snapshots/notification_page.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.notifications.notification_record_models import NotificationsListResponse
from core.notifications.notification_transport import project_notification_record

if TYPE_CHECKING:
    from core.notifications.notification_record_models import NotificationsListRequest
    from core.people_chat.identity import PeopleSession
    from core.types.json import JSONDict
    from features.api.streaming.websocket import WebsocketConnection


async def notification_page(
    connection: WebsocketConnection,
    user_id: int,
    list_request: NotificationsListRequest,
    excluded_sources: frozenset[str],
    session: PeopleSession | None,
) -> JSONDict:
    database_notifications = connection.api_context.dependencies.database_notifications
    notifications_page = await database_notifications.list_notifications(
        user_id,
        limit=list_request.limit,
        before_created_at_ms=list_request.before_created_at_ms,
        before_id=list_request.before_id,
        unread_only=list_request.unread_only,
        excluded_sources=excluded_sources,
        people_session=session,
    )
    response = NotificationsListResponse(
        notifications=[
            project_notification_record(
                record, connection.websocket.query_params.get("notification_templates")
            )
            for record in notifications_page.notifications
        ],
        total_count=notifications_page.total_count,
        unread_count=notifications_page.unread_count,
        next_cursor=notifications_page.next_cursor,
    )
    return response.model_dump(mode="json")


__all__ = ("notification_page",)
