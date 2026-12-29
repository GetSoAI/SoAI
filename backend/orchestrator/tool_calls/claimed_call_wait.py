"""SoAI - Claimed tool-call wait result handling [backend/orchestrator/tool_calls/claimed_call_wait.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.serialization.json_parsing import parse_json_dict
from core.studio.tool_intent import StudioToolIntent, require_matching_tool_arguments
from core.timing.constants import BACKGROUND_TIMEOUT_SEC, SETUP_TIMEOUT_SEC
from core.tool_calls.active_owned_tool_call import FILE_CONVERSION_TOOL_NAME
from orchestrator.tool_calls.execution_persistence import (
    persist_tool_call_timeout_result,
)
from orchestrator.tool_calls.wait_for_terminal import (
    is_tool_call_timeout_payload,
    resolve_tool_call_timeout_duration_ms,
    wait_for_existing_tool_call_terminal,
)

if TYPE_CHECKING:
    from core.logging.protocols import LoggerProtocol
    from core.orchestrator.types import MCPToolContext
    from core.tool_calls.protocols import DatabaseToolCallsProtocol
    from core.types.json import JSONValue
    from orchestrator.tool_calls.persistence import (
        ToolCallExecutionRecord,
        ToolCallPersistenceContext,
    )

__all__ = ("wait_for_claimed_tool_call_result",)


async def wait_for_claimed_tool_call_result(
    *,
    database_tool_calls: DatabaseToolCallsProtocol,
    persistence_context: ToolCallPersistenceContext,
    record: ToolCallExecutionRecord,
    tool_context: MCPToolContext,
    storage_call_identifier: str,
    logger: LoggerProtocol,
    deadline_monotonic: float | None,
) -> JSONValue:
    image_intent = persistence_context.request_context.studio_image_intent
    if isinstance(image_intent, StudioToolIntent):
        require_matching_tool_arguments(
            image_intent, parse_json_dict(record.arguments_json or "{}"), tool_name=record.tool_name
        )
    conversion = record.tool_name == FILE_CONVERSION_TOOL_NAME
    observe_only = conversion or persistence_context.request_context.parallel_read_batch is not None
    payload = await wait_for_existing_tool_call_terminal(
        database_tool_calls=database_tool_calls,
        observations=persistence_context.observations,
        tool_context=tool_context,
        storage_call_id=storage_call_identifier,
        logger=logger,
        deadline_monotonic=deadline_monotonic,
        image_intent=image_intent if isinstance(image_intent, StudioToolIntent) else None,
        trace_id=persistence_context.request_context.trace_id,
        observe_only=observe_only,
        wait_timeout_seconds=SETUP_TIMEOUT_SEC + BACKGROUND_TIMEOUT_SEC if conversion else None,
    )
    if not observe_only and is_tool_call_timeout_payload(payload) and isinstance(payload, dict):
        existing_call = await database_tool_calls.get_tool_call_by_storage_id(
            storage_call_identifier,
        )
        return await persist_tool_call_timeout_result(
            persistence_context,
            record=record,
            result_payload=payload,
            duration_ms=resolve_tool_call_timeout_duration_ms(existing_call),
        )
    return payload
