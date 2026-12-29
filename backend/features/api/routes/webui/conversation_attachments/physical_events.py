"""SoAI - Committed physical attachment event publication [backend/features/api/routes/webui/conversation_attachments/physical_events.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.attachments.attachment_event_payloads import conversation_attachment_changed_event
from core.errors.exception_logging import log_handled_exception
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.events.protocols import EventBusProtocol
from core.logging.trace import get_logger
from core.types.json import JSONDict

__all__ = ("publish_physical_attachment",)
LOGGER_NAME = "SoAI.features.api.physical_events"
OPERATION = "webui.conversation_attachment.changed_event"


async def publish_physical_attachment(event_bus: EventBusProtocol, attachment: JSONDict) -> None:
    try:
        await event_bus.publish(conversation_attachment_changed_event(attachment))
    except RECOVERABLE_EXCEPTIONS as exception:
        log_handled_exception(
            get_logger(LOGGER_NAME),
            exception,
            message="Could not publish committed attachment state.",
            operation=OPERATION,
            level="warning",
        )
