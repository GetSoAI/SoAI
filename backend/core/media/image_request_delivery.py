"""SoAI - Accepted image delivery size carried by admitted requests [backend/core/media/image_request_delivery.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Literal

from core.errors.exceptions import ValidationError
from core.media.image_contracts import (
    ImageGeometry,
    ImageOperationDescriptor,
    ImageUpscaleIntent,
)
from core.media.image_delivery_geometry import (
    ImageUpscalePlan,
    built_in_upscale_bound,
    is_aspect_locked_geometry,
    maximum_aspect_locked_geometry,
    padding_for_image_upscale,
    plan_image_upscale,
    require_aspect_locked_geometry,
    validate_image_delivery_geometry,
)
from core.media.image_edit_canvas import fit_edit_reference_canvas, plan_edit_canvas
from core.media.image_geometry import decode_image_geometry
from core.media.image_request_errors import build_image_request_validation_error
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.strict_integer import is_strict_int

if TYPE_CHECKING:
    from core.media.image_contracts import ImageDeliveryFraming, ImageRequest
    from core.media.image_edit_canvas import StudioEditCanvas
    from core.media.image_input_snapshot import ImageInputSnapshot

    type ImageDeliveryKind = Literal["target", "output_size", "follow_up"]

__all__ = (
    "IMAGE_DELIVERY_FIELD",
    "IMAGE_DELIVERY_CROP_FIELD",
    "IMAGE_DELIVERY_CENTER_CROP",
    "IMAGE_DELIVERY_FRAMING_FIELD",
    "IMAGE_DELIVERY_PADDED_COVER",
    "uses_studio_edit_canvas",
    "plan_studio_edit_canvas",
    "read_image_delivery_framing",
    "encode_image_delivery_field",
    "plan_captured_image_upscale",
    "read_image_delivery_field",
    "resolve_image_delivery",
    "validate_payload_image_delivery",
)

IMAGE_DELIVERY_FIELD = "_image_delivery"
IMAGE_DELIVERY_CROP_FIELD = "_image_delivery_crop"
IMAGE_DELIVERY_CENTER_CROP: Literal["center"] = "center"
IMAGE_DELIVERY_FRAMING_FIELD = "_image_delivery_framing"
IMAGE_DELIVERY_PADDED_COVER = "padded_cover"
_DELIVERY_KINDS: tuple[ImageDeliveryKind, ...] = ("target", "output_size", "follow_up")


def read_image_delivery_framing(
    payload: Mapping[str, JSONValue],
) -> ImageDeliveryFraming | None:
    crop = IMAGE_DELIVERY_CROP_FIELD in payload
    has_framing = IMAGE_DELIVERY_FRAMING_FIELD in payload
    if not (crop or has_framing):
        return None
    if has_framing and crop:
        raise ValidationError("Accepted image delivery framing policies conflict.")
    field_name = IMAGE_DELIVERY_CROP_FIELD if crop else IMAGE_DELIVERY_FRAMING_FIELD
    framing = payload[field_name]
    accepted: ImageDeliveryFraming
    if crop and framing == IMAGE_DELIVERY_CENTER_CROP:
        accepted = IMAGE_DELIVERY_CENTER_CROP
    elif has_framing and framing == "contain":
        accepted = "contain"
    elif has_framing and framing in ("cover", IMAGE_DELIVERY_PADDED_COVER):
        accepted = "cover"
    else:
        raise ValidationError("Accepted image delivery framing policy is invalid.")
    field = read_image_delivery_field(payload)
    if (
        payload.get("_request_type") != "image_edit"
        or field is None
        or field[0] == "target"
        or (framing == IMAGE_DELIVERY_PADDED_COVER and "mask" in payload)
    ):
        raise ValidationError("Accepted image delivery framing policy is invalid.")
    return accepted


def uses_studio_edit_canvas(
    operation: ImageOperationDescriptor, payload: Mapping[str, JSONValue]
) -> bool:
    return (
        operation.operation == "image_edit"
        and operation.outputs.preservation == "guided"
        and "image/png" in operation.references.content_types
        and payload.get(IMAGE_DELIVERY_FRAMING_FIELD) == IMAGE_DELIVERY_PADDED_COVER
        and "mask" not in payload
    )


def plan_studio_edit_canvas(
    operation: ImageOperationDescriptor,
    payload: Mapping[str, JSONValue],
    execution: ImageGeometry,
    reference_count: int,
    maximum_pixels: int | None = None,
) -> StudioEditCanvas | None:
    if not uses_studio_edit_canvas(operation, payload):
        return None
    field = read_image_delivery_field(payload)
    if field is None or field[0] == "target" or reference_count < 1:
        raise ValidationError("Padded Studio delivery requires captured references and its target.")
    target = field[1]
    if is_aspect_locked_geometry(execution, target):
        return None
    reference = fit_edit_reference_canvas(
        execution, operation.references, reference_count, maximum_pixels
    )
    return plan_edit_canvas(reference, execution, target)


def _requested_delivery(request: ImageRequest) -> tuple[ImageDeliveryKind, ImageGeometry] | None:
    if isinstance(request, ImageUpscaleIntent):
        return "target", request.target
    if request.output_size is not None:
        return "output_size", request.output_size
    if request.follow_up_upscale is not None:
        return "follow_up", request.follow_up_upscale.output_size
    return None


def resolve_image_delivery(request: ImageRequest, execution: ImageGeometry) -> ImageGeometry:
    requested = _requested_delivery(request)
    if requested is None:
        return execution
    return _resolve_delivery_geometry(*requested, execution)


def _resolve_delivery_geometry(
    kind: ImageDeliveryKind, delivery: ImageGeometry, execution: ImageGeometry
) -> ImageGeometry:
    if kind != "follow_up":
        return delivery
    if is_aspect_locked_geometry(execution, delivery):
        return execution
    return maximum_aspect_locked_geometry(delivery, execution)


def encode_image_delivery_field(request: ImageRequest) -> JSONDict:
    requested = _requested_delivery(request)
    if requested is None:
        return {}
    kind, delivery = requested
    return {IMAGE_DELIVERY_FIELD: {kind: {"width": delivery.width, "height": delivery.height}}}


def read_image_delivery_field(
    payload: Mapping[str, JSONValue],
) -> tuple[ImageDeliveryKind, ImageGeometry] | None:
    if IMAGE_DELIVERY_FIELD not in payload:
        return None
    value = payload[IMAGE_DELIVERY_FIELD]
    if not is_json_dict(value) or len(value) != 1:
        raise ValidationError("Image delivery must name exactly one delivery size.")
    kind: ImageDeliveryKind | None = next((item for item in _DELIVERY_KINDS if item in value), None)
    if kind is None:
        raise ValidationError("Image delivery names an unsupported delivery size.")
    return kind, decode_image_geometry(value[kind])


def _read_kind(payload: Mapping[str, JSONValue], kind: ImageDeliveryKind) -> ImageGeometry | None:
    field = read_image_delivery_field(payload)
    if field is None:
        return None
    if field[0] != kind:
        raise ValidationError("Image delivery size differs from the image operation.")
    return field[1]


def _captured_source(
    captured_inputs: tuple[ImageInputSnapshot, ...] | None,
) -> ImageInputSnapshot:
    source = next(
        (
            snapshot
            for snapshot in captured_inputs or ()
            if snapshot.role == "reference" and snapshot.index == 0
        ),
        None,
    )
    if source is None:
        raise build_image_request_validation_error(
            "This image size requires verified source dimensions. Select the source image again.",
            param="image",
        )
    return source


def plan_captured_image_upscale(
    operation: ImageOperationDescriptor,
    payload: Mapping[str, JSONValue],
    captured_inputs: tuple[ImageInputSnapshot, ...] | None,
    *,
    maximum_pixels: int | None,
    eligible_factors: tuple[int, ...],
) -> ImageUpscalePlan:
    delivery = _read_kind(payload, "target")
    if delivery is None:
        raise ValidationError("Image upscaling requires its accepted target size.")
    requested = payload.get("scale_factor")
    factor = requested if is_strict_int(requested) else None
    if requested is not None and factor is None:
        raise build_image_request_validation_error(
            "Image upscale scale must be a declared integer factor. Choose a supported scale.",
            param="scale_factor",
        )
    source = _captured_source(captured_inputs)
    return plan_image_upscale(
        source.source_geometry,
        source.execution_geometry,
        operation,
        delivery,
        requested_factor=factor,
        eligible_factors=eligible_factors,
        maximum_pixels=maximum_pixels,
    )


def validate_payload_image_delivery(
    operation: ImageOperationDescriptor,
    payload: Mapping[str, JSONValue],
    execution: ImageGeometry,
    captured_inputs: tuple[ImageInputSnapshot, ...] | None,
    maximum_pixels: int | None = None,
) -> ImageGeometry:
    framing = read_image_delivery_framing(payload)
    if operation.operation == "image_upscale":
        delivery = _read_kind(payload, "target")
        if delivery is None:
            raise ValidationError("Image upscaling requires its accepted target size.")
        source = _captured_source(captured_inputs)
        padding = padding_for_image_upscale(source.execution_geometry, operation)
        content = (
            execution
            if padding is None
            else padding.scaled_content(padding.execution_factor(execution))
        )
        validate_image_delivery_geometry(
            source.source_geometry, built_in_upscale_bound(content), delivery, param="target"
        )
        return delivery
    field = read_image_delivery_field(payload)
    if field is None:
        return execution
    kind, delivery = field
    if kind == "target":
        raise ValidationError("Image delivery size differs from the image operation.")
    canvas = plan_studio_edit_canvas(
        operation,
        payload,
        execution,
        sum(snapshot.role == "reference" for snapshot in captured_inputs or ()),
        maximum_pixels,
    )
    bound = built_in_upscale_bound(execution if canvas is None else canvas.output)
    if framing in ("contain", "cover"):
        interim = _resolve_delivery_geometry(kind, delivery, execution)
        validate_image_delivery_geometry(
            execution,
            bound,
            interim,
            param="output_size" if kind == "output_size" else "follow_up_upscale.output_size",
            preserve_aspect=False,
        )
        return interim
    reference = execution
    if operation.operation == "image_edit" and not is_aspect_locked_geometry(execution, delivery):
        reference = _captured_source(captured_inputs).source_geometry
    if kind == "output_size":
        validate_image_delivery_geometry(reference, bound, delivery, param="output_size")
        return delivery
    require_aspect_locked_geometry(
        reference, bound, delivery, param="follow_up_upscale.output_size"
    )
    return _resolve_delivery_geometry(kind, delivery, execution)
