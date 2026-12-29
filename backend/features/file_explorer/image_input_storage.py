"""SoAI - Owned image input capture and durable private adoption [backend/features/file_explorer/image_input_storage.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from collections.abc import Callable
from functools import partial

from core.concurrency.cancellation import check_cancellation_deadline
from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import NotFoundError, PayloadTooLargeError, SoAIError
from core.files.anchored_directory import (
    AnchoredEntryNotFoundError,
    open_anchored_workspace_parent,
    require_anchored_directory_identity,
)
from core.files.commit_receipt import FileCommitReceipt
from core.files.content_errors import FileContentChangedError
from core.files.file_identity import FileIdentity
from core.files.managed_storage_traversal import close_file_descriptor_stack
from core.hardware.protocols_storage import (
    DiskSpaceReservationLeaseProtocol,
    StorageManagerProtocol,
)
from core.hardware.reservation_claims import claim_reserved_write
from core.media.image_input_preparation import (
    ImageMaskTarget,
    ImagePreparationLimits,
)
from core.media.image_input_snapshot import ImageInputSnapshot
from core.media.image_input_validation import validate_image_input_constraints
from core.media.image_preparation_protocol import ImagePreparationRequest
from core.media.image_request_errors import build_image_request_unavailable_error
from core.studio.admission_allowance import ImageAdmissionAllowance
from core.studio.image_capture import ImageInputCaptureRequest, ImageInputCaptureSource
from core.studio.image_file_resources import ImageFileOperationResources
from core.studio.resource_budget import ImageCapturePolicy
from features.file_explorer.image_input_capture import (
    ImageStagedOriginal,
    stage_image_original,
)
from features.file_explorer.image_input_decode import prepare_owned_image_input
from features.file_explorer.image_private_storage import ImagePrivateAllocation

__all__ = ("prepare_owned_image_inputs", "stage_owned_image_originals")


def _missing_source(source: ImageInputCaptureSource) -> NotFoundError:
    return build_image_request_unavailable_error(
        (
            "The mask file was not found in your workspace. Select an existing PNG mask."
            if source.role == "mask"
            else f"Input image {source.index} was not found in your workspace. Select an existing image."
        ),
        param="mask" if source.role == "mask" else "image",
        reason="image_input_not_found",
        details=None if source.role == "mask" else {"index": source.index},
    )


def _with_input_index(exception: SoAIError, index: int) -> None:
    if exception.public_param == "image":
        exception.public_details = {**(exception.public_details or {}), "index": index}


def stage_owned_image_originals(
    request: ImageInputCaptureRequest,
    allocation: ImagePrivateAllocation,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    storage: StorageManagerProtocol,
    owned_receipts: list[FileCommitReceipt],
    on_created: Callable[[str, FileIdentity], None],
    checkpoint: Callable[[], None] | None = None,
) -> tuple[ImageStagedOriginal, ...]:
    check_cancellation_deadline(
        cancellation.thread_event, deadline, operation="image_input.capture"
    )
    remaining_bytes = request.staging_bytes
    staged: list[ImageStagedOriginal] = []
    require_anchored_directory_identity(allocation.staging_directory, allocation.directory_identity)
    with storage.reserve_disk_space(
        path=allocation.staging_directory,
        required_bytes=remaining_bytes,
        operation="file_explorer.image_capture",
    ) as reservation:
        for source, path in zip(request.sources, allocation.source_paths, strict=True):
            check_cancellation_deadline(
                cancellation.thread_event, deadline, operation="image_input.capture"
            )
            if remaining_bytes <= 0:
                raise PayloadTooLargeError("Image inputs exceed the permitted aggregate limit.")
            if source.scope.resolve(source.virtual_path) != path:
                raise FileContentChangedError("The image source path changed before capture.")
            try:
                with open_anchored_workspace_parent(
                    source.scope.root_path, path, deadline=deadline, cancellation=cancellation
                ) as (root, parent):
                    if source.expected_root is not None:
                        current_root = FileIdentity.from_stat(
                            os.stat(source.scope.root_path, follow_symlinks=False)
                        )
                        if root.identity != (
                            current_root.device,
                            current_root.inode,
                        ) or not source.expected_root.matches_file_object(current_root):
                            raise FileContentChangedError(
                                "Image source workspace changed before capture."
                            )
                    try:
                        descriptor = parent.open_file(os.path.basename(path))
                    except FileNotFoundError as exception:
                        raise _missing_source(source) from exception
                    try:
                        original = stage_image_original(
                            source_descriptor=descriptor,
                            staging_directory=allocation.staging_directory,
                            role=source.role,
                            index=source.index,
                            maximum_bytes=remaining_bytes,
                            cancellation=cancellation,
                            deadline=deadline,
                            on_chunk_write_scope=lambda byte_count: claim_reserved_write(
                                reservation, size_bytes=byte_count
                            ),
                            owned_receipts=owned_receipts,
                            on_created=on_created,
                            checkpoint=checkpoint,
                            expected_size=source.expected_size,
                            expected_sha256=source.expected_sha256,
                        )
                        require_anchored_directory_identity(os.path.dirname(path), parent.identity)
                    except SoAIError as exception:
                        _with_input_index(exception, source.index)
                        raise
                    finally:
                        close_file_descriptor_stack([descriptor])
            except AnchoredEntryNotFoundError as exception:
                raise _missing_source(source) from exception
            staged.append(original)
            remaining_bytes -= original.original.file_identity.size
    return tuple(staged)


async def prepare_owned_image_inputs(
    policy: ImageCapturePolicy,
    staged: tuple[ImageStagedOriginal, ...],
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    storage: StorageManagerProtocol,
    owned_receipts: list[FileCommitReceipt],
    on_created: Callable[[str, FileIdentity], None],
    checkpoint: Callable[[], None] | None = None,
    *,
    resources: ImageFileOperationResources,
    decode_allowance: ImageAdmissionAllowance,
    on_cancel: Callable[[], None],
) -> tuple[ImageInputSnapshot, ...]:
    check_cancellation_deadline(
        cancellation.thread_event, deadline, operation="image_input.prepare"
    )
    constraints = policy.constraints.references
    remaining_source_bytes = policy.maximum_total_bytes
    has_mask = bool(staged) and staged[-1].role == "mask"
    remaining_reference_bytes = constraints.maximum_total_bytes
    remaining_reference_pixels = constraints.maximum_total_pixels
    remaining_execution_bytes = min(
        policy.maximum_total_bytes,
        remaining_reference_bytes + (constraints.maximum_bytes if has_mask else 0),
    )
    remaining_pixels = policy.maximum_total_pixels
    snapshots: list[ImageInputSnapshot] = []
    if not staged:
        return ()
    reservation: DiskSpaceReservationLeaseProtocol | None = None

    def retain_reservation(lease: DiskSpaceReservationLeaseProtocol) -> None:
        nonlocal reservation
        reservation = lease

    try:
        active_reservation = await run_joined_thread_call(
            partial(
                storage.reserve_disk_space,
                path=staged[0].original.root_path,
                required_bytes=remaining_execution_bytes,
                operation="file_explorer.image_preparation",
            ),
            task_name="image-preparation-reservation",
            pool=resources.pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
            on_cancel=on_cancel,
            cancelled_result_cleanup=retain_reservation,
        )
        reservation = active_reservation
        for original in staged:
            check_cancellation_deadline(
                cancellation.thread_event, deadline, operation="image_input.prepare"
            )
            is_mask = original.role == "mask"
            binds_mask = has_mask and not is_mask and original.index == 0
            maximum_execution_bytes = min(
                constraints.maximum_bytes,
                remaining_execution_bytes,
                remaining_execution_bytes if is_mask else remaining_reference_bytes,
            )
            maximum_execution_pixels = (
                snapshots[0].execution_pixels
                if is_mask
                else policy.reference_execution_pixels(
                    remaining_reference_pixels, remaining_pixels, binds_mask=binds_mask
                )
            )
            if min(remaining_source_bytes, maximum_execution_bytes, maximum_execution_pixels) <= 0:
                raise PayloadTooLargeError("Image inputs exceed the permitted aggregate limit.")
            try:
                limits = ImagePreparationLimits(
                    maximum_source_bytes=remaining_source_bytes,
                    maximum_source_pixels=policy.maximum_source_pixels,
                    maximum_execution_bytes=maximum_execution_bytes,
                    maximum_execution_pixels=maximum_execution_pixels,
                    preparation=constraints.preparation,
                    maximum_execution_geometry=policy.constraints.maximum_execution_geometry,
                    allow_upscale_padding=policy.constraints.allow_upscale_padding,
                )
                mask_target = (
                    ImageMaskTarget(snapshots[0].source_geometry, snapshots[0].execution_geometry)
                    if is_mask
                    else None
                )
                request = ImagePreparationRequest(
                    original.role,
                    limits,
                    frozenset(constraints.content_types),
                    mask_target,
                    original.original.file_identity.size,
                    original.original.sha256_hex,
                )
                snapshot = await prepare_owned_image_input(
                    original,
                    request,
                    resources=resources,
                    decode_allowance=decode_allowance,
                    maximum_inline_source_pixels=policy.maximum_inline_source_pixels,
                    cancellation=cancellation,
                    deadline=deadline,
                    on_cancel=on_cancel,
                    owned_receipts=owned_receipts,
                    on_created=on_created,
                    checkpoint=checkpoint,
                    on_chunk_write_scope=lambda byte_count: claim_reserved_write(
                        active_reservation, size_bytes=byte_count
                    ),
                )
            except SoAIError as exception:
                _with_input_index(exception, original.index)
                raise
            snapshots.append(snapshot)
            remaining_source_bytes -= snapshot.original.file_identity.size
            remaining_execution_bytes -= snapshot.execution_bytes
            if not is_mask:
                remaining_reference_bytes -= snapshot.execution_bytes
                remaining_reference_pixels -= snapshot.execution_pixels
                remaining_pixels -= snapshot.execution_pixels * (2 if binds_mask else 1)
    finally:
        if reservation is not None:
            await uncancel_then_cleanup(
                run_joined_thread_call(
                    reservation.release,
                    task_name="image-preparation-reservation-release",
                    pool=resources.pool,
                    retain_resources_until_complete=True,
                ),
                retain_resources_until_complete=True,
            )
    validate_image_input_constraints(policy.constraints, tuple(snapshots))
    return tuple(snapshots)
