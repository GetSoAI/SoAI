"""SoAI - Task registry notifications [backend/core/tasks/notifications.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.events.bus_publish_error_paths import is_event_bus_owned_publication_failure
from core.events.protocols import EventBusProtocol
from core.events.types_base import Event
from core.events.types_tasks import TaskCreatedEvent, TaskStatusChangedEvent
from core.logging.trace import get_logger
from core.studio.task_metadata import project_public_task_type
from core.studio.tool_intent import project_public_tool_intent_metadata
from core.tasks.enums import TaskStatus
from core.tasks.owned_task_projection import project_owned_task
from core.tasks.task import Task
from core.tasks.task_public_fields import resolve_public_task_terminal_fields

__all__ = (
    "build_task_created_event",
    "notify_status_changed",
    "publish_event",
)

LOGGER_NAME = "SoAI.core.tasks.notifications"
OPERATION = "task_registry.publish_event"


def build_task_created_event(task: Task) -> TaskCreatedEvent:
    owned_projection = project_owned_task(task)
    return TaskCreatedEvent(
        task_id=task.task_id,
        task_type=project_public_task_type(task.task_type, task.metadata),
        user_id=task.user_id,
        owner_id=task.owner_id,
        owner_type=task.owner_type,
        status=task.status.value,
        metadata=(
            {}
            if owned_projection is not None
            else project_public_tool_intent_metadata(task.metadata)
        ),
        status_message=(
            owned_projection.terminal_fields.status_message
            if owned_projection is not None
            else task.status_message
        ),
        progress_current=task.progress_current,
        progress_total=task.progress_total,
    )


async def publish_event(event_bus: EventBusProtocol, event: Event, name: str) -> None:
    logger = get_logger(LOGGER_NAME)
    if event_bus is None:
        return
    try:
        await event_bus.publish(event)
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        if is_event_bus_owned_publication_failure(exception):
            return
        coerced = coerce_to_soai_error(exception, operation=OPERATION)
        log_exception(
            logger,
            coerced,
            message=f"Failed to publish {name}.",
            operation=OPERATION,
            details={"event_name": name},
        )


async def notify_status_changed(
    event_bus: EventBusProtocol,
    task: Task,
    old_status: TaskStatus | None,
) -> None:
    try:
        current_status = task.status
    except AttributeError:
        return
    if old_status is not None and old_status != current_status:
        public_terminal_fields = resolve_public_task_terminal_fields(task)
        owned_projection = project_owned_task(task)
        if owned_projection is not None:
            public_terminal_fields = owned_projection.terminal_fields
        await publish_event(
            event_bus,
            TaskStatusChangedEvent(
                task_id=task.task_id,
                old_status=old_status.value,
                new_status=current_status.value,
                owner_id=task.owner_id,
                user_id=task.user_id,
                status_message=public_terminal_fields.status_message,
                task_type=project_public_task_type(task.task_type, task.metadata),
                owner_type=task.owner_type,
            ),
            "TaskStatusChangedEvent",
        )
