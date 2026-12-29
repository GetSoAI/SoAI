"""SoAI - Log stream WebSocket event payload builders [backend/features/api/routes/system/events/websocket_log_stream/events.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.system_api.websocket_payloads import build_websocket_event_payload
from core.types.json import JSONDict
from features.api.routes.system.events.internal_protocols import WebSocketEventTypes

__all__ = (
    "build_log_stream_identity",
    "build_log_batch_payload",
    "build_log_stream_closed_payload",
    "build_log_stream_reconfigured_payload",
    "build_log_stream_subscribed_payload",
    "build_log_stream_unsubscribed_payload",
)


def build_log_stream_identity(source_name: str, subscription_id: str | None = None) -> JSONDict:
    identity: JSONDict = {"source_name": source_name}
    if subscription_id is not None:
        identity["subscription_id"] = subscription_id
    return identity


def build_log_batch_payload(
    source_name: str, mode: str, entries: list[JSONDict], subscription_id: str | None = None
) -> JSONDict:
    return build_websocket_event_payload(
        WebSocketEventTypes.LOG_BATCH,
        {
            **build_log_stream_identity(source_name, subscription_id),
            "mode": mode,
            "entries": entries,
        },
    )


def build_log_stream_reconfigured_payload(
    source_name: str, subscription_id: str | None = None
) -> JSONDict:
    return build_websocket_event_payload(
        WebSocketEventTypes.LOG_STREAM_RECONFIGURED,
        build_log_stream_identity(source_name, subscription_id),
    )


def build_log_stream_closed_payload(
    source_name: str, subscription_id: str | None = None
) -> JSONDict:
    return build_websocket_event_payload(
        WebSocketEventTypes.LOG_STREAM_CLOSED,
        build_log_stream_identity(source_name, subscription_id),
    )


def build_log_stream_subscribed_payload(
    source_name: str, subscription_id: str | None = None
) -> JSONDict:
    return build_websocket_event_payload(
        WebSocketEventTypes.LOG_STREAM_SUBSCRIBED,
        build_log_stream_identity(source_name, subscription_id),
    )


def build_log_stream_unsubscribed_payload(
    source_name: str, subscription_id: str | None = None
) -> JSONDict:
    return build_websocket_event_payload(
        WebSocketEventTypes.LOG_STREAM_UNSUBSCRIBED,
        build_log_stream_identity(source_name, subscription_id),
    )
