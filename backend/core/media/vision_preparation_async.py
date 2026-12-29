"""SoAI - Owned asynchronous vision source preparation [backend/core/media/vision_preparation_async.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import ExitStack
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from PIL import Image

from core.concurrency.cancellation import check_cancellation_deadline
from core.concurrency.cancellation_cleanup import cancellation_cleanup
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.di.validation import require_dependencies
from core.errors.exceptions import PayloadTooLargeError, ValidationError
from core.files.staged_transfer import STAGED_TRANSFER_CHUNK_SIZE, write_chunks_to_descriptor
from core.files.temp_directory_scope import scoped_temp_directory
from core.files.temp_files import create_secure_temp_file_descriptor
from core.hardware.reservation_claims import claim_reserved_write
from core.media.image_preparation_process import prepare_image_in_child
from core.media.vision_preparation_request import VisionPreparationRequest

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.hardware.protocols_storage import DiskSpaceReservationProviderProtocol
    from core.media.vision_image_contracts import PreparedVisionImage, VisionPreparationOptions
    from core.media.vision_image_policy import VisionImagePolicy
    from core.studio.admission_allowance import ImageAdmissionAllowance

__all__ = ("VisionPreparationResources", "prepare_vision_image_async")


@dataclass(frozen=True, slots=True)
class VisionPreparationResources:
    allowance: ImageAdmissionAllowance
    pool: BoundedBlockingPool
    storage: DiskSpaceReservationProviderProtocol

    def __post_init__(self) -> None:
        require_dependencies(
            owner="VisionPreparationResources",
            allowance=self.allowance,
            pool=self.pool,
            storage=self.storage,
        )


def _stage_source(
    source: bytes,
    directory: str,
    resources: VisionPreparationResources,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
) -> tuple[int, str]:
    def chunks() -> Iterator[bytes]:
        for offset in range(0, len(source), STAGED_TRANSFER_CHUNK_SIZE):
            check_cancellation_deadline(
                cancellation.thread_event, deadline, operation="vision-source"
            )
            yield source[offset : offset + STAGED_TRANSFER_CHUNK_SIZE]

    with ExitStack() as opened:
        descriptor, _ = create_secure_temp_file_descriptor(directory=directory, prefix="source-")
        opened.callback(os.close, descriptor)
        with resources.storage.reserve_disk_space(
            path=directory, required_bytes=len(source), operation="vision image preparation"
        ) as reservation:
            written = write_chunks_to_descriptor(
                descriptor,
                chunks(),
                expected_size=len(source),
                on_chunk_write_scope=lambda size: claim_reserved_write(
                    reservation, size_bytes=size
                ),
            )
        os.lseek(descriptor, 0, os.SEEK_SET)
        opened.pop_all()
        return descriptor, written.sha256_hex


def _close_staged_source(source: tuple[int, str]) -> None:
    os.close(source[0])


async def prepare_vision_image_async(
    source: bytes,
    options: VisionPreparationOptions,
    *,
    resources: VisionPreparationResources,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
    prepared_policy: VisionImagePolicy | None = None,
) -> PreparedVisionImage:
    if len(source) > options.maximum_source_bytes:
        raise PayloadTooLargeError("The image exceeds the configured source byte allowance.")
    source_pixels = Image.MAX_IMAGE_PIXELS
    if source_pixels is None or source_pixels <= 0:
        raise ValidationError("The image decoder source pixel limit is unavailable.")
    cancellation.raise_if_cancelled()
    async with scoped_temp_directory(
        directory=None,
        prefix="soai-vision-",
        operation_label="vision-source",
        pool=resources.pool,
        deadline=deadline,
    ) as directory:
        staged = await run_joined_thread_call(
            partial(_stage_source, source, directory, resources, cancellation, deadline),
            task_name="vision-source-stage",
            pool=resources.pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
            cancelled_result_cleanup=_close_staged_source,
            cancelled_result_cleanup_pool=resources.pool,
        )
        try:
            return await prepare_image_in_child(
                VisionPreparationRequest(
                    options, len(source), staged[1], source_pixels, prepared_policy
                ),
                staged[0],
                allowance=resources.allowance,
                pool=resources.pool,
                cancellation=cancellation,
                deadline=deadline,
            )
        finally:
            await cancellation_cleanup(
                run_joined_thread_call(
                    _close_staged_source,
                    staged,
                    task_name="vision-source-close",
                    pool=resources.pool,
                    retain_resources_until_complete=True,
                    preserve_cancellation_requests=True,
                ),
                retain_resources_until_complete=True,
            )
