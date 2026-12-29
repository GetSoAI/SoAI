"""SoAI - Orchestrator execution event context extraction [backend/orchestrator/execution/event_context.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import StateError, ValidationError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.logging.trace import get_context_trace_id, get_logger
from core.runtime.request_context import RequestContext, create_system_context
from core.tasks.orchestration_context import OrchestrationContext
from core.validation.booleans import parse_bool
from orchestrator.control.inference_request_primitives import serialize_request_context_payload

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = (
    "extract_event_context_as_dict",
    "is_streaming_request",
    "resolve_event_context",
    "resolve_request_trace_id",
)

LOGGER_NAME = "SoAI.orchestrator.execution.event_context"
OPERATION = "orchestrator.execution.event_context.is_streaming_request"
STREAM_FLAG_PARSE_EXCEPTIONS: tuple[type[Exception], ...] = (
    ValidationError,
    *RECOVERABLE_EXCEPTIONS,
)


def extract_event_context_as_dict(
    context: OrchestrationContext,
) -> JSONDict:
    event = context.event
    if event is None:
        return {}
    event_context = event.context
    if not isinstance(event_context, RequestContext):
        raise StateError("OrchestrationContext event.context is invalid.")
    snapshot = serialize_request_context_payload(event_context)
    snapshot["task_id"] = event_context.task_id
    snapshot["access_actions"] = sorted(action.value for action in event_context.access_actions)
    return snapshot


def resolve_request_trace_id(context: OrchestrationContext | None) -> str | None:
    event = context.event if context is not None else None
    return get_context_trace_id(event) or get_context_trace_id(
        event.context if event is not None else None
    )


def resolve_event_context(
    context: OrchestrationContext,
    default_context_name: str,
) -> RequestContext:
    event = context.event
    if event is None:
        return create_system_context(default_context_name)
    event_context = event.context
    if not isinstance(event_context, RequestContext):
        raise StateError("OrchestrationContext event.context is invalid.")
    return event_context


def is_streaming_request(context: OrchestrationContext) -> bool:
    event = context.event
    if event is None:
        return False
    payload = event.payload
    stream_value = payload.get("stream", False)
    try:
        return bool(parse_bool(stream_value, default=False))
    except STREAM_FLAG_PARSE_EXCEPTIONS as exception:
        log_handled_exception(
            get_logger(LOGGER_NAME),
            exception,
            message="Failed to parse streaming flag from event payload (non-critical).",
            operation=OPERATION,
            level="debug",
        )
        return False
