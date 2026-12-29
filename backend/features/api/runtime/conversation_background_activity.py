"""SoAI - Conversation background activity tracking [backend/features/api/runtime/conversation_background_activity.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from core.errors.exception_logging import log_handled_exception
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.events.types_tasks import TaskCreatedEvent, TaskStatusChangedEvent
from core.logging.trace import get_logger
from core.tasks.type_catalog import TASK_TYPE_BACKGROUND_JOB

if TYPE_CHECKING:
    from core.events.protocols import EventBusProtocol
    from core.events.types_base import Event
    from core.tasks.protocols_query import TaskRegistryQueryView
    from features.api.runtime.chat_stream_registry import ChatStreamRegistry

__all__ = (
    "read_background_conversation_ids",
    "subscribe_conversation_background_activity",
)

LOGGER_NAME = "SoAI.features.api.conversation_background_activity"
OPERATION_REFRESH = "api_runtime.conversation_background_activity.refresh"
_CONVERSATION_OWNER_TYPE = "conversation"
_MAX_ACTIVE_TASKS = 200_000


async def read_background_conversation_ids(
    task_queries: TaskRegistryQueryView,
    *,
    user_id: int,
) -> tuple[str, ...]:
    tasks = await task_queries.query_active_filtered(
        user_id=user_id,
        task_type=TASK_TYPE_BACKGROUND_JOB,
        owner_type=_CONVERSATION_OWNER_TYPE,
        exclude_cancellation_requested=False,
        limit=_MAX_ACTIVE_TASKS,
    )
    return tuple(sorted({task.owner_id for task in tasks}))


def subscribe_conversation_background_activity(
    *,
    event_bus: EventBusProtocol,
    task_queries: TaskRegistryQueryView,
    chat_stream_registry: ChatStreamRegistry,
) -> None:
    refresh_lock = asyncio.Lock()

    async def handle_task_event(event: Event) -> None:
        if (
            not isinstance(event, TaskCreatedEvent | TaskStatusChangedEvent)
            or event.task_type != TASK_TYPE_BACKGROUND_JOB
            or event.owner_type != _CONVERSATION_OWNER_TYPE
            or event.user_id <= 0
        ):
            return
        try:
            async with refresh_lock:
                await chat_stream_registry.publish_background_conversation_ids(
                    user_id=event.user_id,
                    conversation_ids=await read_background_conversation_ids(
                        task_queries,
                        user_id=event.user_id,
                    ),
                )
        except RECOVERABLE_EXCEPTIONS as exception:
            log_handled_exception(
                get_logger(LOGGER_NAME),
                exception,
                message="Failed to refresh conversation background activity (non-critical).",
                operation=OPERATION_REFRESH,
                details={"task_id": event.task_id},
            )

    event_bus.subscribe(TaskCreatedEvent, handle_task_event)
    event_bus.subscribe(TaskStatusChangedEvent, handle_task_event)
