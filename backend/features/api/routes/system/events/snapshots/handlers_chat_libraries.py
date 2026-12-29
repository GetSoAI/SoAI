"""SoAI - Owner-scoped memory and preset snapshots [backend/features/api/routes/system/events/snapshots/handlers_chat_libraries.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import WebSocket

from core.studio.account_access import STUDIO_READ_ACTIONS, require_studio_request_actions
from core.types.json import JSONDict, JSONValue
from core.types.json_value import filter_json_mapping_strict
from core.users.user_id import require_strict_user_id
from features.api.routes.system.events.snapshots.payload_validation import (
    require_supported_snapshot_payload_keys,
)
from features.api.streaming.websocket import WebsocketConnection

if TYPE_CHECKING:
    from core.presets.protocols import PresetRepositoryProtocol
    from features.api.presets.preset_diagnostics import PresetIntegrityDiagnostics

__all__ = ("snapshot_chat_presets", "snapshot_memory_library", "snapshot_studio_presets")


async def snapshot_memory_library(
    payload: JSONDict, connection: WebsocketConnection, websocket: WebSocket
) -> JSONValue:
    _ = websocket
    require_supported_snapshot_payload_keys(payload, allowed_keys=set())
    return await connection.api_context.dependencies.database_memory.read_library(
        require_strict_user_id(connection.user.get("id"))
    )


async def _snapshot_presets(
    repository: PresetRepositoryProtocol,
    diagnostics: PresetIntegrityDiagnostics,
    connection: WebsocketConnection,
    user_id: int,
    *,
    label: str,
) -> JSONValue:
    result = await repository.list_presets(user_id)
    diagnostics.log(
        user_id=user_id,
        invalid_count=result["structurally_invalid_count"],
        trace_id=connection.trace_id,
    )
    return filter_json_mapping_strict(
        result, error_message=f"Stored {label} projection is not JSON-compatible."
    )


async def snapshot_chat_presets(
    payload: JSONDict, connection: WebsocketConnection, websocket: WebSocket
) -> JSONValue:
    _ = websocket
    require_supported_snapshot_payload_keys(payload, allowed_keys=set())
    dependencies = connection.api_context.dependencies
    return await _snapshot_presets(
        dependencies.database_chat_presets,
        dependencies.chat_preset_integrity_diagnostics,
        connection,
        require_strict_user_id(connection.user.get("id")),
        label="chat preset",
    )


async def snapshot_studio_presets(
    payload: JSONDict, connection: WebsocketConnection, websocket: WebSocket
) -> JSONValue:
    _ = websocket
    require_supported_snapshot_payload_keys(payload, allowed_keys=set())
    dependencies = connection.api_context.dependencies
    user_id = require_strict_user_id(connection.user.get("id"))
    require_studio_request_actions(connection.granted_actions, STUDIO_READ_ACTIONS)
    await dependencies.database_studio_catalog.require_studio_catalog_access(user_id)
    return await _snapshot_presets(
        dependencies.database_studio_presets,
        dependencies.studio_preset_integrity_diagnostics,
        connection,
        user_id,
        label="studio preset",
    )
