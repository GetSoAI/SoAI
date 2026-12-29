"""SoAI - Snapshot dispatcher error event helpers [backend/features/api/routes/system/events/snapshots/error_events.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exceptions import SoAIError
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import project_public_error
from features.api.routes.system.events.snapshots.payloads import (
    build_snapshot_error_event,
)
from features.api.runtime.event_enqueue import enqueue_correlated_event

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from features.api.runtime.container.enqueue_warning_tracker import (
        EnqueueWarningTracker,
    )
    from features.api.streaming.websocket import WebsocketConnection

__all__ = (
    "build_snapshot_permission_error",
    "build_snapshot_failure",
    "send_permission_error",
    "send_snapshot_error_event",
)


def build_snapshot_permission_error(
    resource: str, snapshot_id: str, trace_id: str | None
) -> JSONDict:
    error = ErrorPublicPayload(
        code="forbidden_error",
        message="Insufficient permissions",
        details={"resource": resource},
        trace_id=trace_id,
    )
    return build_snapshot_error_event(resource, snapshot_id, error.message, error.to_dict())


async def send_permission_error(
    resource: str,
    snapshot_id: str,
    trace_id: str | None,
    enqueue_warning_tracker: EnqueueWarningTracker,
    connection: WebsocketConnection,
    shutdown_event: asyncio.Event,
) -> None:
    await enqueue_correlated_event(
        enqueue_warning_tracker,
        connection.queue,
        build_snapshot_permission_error(resource, snapshot_id, trace_id),
        shutdown_event,
        "WebSocket snapshot error",
    )


async def send_snapshot_error_event(
    exception: BaseException,
    resource: str,
    snapshot_id: str,
    trace_id: str | None,
    enqueue_warning_tracker: EnqueueWarningTracker,
    connection: WebsocketConnection,
    shutdown_event: asyncio.Event,
) -> None:
    await enqueue_correlated_event(
        enqueue_warning_tracker,
        connection.queue,
        build_snapshot_failure(exception, resource, snapshot_id, trace_id),
        shutdown_event,
        "WebSocket snapshot error",
    )


def build_snapshot_failure(
    exception: BaseException, resource: str, snapshot_id: str, trace_id: str | None
) -> JSONDict:
    if isinstance(exception, SoAIError):
        error = exception
    else:
        error = coerce_to_soai_error(
            exception,
            code="server_error",
            trace_id=trace_id,
        )
    error_payload = project_public_error(error, trace_id=trace_id).to_dict()
    error_message_value = error_payload.get("message")
    error_message = str(error_message_value) if error_message_value is not None else None
    return build_snapshot_error_event(resource, snapshot_id, error_message, error_payload)
