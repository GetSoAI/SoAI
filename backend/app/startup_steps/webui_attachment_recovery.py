"""SoAI - Background recovery for WebUI conversation attachments [backend/app/startup_steps/webui_attachment_recovery.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from functools import partial
from typing import TYPE_CHECKING

from app.types_application import ApplicationContext
from core.concurrency.task_groups import cancel_and_await
from core.errors.exceptions import StateError
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC
from features.chat.direct_attachment_parsing import (
    DirectAttachmentParseDependencies,
    parse_direct_attachment,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("start_webui_conversation_attachment_recovery",)

_RECOVERY_PARSE_CONCURRENCY = 4


def _require_recovery_string(attachment: JSONDict, field_name: str) -> str:
    value = attachment.get(field_name)
    if not isinstance(value, str) or not value.strip():
        raise StateError(f"Attachment recovery {field_name} is invalid.")
    return value


def _require_recovery_int(attachment: JSONDict, field_name: str) -> int:
    value = attachment.get(field_name)
    if isinstance(value, bool) or not isinstance(value, int):
        raise StateError(f"Attachment recovery {field_name} is invalid.")
    return value


async def _recover_pending_attachment_parses(context: ApplicationContext) -> int:
    database_attachments = context.services.databases.conversation_attachments
    task_registry = context.api_runtime_singletons.attachment_parse_tasks
    recovered = 0
    cursor_created_at_ms: int | None = None
    cursor_attachment_id: str | None = None
    parse_dependencies = DirectAttachmentParseDependencies(
        file_content_pool=context.api_runtime_singletons.file_content_pool,
        storage_manager=context.services.infrastructure.hardware.storage,
        config=context.services.configuration.config,
        files=context.services.configuration.files,
        database_users=context.services.databases.users,
        database_files=context.services.databases.files,
        database_attachments=database_attachments,
        document_reader=context.services.storage.document_reader,
        parser_registry_factory=context.services.storage.parser_registry_factory,
        event_bus=context.services.infrastructure.event_bus,
    )
    active: set[asyncio.Task[None]] = set()

    async def recover_one(attachment: JSONDict) -> None:
        nonlocal recovered
        current = await database_attachments.get_attachment(
            conv_id=_require_recovery_string(attachment, "conv_id"),
            user_id=_require_recovery_int(attachment, "user_id"),
            attachment_id=_require_recovery_string(attachment, "attachment_id"),
        )
        if (
            current is None
            or current.get("state") != "staged"
            or current.get("parse_state") != "pending"
        ):
            return
        result = await parse_direct_attachment(deps=parse_dependencies, attachment=current)
        if result.status == "parsed":
            recovered += 1

    exhausted = False
    first_failure: BaseException | None = None
    try:
        while not exhausted or active:
            if active and (exhausted or len(active) == _RECOVERY_PARSE_CONCURRENCY):
                done, active = await asyncio.wait(
                    active, timeout=INTERACTIVE_TIMEOUT_SEC, return_when=asyncio.FIRST_COMPLETED
                )
                if not done:
                    continue
                for task in done:
                    if not task.cancelled():
                        failure = task.exception()
                        if first_failure is None and failure is not None:
                            first_failure = failure
            if exhausted:
                continue
            pending = await database_attachments.list_pending_parse_attachments(
                limit=_RECOVERY_PARSE_CONCURRENCY - len(active),
                cursor_created_at_ms=cursor_created_at_ms,
                cursor_attachment_id=cursor_attachment_id,
            )
            exhausted = not pending
            for attachment in pending:
                cursor_created_at_ms = _require_recovery_int(attachment, "created_at_ms")
                cursor_attachment_id = _require_recovery_string(attachment, "attachment_id")
                active.add(
                    await task_registry.schedule(
                        cursor_attachment_id, partial(recover_one, attachment)
                    )
                )
    finally:
        await cancel_and_await(active)
    if first_failure is not None:
        raise first_failure
    return recovered


def start_webui_conversation_attachment_recovery(context: ApplicationContext) -> None:
    context.api_runtime_singletons.attachment_parse_tasks.start_recovery(
        partial(_recover_pending_attachment_parses, context)
    )
