"""SoAI - Physical attachment transfer task ownership [backend/features/api/routes/webui/conversation_attachments/physical_upload_task.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from fastapi import Request

from core.attachments.direct_upload_metadata import (
    require_direct_upload_client_id,
    resolve_direct_upload_display_name,
)
from core.concurrency.cancellation import TaskCancelledError
from core.concurrency.cancellation_cleanup import cancellation_cleanup
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.logging.trace import get_logger
from core.progress.speed import SpeedCalculator
from core.runtime.ownership import resolve_context_ownership
from core.tasks.creation import create
from core.tasks.enums import TaskStatus
from core.tasks.finalization import finalize
from core.tasks.protocols import TaskRegistryProtocol
from core.tasks.task import Task
from core.tasks.type_catalog import TASK_TYPE_BACKGROUND_JOB
from features.api.routes.upload_progress_reporting import (
    UploadProgressState,
    emit_upload_progress_update,
)
from features.api.routes.upload_streaming_progress import StreamingProgressBridge
from features.api.runtime.context import ApiContext
from features.api.runtime.task_registry import require_task_registry_or_raise

__all__ = ("PhysicalAttachmentUploadTask", "physical_attachment_upload_task")
LOGGER_NAME = "SoAI.features.api.physical_upload_task"
OPERATION = "webui.conversation_attachment.upload.progress"


@dataclass(slots=True)
class PhysicalAttachmentUploadTask:
    registry: TaskRegistryProtocol
    conversation_id: str
    user_id: int
    cancellation_id: str
    fields: dict[str, str] = field(default_factory=dict[str, str])
    task: Task | None = None
    creation: asyncio.Task[Task] | None = None
    progress: UploadProgressState = field(
        default_factory=lambda: UploadProgressState(SpeedCalculator())
    )

    def report_field(self, field_name: str, field_value: str) -> None:
        self.fields[field_name] = field_value

    async def report(self, bytes_done: int) -> None:
        client_id = self.fields.get("client_attachment_id")
        filename = self.fields.get("display_name")
        if client_id is None or filename is None:
            return
        task = await self.admit(client_id, filename)
        await emit_upload_progress_update(
            registry=self.registry,
            task_id=task.task_id,
            bytes_done=bytes_done,
            total_bytes=None,
            action="Uploading",
            label=filename,
            state=self.progress,
            logger=get_logger(LOGGER_NAME),
            operation=OPERATION,
        )

    async def admit(self, client_id: str, filename: str) -> Task:
        if self.creation is None:
            self.creation = create_ephemeral_task(
                create(
                    self.registry,
                    task_type=TASK_TYPE_BACKGROUND_JOB,
                    user_id=self.user_id,
                    owner_id=self.conversation_id,
                    owner_type="conversation",
                    cancellation_id=self.cancellation_id,
                    status=TaskStatus.WORKING,
                    progress_total=100,
                    metadata={
                        "operation": "conversation_attachment_upload",
                        "conv_id": self.conversation_id,
                        "client_attachment_id": require_direct_upload_client_id(client_id),
                        "filename": resolve_direct_upload_display_name(filename, None),
                    },
                )
            )
        task = await asyncio.shield(self.creation)
        self.task = task
        return task


@asynccontextmanager
async def physical_attachment_upload_task(
    request: Request,
    *,
    api_context: ApiContext,
    conversation_id: str,
    user_id: int,
) -> AsyncGenerator[tuple[PhysicalAttachmentUploadTask, StreamingProgressBridge]]:
    registry = await require_task_registry_or_raise(request, api_context.dependencies)
    cancellation_id = resolve_context_ownership(request.state.context).cancellation_id
    upload = PhysicalAttachmentUploadTask(registry, conversation_id, user_id, cancellation_id)
    bridge = StreamingProgressBridge(
        callback=upload.report,
        logger=get_logger(LOGGER_NAME),
        operation=OPERATION,
        cancellation_binder=api_context.dependencies.task_cancellation_binder,
        finalizer_tracker=api_context.dependencies.task_finalizer_tracker,
        cancellation_id=cancellation_id,
        owner="physical_attachment_upload_progress",
    )
    status = TaskStatus.FAILED
    try:
        bridge.start()
        yield upload, bridge
        status = TaskStatus.COMPLETED
    except (asyncio.CancelledError, TaskCancelledError):
        status = TaskStatus.CANCELLED
        raise
    finally:

        async def settle_transfer() -> None:
            try:
                await bridge.close()
            finally:
                if upload.creation is not None:
                    upload.task = await upload.creation
                if upload.task is not None:
                    await finalize(registry, upload.task.task_id, status)

        await cancellation_cleanup(
            settle_transfer(),
            retain_resources_until_complete=True,
            propagate_cancellation=True,
        )
