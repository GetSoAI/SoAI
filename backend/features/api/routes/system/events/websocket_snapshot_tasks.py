"""SoAI - Concurrent snapshot task handling for WebSocket events [backend/features/api/routes/system/events/websocket_snapshot_tasks.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.runtime.soai_identifiers import create_system_id
from features.api.routes.system.events.snapshots.dispatcher import (
    handle_snapshot_request,
)
from features.api.routes.system.events.websocket_request_tasks import spawn_request_task

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from features.api.routes.system.events.websocket_event_context import (
        WebsocketEventRuntimeContext,
    )

__all__ = ("schedule_snapshot_request",)


def schedule_snapshot_request(
    data: JSONDict,
    *,
    runtime_context: WebsocketEventRuntimeContext,
) -> None:
    snapshot_key = _resolve_snapshot_task_key(data, runtime_context)
    spawn_request_task(
        handle_snapshot_request(
            data,
            runtime_context.connection,
            runtime_context.websocket,
            runtime_context.shutdown_event,
        ),
        runtime_context=runtime_context,
        task_key=snapshot_key,
        name=f"ws-snapshot-{snapshot_key}",
        subsystem="ws_snapshot",
    )


def _resolve_snapshot_task_key(
    data: JSONDict,
    runtime_context: WebsocketEventRuntimeContext,
) -> str:
    snapshot_id = data.get("snapshot_id")
    if isinstance(snapshot_id, str) and snapshot_id.strip():
        return create_system_id(
            subsystem="ws_snapshot",
            owner=snapshot_id.strip(),
            include_random_suffix=True,
        )
    return create_system_id(
        subsystem="ws_snapshot",
        owner=str(runtime_context.trace_id or "unknown"),
        include_random_suffix=True,
    )
