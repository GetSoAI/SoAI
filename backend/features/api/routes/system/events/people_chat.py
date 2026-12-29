"""SoAI - People WebSocket subscription, focus and delivery admission [backend/features/api/routes/system/events/people_chat.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from fastapi import WebSocket

from core.conversations.conversation_identifier import parse_conversation_identifier
from core.errors.exception_logging import log_exception
from core.errors.exceptions import NotFoundError, SecurityError, ValidationError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.events.types_chat_libraries import PeopleChatChangedEvent, PeopleDirectoryChangedEvent
from core.logging.trace import get_logger
from core.notifications.notification_record_models import NotificationsListRequest
from core.notifications.notification_source_visibility import (
    PEOPLE_NOTIFICATION_PREFIX,
    PEOPLE_NOTIFICATION_SOURCE,
    PEOPLE_ROUTE_PREFIX,
)
from core.notifications.notification_transport import notification_transport_exclusions
from core.people_chat.identity import InactivePeopleSession, PeopleSession
from core.state.access import AccessAction
from core.types.json import JSONDict, JSONValue
from core.users.user_id import require_strict_user_id
from features.api.routes.system.events.snapshots.error_events import (
    build_snapshot_failure,
    build_snapshot_permission_error,
)
from features.api.routes.system.events.snapshots.notification_page import notification_page
from features.api.routes.system.events.snapshots.payload_validation import (
    require_supported_snapshot_payload_keys,
)
from features.api.routes.system.events.websocket_session_validation import (
    validate_websocket_session,
)
from features.api.streaming.websocket import WebsocketConnection

LOGGER_NAME = "SoAI.features.api.people_chat"
OPERATION_DELIVERY = "people.delivery"
PEOPLE_RESOURCE = "chat.people"
PEOPLE_ACTIONS = frozenset({AccessAction.AUTH_COOKIE, AccessAction.PEOPLE_CHAT})


def socket_session(connection: WebsocketConnection) -> PeopleSession:
    username = connection.user.get("username")
    if not isinstance(username, str):
        raise SecurityError("Invalid browser session.")
    return PeopleSession(
        require_strict_user_id(connection.user.get("id")), username, connection.jti
    )


def clear_people_focus(connection: WebsocketConnection) -> None:
    if PEOPLE_RESOURCE in connection.resource_interests:
        connection.people_sequence += 1
        connection.api_context.dependencies.database_people_chat.focus(
            socket_session(connection), connection.people_connection_id, None
        )


async def snapshot_people(
    payload: JSONDict, connection: WebsocketConnection, websocket: WebSocket
) -> JSONValue:
    _ = websocket
    require_supported_snapshot_payload_keys(payload, allowed_keys={"thread_id", "focused"})
    thread_id = payload.get("thread_id")
    focused = payload.get("focused")
    if thread_id is not None and (
        not isinstance(thread_id, str) or parse_conversation_identifier(thread_id) != thread_id
    ):
        raise ValidationError("Invalid People conversation.")
    if "focused" in payload and (not isinstance(focused, bool) or (focused and not thread_id)):
        raise ValidationError("Invalid People focus.")
    if PEOPLE_RESOURCE not in connection.resource_interests:
        raise SecurityError("People subscription required.")
    session = socket_session(connection)
    repository = connection.api_context.dependencies.database_people_chat
    if focused is False:
        clear_people_focus(connection)
    elif focused:
        connection.people_sequence += 1
    sequence = connection.people_sequence
    result = await connection.authorization.resolve(lambda: repository.fences(session, thread_id))
    if (
        focused
        and sequence == connection.people_sequence
        and PEOPLE_RESOURCE in connection.resource_interests
    ):
        repository.focus(session, connection.people_connection_id, thread_id)
    return result


async def authorize_delivery(connection: WebsocketConnection, event: JSONDict) -> JSONDict | None:
    resource = event.get("resource")
    event_type = event.get("type")
    snapshot = event.get("snapshot_id")
    data = event.get("data")
    people_snapshot = resource == PEOPLE_RESOURCE and isinstance(data, dict)
    people_event = event_type in (
        PeopleChatChangedEvent.__name__,
        PeopleDirectoryChangedEvent.__name__,
    )
    query = (
        data.get("_people_query")
        if resource == "webui.notifications" and isinstance(data, dict)
        else None
    )
    identity = event.get("notification_id")
    identities = event.get("notification_ids")
    marked = (
        tuple(
            item
            for item in identities
            if isinstance(item, str) and item.startswith(PEOPLE_NOTIFICATION_PREFIX)
        )
        if isinstance(identities, list)
        else ()
    )
    private_id = (
        identity
        if isinstance(identity, str) and identity.startswith(PEOPLE_NOTIFICATION_PREFIX)
        else None
    )
    notice = (
        event.get("source") == PEOPLE_NOTIFICATION_SOURCE or private_id is not None or bool(marked)
    )
    if not (people_snapshot or people_event or query is not None or notice):
        return event
    try:
        if query is not None or notice:
            excluded = notification_transport_exclusions(
                granted_actions=connection.granted_actions,
                accepted_templates=connection.websocket.query_params.get("notification_templates"),
            )
            if PEOPLE_NOTIFICATION_SOURCE in excluded:
                if query is not None:
                    raise SecurityError("Private notifications unavailable.")
                return _filter_notifications(event, {})
            session = socket_session(connection)
            if query is not None:
                request = NotificationsListRequest.model_validate(query)
                page = await connection.authorization.resolve(
                    lambda: notification_page(
                        connection, session.user_id, request, excluded, session
                    )
                )
                return {**event, "data": page}
            targets = (private_id,) if private_id else marked
            if not targets:
                return None
            visible = await connection.authorization.resolve(
                lambda: connection.api_context.dependencies.database_people_chat.visible_notifications(
                    session, targets
                )
            )
            if private_id:
                target_thread = visible.get(private_id)
                if not target_thread:
                    return None
                link = event.get("link")
                if event.get("source") == PEOPLE_NOTIFICATION_SOURCE and (
                    not isinstance(link, dict)
                    or link.get("value") != PEOPLE_ROUTE_PREFIX + target_thread
                ):
                    return None
                return event
            return _filter_notifications(event, visible)
        thread = data.get("thread") if people_snapshot and isinstance(data, dict) else None
        thread_id = thread.get("thread_id") if isinstance(thread, dict) else None
        target = thread_id if isinstance(thread_id, str) else None
        fences = await connection.authorization.resolve(
            lambda: connection.api_context.dependencies.database_people_chat.fences(
                socket_session(connection), target
            )
        )
        if PEOPLE_RESOURCE in connection.resource_interests:
            return {**event, "data": fences} if people_snapshot else event
    except InactivePeopleSession:
        if not await validate_websocket_session(connection, force=True):
            return None
    except (SecurityError, NotFoundError):
        if people_event or notice:
            return _filter_notifications(event, {}) if marked else None
    except RECOVERABLE_EXCEPTIONS as exception:
        log_exception(
            get_logger(LOGGER_NAME),
            exception,
            message="Private delivery authorization unavailable.",
            operation=OPERATION_DELIVERY,
            level="warning",
        )
        if isinstance(resource, str) and isinstance(snapshot, str):
            return build_snapshot_failure(exception, resource, snapshot, connection.trace_id)
        return _filter_notifications(event, {}) if marked else None
    if isinstance(resource, str) and isinstance(snapshot, str):
        return build_snapshot_permission_error(resource, snapshot, connection.trace_id)
    return _filter_notifications(event, {}) if marked else None


def _filter_notifications(event: JSONDict, visible: dict[str, str]) -> JSONDict | None:
    identities = event.get("notification_ids")
    if isinstance(identities, list):
        remaining = [
            item
            for item in identities
            if isinstance(item, str)
            and (not item.startswith(PEOPLE_NOTIFICATION_PREFIX) or item in visible)
        ]
        if remaining:
            return {**event, "notification_ids": remaining}
    return None


__all__ = (
    "PEOPLE_RESOURCE",
    "PEOPLE_ACTIONS",
    "socket_session",
    "clear_people_focus",
    "snapshot_people",
    "authorize_delivery",
)
