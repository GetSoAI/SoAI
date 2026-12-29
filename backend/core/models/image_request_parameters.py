"""SoAI - Canonical image request parameter resolution [backend/core/models/image_request_parameters.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping

from core.errors.exceptions import ValidationError
from core.media.image_contracts import (
    IMAGE_REQUEST_PARAMETER_ROLES,
    ImageGeometry,
    ImageOperationDescriptor,
)
from core.media.image_geometry import validate_image_geometry
from core.media.image_outcome_fields import require_image_request_seed
from core.media.image_request_errors import (
    build_image_request_validation_error,
    build_masked_image_size_error,
    build_unsupported_image_size_error,
)
from core.media.image_request_sources import image_request_has_mask
from core.models.image_operation_profiles import resolve_image_parameter_values
from core.models.parameter_request_overrides import (
    extract_payload_request_overrides,
    is_request_overridable_parameter,
)
from core.models.parameter_schema_contract import (
    read_parameter_enum,
    resolve_semantic_parameter_name,
    validate_parameter_value,
)
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.types.json_value import copy_json_value
from core.validation.integers import is_strict_int
from core.validation.record_fields import require_int

__all__ = (
    "advance_image_seed",
    "project_image_role_parameters",
    "resolve_image_request_parameters",
    "resolve_image_output_count",
    "validate_image_operation_parameters",
    "validate_image_seed_range",
)


def _unmasked_strength_default(schema: JSONDict, name: str) -> JSONValue:
    definition = schema.get(name)
    if is_json_dict(definition) and definition.get("requires_mask") is True:
        return definition["default"]
    return None


def resolve_image_request_parameters(
    schema: JSONDict,
    *,
    saved_values: JSONDict,
    member_values: JSONDict,
    payload: JSONDict,
    request_values: JSONDict | None = None,
    masked_native: ImageGeometry | None = None,
) -> JSONDict:
    requested = extract_payload_request_overrides(
        payload=payload, parameter_definitions=schema, configured_parameters=saved_values
    )
    explicit = request_values if request_values is not None else {}
    for override_name, value in explicit.items():
        if override_name in requested:
            raise build_image_request_validation_error(
                "The image parameter was supplied more than once. Use one representation.",
                param=override_name,
            )
        requested[override_name] = copy_json_value(value)
    canonical = dict(payload)
    if "size" in canonical:
        size = canonical.pop("size")
        if not isinstance(size, str) or size == "auto":
            raise build_image_request_validation_error(
                "This image profile requires an explicit supported size. Choose a size declared by the model.",
                param="size",
            )
        dimensions = size.split("x")
        if len(dimensions) != 2 or any(
            len(value) > 16 or not value.isascii() or not value.isdecimal() for value in dimensions
        ):
            raise build_image_request_validation_error(
                "Image size must contain an exact width and height. Use WIDTHxHEIGHT.", param="size"
            )
        if "width" in canonical or "height" in canonical:
            raise build_image_request_validation_error(
                "Image size cannot be combined with width or height. Supply only one representation.",
                param="size",
            )
        canonical["width"], canonical["height"] = (int(value) for value in dimensions)
    for field, role in IMAGE_REQUEST_PARAMETER_ROLES:
        if field not in canonical:
            continue
        name = resolve_semantic_parameter_name(schema, role)
        if name is None:
            raise build_image_request_validation_error(
                "The image profile does not support the indicated parameter. Omit it or choose a compatible model.",
                param=field,
            )
        value = canonical[field]
        if name in explicit or (name != field and name in payload):
            raise build_image_request_validation_error(
                "The image parameter duplicates its plugin parameter. Supply only one representation.",
                param=field,
            )
        requested[name] = copy_json_value(value)
    if masked_native is not None:
        for role, coordinate in (("width", masked_native.width), ("height", masked_native.height)):
            name = resolve_semantic_parameter_name(schema, role)
            if (
                name is not None
                and name not in requested
                and is_request_overridable_parameter(schema[name])
            ):
                requested[name] = coordinate
    if not image_request_has_mask(payload):
        strength_name = resolve_semantic_parameter_name(schema, "strength")
        if strength_name is not None and strength_name not in requested:
            unmasked_default = _unmasked_strength_default(schema, strength_name)
            if unmasked_default is not None:
                member_values = {**member_values, strength_name: unmasked_default}
    return resolve_image_parameter_values(
        schema, saved_values=saved_values, member_values=member_values, request_values=requested
    )


def advance_image_seed(
    schema: JSONDict, parameters: Mapping[str, JSONValue], output_index: int
) -> JSONDict:
    values = dict(parameters)
    name = resolve_semantic_parameter_name(schema, "image_seed")
    if output_index > 0 and name is not None and name in values:
        values[name] = require_image_request_seed(
            str(require_image_request_seed(values[name]) + output_index)
        )
    return values


def validate_image_seed_range(schema: JSONDict, values: JSONDict, output_count: int) -> None:
    name = resolve_semantic_parameter_name(schema, "image_seed")
    if name is None or name not in values or output_count == 1:
        return
    definition = schema[name]
    if not is_json_dict(definition):
        raise ValidationError("Image seed definition is invalid.")
    first = require_image_request_seed(values[name])
    last = first + output_count - 1
    try:
        validate_parameter_value(
            definition=definition, value=require_image_request_seed(str(last)), label=name
        )
        allowed = read_parameter_enum(definition, name)
        if (
            allowed is not None
            and len({value for value in allowed if is_strict_int(value) and first <= value <= last})
            != output_count
        ):
            raise ValidationError("The accepted profile does not allow a consecutive seed range.")
    except ValidationError as exception:
        raise build_image_request_validation_error(
            "The model does not support the full seed range. Use a lower starting seed, reduce the total, or omit the seed.",
            param="total_count",
            reason="image_parameter_invalid",
        ) from exception


def resolve_image_output_count(
    descriptor: ImageOperationDescriptor,
    schema: JSONDict,
    values: Mapping[str, JSONValue],
) -> int:
    count_name = resolve_semantic_parameter_name(schema, "image_count")
    if count_name is not None:
        count = require_int(
            values.get(count_name),
            label="image_count",
            build_error=lambda message: build_image_request_validation_error(message, param="n"),
            minimum=1,
        )
    elif descriptor.outputs.minimum_count == descriptor.outputs.maximum_count:
        count = descriptor.outputs.minimum_count
    else:
        raise build_image_request_validation_error(
            "Image output count has no declared value. Set the output count or select another image model.",
            param="n",
        )
    if not descriptor.outputs.minimum_count <= count <= descriptor.outputs.maximum_count:
        raise build_image_request_validation_error(
            "Image output count exceeds the operation constraints. Choose a supported output count.",
            param="n",
        )
    return count


def validate_image_operation_parameters(
    descriptor: ImageOperationDescriptor,
    schema: JSONDict,
    values: Mapping[str, JSONValue],
    *,
    source_geometry: ImageGeometry | None = None,
    expected_output_count: int | None = None,
    masked: bool = False,
) -> ImageGeometry:
    dimensions: list[int] = []
    for role in ("width", "height"):
        name = resolve_semantic_parameter_name(schema, role)
        try:
            dimension = require_int(
                values.get(name) if name is not None else None,
                label=role,
                build_error=ValidationError,
                minimum=1,
            )
        except ValidationError as exception:
            raise build_image_request_validation_error(
                "Image dimensions must be positive integers. Supply a supported width and height.",
                param=role,
            ) from exception
        dimensions.append(dimension)
    geometry = ImageGeometry(dimensions[0], dimensions[1])
    masked_geometry = source_geometry if masked else None
    try:
        validate_image_geometry(descriptor.size, masked_geometry or geometry)
    except ValidationError as exception:
        if masked_geometry is not None:
            raise build_masked_image_size_error(masked_geometry, supported=False) from exception
        raise build_unsupported_image_size_error(descriptor.size) from exception
    if masked_geometry is not None and geometry != masked_geometry:
        raise build_masked_image_size_error(masked_geometry, supported=True)
    count = resolve_image_output_count(descriptor, schema, values)
    if expected_output_count is not None and count != expected_output_count:
        raise build_image_request_validation_error(
            "Image output count differs from the accepted operation. Submit a new request.",
            param="n",
            reason="image_contract_changed",
        )
    if (
        geometry.width * geometry.height * count > descriptor.outputs.maximum_total_pixels
        or geometry.width * geometry.height > descriptor.outputs.maximum_pixels
    ):
        raise build_image_request_validation_error(
            "Image output pixels exceed the operation resource limits. Reduce the image size or output count.",
            param="size",
        )
    steps_name = resolve_semantic_parameter_name(schema, "num_inference_steps")
    strength_name = resolve_semantic_parameter_name(schema, "strength")
    steps = values.get(steps_name) if steps_name is not None else None
    strength = values.get(strength_name) if strength_name is not None else None
    unmasked_default = (
        _unmasked_strength_default(schema, strength_name) if strength_name is not None else None
    )
    if not masked and unmasked_default is not None and strength != unmasked_default:
        raise build_image_request_validation_error(
            "Add a mask to adjust edit strength, or set strength to 1.",
            param="strength",
        )
    if isinstance(steps, int) and isinstance(strength, int | float):
        denoising_steps = int(steps * strength)
        if unmasked_default is not None:
            denoising_steps = steps - int(max(steps - steps * strength, 0))
        if denoising_steps < 1:
            raise build_image_request_validation_error(
                "Image strength and steps must retain at least one denoising step. Increase strength or the step count.",
                param="strength",
            )
    if descriptor.upscale is not None:
        if source_geometry is None:
            raise build_image_request_validation_error(
                "Image upscaling requires verified source dimensions. Select the source image again.",
                param="image",
            )
        source_pixels = source_geometry.width * source_geometry.height
        if source_pixels > descriptor.upscale.maximum_source_pixels:
            raise build_image_request_validation_error(
                f"Image upscale sources may contain at most {descriptor.upscale.maximum_source_pixels} pixels. Select a smaller source image.",
                param="image",
                details={"maximum_source_pixels": descriptor.upscale.maximum_source_pixels},
            )
        alignment = descriptor.upscale.source_alignment
        if source_geometry.width % alignment or source_geometry.height % alignment:
            raise build_image_request_validation_error(
                f"Image upscale source dimensions must be multiples of {alignment} pixels. Select a source whose width and height are aligned.",
                param="image",
                details={
                    "source_alignment": alignment,
                    "source_width": source_geometry.width,
                    "source_height": source_geometry.height,
                },
            )
        scale_name = resolve_semantic_parameter_name(schema, "scale_factor")
        scale = values.get(scale_name) if scale_name is not None else None
        factors = descriptor.upscale.scale_factors
        if scale_name is not None and scale_name in values:
            if not is_strict_int(scale) or scale not in factors:
                raise build_image_request_validation_error(
                    "Image upscale scale must be a declared integer factor. Choose a supported scale.",
                    param="scale_factor",
                )
            factors = (scale,)
        if not any(
            geometry.width == source_geometry.width * factor
            and geometry.height == source_geometry.height * factor
            for factor in factors
        ):
            expected = [
                {
                    "scale_factor": factor,
                    "width": source_geometry.width * factor,
                    "height": source_geometry.height * factor,
                }
                for factor in factors
            ]
            targets = ", ".join(
                f"{entry['width']}x{entry['height']} at {entry['scale_factor']}x"
                for entry in expected
            )
            raise build_image_request_validation_error(
                f"Image upscale dimensions must equal the source size times a declared scale factor. Expected {targets}.",
                param="size",
                details={"expected_targets": expected},
            )
    return geometry


def project_image_role_parameters(
    schema: JSONDict, parameters: Mapping[str, JSONValue]
) -> JSONDict:
    result: JSONDict = {}
    for _, role in IMAGE_REQUEST_PARAMETER_ROLES:
        name = resolve_semantic_parameter_name(schema, role)
        if name is not None and name in parameters:
            value = parameters[name]
            result[role] = (
                require_image_request_seed(value)
                if role == "image_seed"
                else copy_json_value(value)
            )
    return result
