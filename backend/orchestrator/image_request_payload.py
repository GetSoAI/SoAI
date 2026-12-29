"""SoAI - Canonical image request parameters and verified input transport [backend/orchestrator/image_request_payload.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from functools import partial
from threading import Event

from core.concurrency.cancellation import check_cancellation_deadline
from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import PayloadTooLargeError, StateError
from core.media.image_contracts import (
    IMAGE_REQUEST_PARAMETER_ROLES,
    ImageGeometry,
    ImageOperationDescriptor,
)
from core.media.image_delivery_geometry import (
    maximum_aspect_locked_geometry,
    padding_for_image_upscale,
)
from core.media.image_edit_canvas import fit_edit_reference_canvas
from core.media.image_geometry import fit_aligned_image_content, fits_image_source_geometry
from core.media.image_request_delivery import (
    IMAGE_DELIVERY_CROP_FIELD,
    IMAGE_DELIVERY_FIELD,
    IMAGE_DELIVERY_FRAMING_FIELD,
)
from core.media.image_request_errors import build_image_input_limit_error
from core.media.image_source_constraints import ImageUpscalePadding
from core.media.image_upscale_padding import prepare_padded_upscale_input
from core.serialization.base64_values import encode_base64_ascii
from core.studio.image_file_resources import ImageFileOperationResources
from core.studio.input_assets import ImageTaskAssets
from core.studio.output_count import STUDIO_TOTAL_COUNT_FIELD
from core.studio.protocols import ImageReceiptReadProtocol
from core.studio.resource_budget import ImageResourceBudget
from core.types.json import JSONDict, JSONValue

__all__ = ("build_image_role_payload", "prepare_image_input_payload")


def build_image_role_payload(
    request: JSONDict, parameters: Mapping[str, JSONValue], source_model_id: str
) -> JSONDict:
    payload = dict(request)
    for field, role in IMAGE_REQUEST_PARAMETER_ROLES:
        if role in parameters:
            payload[field] = parameters[role]
    for field in (
        "images",
        "mask",
        "image_temp_paths",
        "image_temp_path",
        "mask_temp_path",
        "_image_input_content",
        "_image_parameter_overrides",
        "_image_execution",
        IMAGE_DELIVERY_FIELD,
        IMAGE_DELIVERY_CROP_FIELD,
        IMAGE_DELIVERY_FRAMING_FIELD,
        STUDIO_TOTAL_COUNT_FIELD,
    ):
        payload.pop(field, None)
    payload["model"] = source_model_id
    return payload


def _plan_input_padding(
    assets: ImageTaskAssets,
    operation: ImageOperationDescriptor | None,
    edit_canvas: ImageUpscalePadding | None,
    edit_geometry: ImageGeometry | None,
    budget: ImageResourceBudget,
    checkpoint: Callable[[], None] | None = None,
) -> tuple[ImageUpscalePadding | None, ...]:
    if operation is None:
        return (None,) * len(assets.inputs)
    if (edit_geometry is not None or edit_canvas is not None) and any(
        snapshot.role != "reference" for snapshot in assets.inputs
    ):
        raise StateError("Unmasked image transport received an unexpected mask.")
    preparation = operation.references.preparation
    plans: list[ImageUpscalePadding | None] = []
    missing_canvases = 0
    planned_pixels: list[int] = []
    for snapshot in assets.inputs:
        if checkpoint is not None:
            checkpoint()
        geometry = snapshot.execution_geometry
        padding = edit_canvas
        if padding is None and snapshot.role == "reference":
            if edit_geometry is not None and not fits_image_source_geometry(
                geometry, geometry, preparation, preparation.alignment
            ):
                fitted = fit_aligned_image_content(
                    geometry,
                    geometry,
                    preparation,
                    operation.references.maximum_pixels,
                    checkpoint=checkpoint,
                )
                if fitted is None:
                    missing_canvases += 1
                    plans.append(None)
                    planned_pixels.append(0)
                    continue
                padding = ImageUpscalePadding(
                    maximum_aspect_locked_geometry(geometry, fitted), fitted
                )
            else:
                padding = padding_for_image_upscale(geometry, operation)
        final = padding.canvas if padding is not None else geometry
        planned_pixels.append(final.width * final.height)
        plans.append(None if padding is None or geometry == padding.content == final else padding)
    if missing_canvases and edit_geometry is not None:
        maximum_pixels = min(budget.maximum_pixels, operation.references.maximum_total_pixels)
        remaining_pixels = maximum_pixels - sum(planned_pixels)
        minimum_canvas_pixels = preparation.alignment**2
        fit_entire_set = remaining_pixels < minimum_canvas_pixels * missing_canvases
        if maximum_pixels < minimum_canvas_pixels * len(plans):
            raise _input_transport_limit("execution_pixels")
        canvas = fit_edit_reference_canvas(
            edit_geometry,
            operation.references,
            len(plans) if fit_entire_set else missing_canvases,
            maximum_pixels if fit_entire_set else remaining_pixels,
            allow_square=True,
        )
        canvas_pixels = canvas.width * canvas.height
        for index, pixels in enumerate(planned_pixels):
            if pixels == 0 or (fit_entire_set and pixels > canvas_pixels):
                source = assets.inputs[index].execution_geometry
                plans[index] = ImageUpscalePadding(
                    maximum_aspect_locked_geometry(source, canvas), canvas
                )
    return tuple(plans)


def _input_transport_limit(limit_type: str) -> PayloadTooLargeError:
    return build_image_input_limit_error(
        "The prepared image inputs exceed the permitted size. Choose smaller images or fewer references.",
        param="image",
        details={"limit_type": limit_type},
    )


async def prepare_image_input_payload(
    read_receipt: ImageReceiptReadProtocol,
    assets: ImageTaskAssets,
    *,
    resources: ImageFileOperationResources,
    budget: ImageResourceBudget,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    operation: ImageOperationDescriptor | None = None,
    edit_canvas: ImageUpscalePadding | None = None,
    edit_geometry: ImageGeometry | None = None,
) -> JSONDict:
    check_cancellation_deadline(
        cancellation.thread_event, deadline, operation="image-runtime-inputs"
    )
    budget.validate_inputs(assets.inputs)
    references: list[JSONValue] = []
    records: list[JSONValue] = []
    payload: JSONDict = {}
    if edit_geometry is not None and edit_canvas is None:
        stopped = Event()

        def checkpoint() -> None:
            check_cancellation_deadline(
                stopped if stopped.is_set() else cancellation.thread_event,
                deadline,
                operation="image-input-fit",
            )

        plans = await run_joined_thread_call(
            _plan_input_padding,
            assets,
            operation,
            edit_canvas,
            edit_geometry,
            budget,
            checkpoint,
            pool=resources.pool,
            admission_deadline=deadline,
            task_name="image-input-fit",
            on_cancel=stopped.set,
            retain_resources_until_complete=True,
        )
    else:
        plans = _plan_input_padding(assets, operation, edit_canvas, edit_geometry, budget)
    planned = tuple(zip(assets.inputs, plans, strict=True))
    pixels = tuple(
        (
            snapshot.execution_pixels
            if padding is None
            else padding.canvas.width * padding.canvas.height
        )
        for snapshot, padding in planned
    )
    reference_limits = operation.references if operation is not None else None
    reference_pixels = tuple(
        count
        for (snapshot, _padding), count in zip(planned, pixels, strict=True)
        if snapshot.role == "reference"
    )
    if sum(pixels) > budget.maximum_pixels or (
        reference_limits is not None
        and (
            max(reference_pixels, default=0) > reference_limits.maximum_pixels
            or sum(reference_pixels) > reference_limits.maximum_total_pixels
        )
    ):
        raise _input_transport_limit("execution_pixels")
    spent_bytes = sum(snapshot.execution_bytes for snapshot, padding in planned if padding is None)
    spent_reference_bytes = sum(
        snapshot.execution_bytes
        for snapshot, padding in planned
        if snapshot.role == "reference" and padding is None
    )
    if spent_bytes > budget.maximum_bytes or (
        reference_limits is not None
        and (
            spent_reference_bytes > reference_limits.maximum_total_bytes
            or any(
                snapshot.execution_bytes > reference_limits.maximum_bytes
                for snapshot, padding in planned
                if snapshot.role == "reference" and padding is None
            )
        )
    ):
        raise _input_transport_limit("execution_bytes")
    for position, (snapshot, padding) in enumerate(planned):
        check_cancellation_deadline(
            cancellation.thread_event, deadline, operation="image-runtime-inputs"
        )
        if position in (
            assets.released_execution_copies
            if snapshot.execution_copy is not None
            else assets.released_originals
        ):
            raise StateError("Image transport cannot read released input content.")
        receipt = snapshot.execution_copy or snapshot.original
        content_type = snapshot.execution_content_type or snapshot.content_type
        content = await read_receipt(
            receipt,
            resources=resources,
            maximum_bytes=budget.maximum_bytes,
            deadline=deadline,
            cancellation=cancellation,
            owner_observes_result=True,
        )
        geometry = snapshot.execution_geometry
        digest = receipt.sha256_hex
        if padding is not None and reference_limits is not None:
            remaining_bytes = min(
                budget.maximum_bytes - spent_bytes,
                reference_limits.maximum_bytes,
                reference_limits.maximum_total_bytes - spent_reference_bytes,
            )
            if remaining_bytes < 1:
                raise _input_transport_limit("execution_bytes")
            content = await run_joined_thread_call(
                partial(
                    prepare_padded_upscale_input,
                    content,
                    padding,
                    content_type=content_type,
                    maximum_bytes=remaining_bytes,
                    cancellation=cancellation,
                    deadline=deadline,
                    source_geometry=geometry,
                ),
                pool=resources.pool,
                admission_deadline=deadline,
                task_name="image-input-upscale-padding",
                retain_resources_until_complete=True,
            )
            geometry, content_type = padding.canvas, "image/png"
            digest = hashlib.sha256(content).hexdigest()
            spent_bytes += len(content)
            spent_reference_bytes += len(content)
        encoded = await run_joined_thread_call(
            encode_base64_ascii,
            content,
            pool=resources.pool,
            admission_deadline=deadline,
            task_name="image-input-transport",
            retain_resources_until_complete=True,
        )
        check_cancellation_deadline(
            cancellation.thread_event, deadline, operation="image-runtime-inputs"
        )
        reference: JSONDict = {"image_url": f"data:{content_type};base64,{encoded}"}
        if snapshot.role == "reference":
            references.append(reference)
        else:
            payload["mask"] = reference
        records.append(
            {
                "role": snapshot.role,
                "index": snapshot.index,
                "source_sha256": snapshot.original.sha256_hex,
                "execution_sha256": digest,
                "geometry": {
                    "width": geometry.width,
                    "height": geometry.height,
                },
                "content_type": content_type,
            }
        )
    if references:
        payload["images"] = references
    payload["_image_input_content"] = records
    return payload
