"""SoAI - Unbound attachment cleanup [backend/core/attachments/attachment_deletion.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.attachments.attachment_event_payloads import conversation_attachment_changed_event
from core.errors.exception_logging import log_exception
from core.errors.exceptions import StateError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.files.managed_file_deletion import delete_managed_file
from core.logging.trace import get_logger
from core.validation.integers import is_strict_int

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from core.attachments.protocols_database import DatabaseConversationAttachmentsProtocol
    from core.events.protocols import EventBusProtocol
    from core.types.json import JSONDict

__all__ = ("cleanup_unbound_attachment",)

LOGGER_NAME = "SoAI.core.attachments.attachment_deletion"
OPERATION_PUBLISH_DELETION = "attachments.cleanup.publish_unused"


async def cleanup_unbound_attachment(
    attachment: JSONDict,
    *,
    database_attachments: DatabaseConversationAttachmentsProtocol,
    event_bus: EventBusProtocol,
    cancel_attachment_parse: Callable[[str], Awaitable[bool]],
    storage_root: str,
) -> bool:
    conv_id = attachment.get("conv_id")
    user_id = attachment.get("user_id")
    attachment_id = attachment.get("attachment_id")
    if (
        attachment.get("state") != "unused"
        or not isinstance(conv_id, str)
        or not is_strict_int(user_id)
        or not isinstance(attachment_id, str)
    ):
        raise StateError("Invalid unused attachment identity.")
    await cancel_attachment_parse(attachment_id)
    try:
        await event_bus.publish(conversation_attachment_changed_event(attachment))
    except RECOVERABLE_EXCEPTIONS as exception:
        log_exception(
            get_logger(LOGGER_NAME),
            exception,
            message="Could not publish the committed unused attachment state.",
            operation=OPERATION_PUBLISH_DELETION,
            details={"attachment_id": attachment_id},
            level="warning",
        )
    plan = await database_attachments.prepare_unbound_attachment_deletion(
        conv_id=conv_id, user_id=user_id, attachment_id=attachment_id
    )
    if plan is None:
        return False
    if plan.file_path is None:
        return True
    await delete_managed_file(storage_root, plan.file_path)
    finalized = await database_attachments.finalize_unbound_attachment_deletion(
        conv_id=conv_id, user_id=user_id, attachment_id=attachment_id
    )
    return finalized is not None
