"""SoAI - Owned image preparation across inline and isolated decoders [backend/features/file_explorer/image_input_decode.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.joined_thread_call import run_joined_thread_call
from core.files.managed_storage_traversal import close_file_descriptor_stack
from core.media.image_input_preparation import ImageDecodeRequiresIsolation
from core.media.image_preparation_process import prepare_image_in_child
from features.file_explorer.image_input_capture import (
    open_staged_image_descriptor,
    prepare_staged_image_input,
    stage_image_execution_copy,
)

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.commit_receipt import FileCommitReceipt
    from core.files.file_identity import FileIdentity
    from core.media.image_input_snapshot import ImageInputSnapshot
    from core.media.image_preparation_protocol import ImagePreparationRequest
    from core.studio.admission_allowance import ImageAdmissionAllowance
    from core.studio.image_file_resources import ImageFileOperationResources
    from features.file_explorer.image_input_capture import ImageStagedOriginal

__all__ = ("prepare_owned_image_input",)


async def prepare_owned_image_input(
    original: ImageStagedOriginal,
    request: ImagePreparationRequest,
    *,
    resources: ImageFileOperationResources,
    decode_allowance: ImageAdmissionAllowance,
    maximum_inline_source_pixels: int,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
    on_cancel: Callable[[], None],
    owned_receipts: list[FileCommitReceipt],
    on_created: Callable[[str, FileIdentity], None],
    checkpoint: Callable[[], None] | None,
    on_chunk_write_scope: Callable[[int], AbstractContextManager[None]],
) -> ImageInputSnapshot:
    try:
        inline_snapshot: ImageInputSnapshot | None = await run_joined_thread_call(
            partial(
                prepare_staged_image_input,
                original,
                limits=request.limits,
                allowed_content_types=request.allowed_content_types,
                mask_target=request.mask_target,
                cancellation=cancellation,
                deadline=deadline,
                maximum_inline_source_pixels=maximum_inline_source_pixels,
                on_chunk_write_scope=on_chunk_write_scope,
                owned_receipts=owned_receipts,
                on_created=on_created,
                checkpoint=checkpoint,
            ),
            task_name="image-input-preparation",
            pool=resources.pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
            on_cancel=on_cancel,
        )
    except ImageDecodeRequiresIsolation:
        inline_snapshot = None
    if inline_snapshot is not None:
        return inline_snapshot
    descriptor = await run_joined_thread_call(
        open_staged_image_descriptor,
        original,
        deadline,
        cancellation,
        task_name="image-input-descriptor",
        pool=resources.pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        on_cancel=on_cancel,
        cancelled_result_cleanup=lambda retained: close_file_descriptor_stack([retained]),
    )
    try:
        prepared = await prepare_image_in_child(
            request,
            descriptor,
            allowance=decode_allowance,
            pool=resources.pool,
            cancellation=cancellation,
            deadline=deadline,
        )
    finally:
        close_file_descriptor_stack([descriptor])
    return await run_joined_thread_call(
        partial(
            stage_image_execution_copy,
            original,
            prepared,
            maximum_bytes=request.limits.maximum_execution_bytes,
            cancellation=cancellation,
            deadline=deadline,
            on_chunk_write_scope=on_chunk_write_scope,
            owned_receipts=owned_receipts,
            on_created=on_created,
            checkpoint=checkpoint,
        ),
        task_name="image-input-execution-copy",
        pool=resources.pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        on_cancel=on_cancel,
    )
