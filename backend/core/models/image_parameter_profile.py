"""SoAI - Immutable image parameter profile snapshots [backend/core/models/image_parameter_profile.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.media.image_contracts import (
    IMAGE_MAXIMUM_OUTPUT_COUNT,
    ImageFixedSizes,
    ImageGeometry,
    ImageOperationDescriptor,
    ImageSourcePreparation,
    ImageUpscaleConstraint,
)
from core.media.image_descriptor_decoding import decode_image_operation
from core.media.image_geometry import (
    decode_image_size_constraint,
    encode_image_size_constraint,
    validate_image_geometry,
)
from core.media.image_source_constraints import (
    decode_image_source_preparation,
    decode_image_upscale_constraint,
    encode_image_source_preparation,
    preserved_image_source_preparation,
)
from core.models.image_operation_profiles import project_image_parameter_schema
from core.models.parameter_schema_contract import (
    read_parameter_bounds,
    resolve_semantic_parameter_name,
    validate_parameter_value,
)
from core.serialization.json import serialize_json_compact_stable
from core.types.dict import FrozenJsonDict, freeze_json_dict
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.integers import is_strict_int

if TYPE_CHECKING:
    from core.media.image_contracts import ImageOperation, ImageSizeConstraint

__all__ = (
    "ImageParameterProfile",
    "resolve_image_parameter_profile",
    "validate_image_parameter_profile",
)

_SEMANTIC_FIELDS = frozenset(
    {
        "type",
        "item_type",
        "value_count",
        "minimum",
        "maximum",
        "range",
        "enum",
        "choices",
        "default",
        "has_default",
        "group",
        "requires_reload",
        "request_overridable",
        "requires_mask",
        "semantic_role",
        "aliases",
        "cli_name",
        "legacy_string_separator",
        "numeric_string_minimum",
        "numeric_string_maximum",
    }
)


@dataclass(frozen=True, slots=True)
class ImageParameterProfile:
    profile_id: str
    operation: ImageOperation
    definitions: FrozenJsonDict
    fingerprint: str
    size: ImageSizeConstraint | None
    upscale: ImageUpscaleConstraint | None
    preparation: ImageSourcePreparation | None

    @property
    def output_count_bounds(self) -> tuple[int, int]:
        name = resolve_semantic_parameter_name(self.definitions, "image_count")
        definition = self.definitions.get(name) if name is not None else None
        if not is_json_dict(definition) or definition.get("type") != "integer":
            raise ValidationError("Image output limits require an integer count role.")
        minimum, maximum = read_parameter_bounds(definition, "integer", name or "image_count")
        if (
            not is_strict_int(minimum)
            or not is_strict_int(maximum)
            or not 1 <= minimum <= maximum <= IMAGE_MAXIMUM_OUTPUT_COUNT
        ):
            raise ValidationError("Image output count requires finite supported bounds.")
        for count in range(minimum, maximum + 1):
            validate_parameter_value(definition=definition, value=count, label="image_count")
        return minimum, maximum


def validate_image_parameter_profile(
    profile: ImageParameterProfile, operation: ImageOperationDescriptor
) -> None:
    if profile.operation != operation.operation:
        raise ValidationError("The image descriptor and parameter profile operations disagree.")
    if (
        profile.size is None
        or profile.size != operation.size
        or profile.upscale != operation.upscale
        or (
            profile.preparation
            or preserved_image_source_preparation(operation.references.maximum_pixels)
        )
        != operation.references.preparation
    ):
        raise ValidationError("Image geometry must be derived from its parameter profile.")
    for definition in profile.definitions.values():
        if (
            is_json_dict(definition)
            and definition.get("requires_mask") is True
            and operation.mask.mode == "forbidden"
        ):
            raise ValidationError("A mask-dependent image parameter requires mask support.")


def _validate_geometry_definitions(schema: JSONDict, size: ImageSizeConstraint) -> None:
    defaults: list[int] = []
    for role, axis in (("width", 0), ("height", 1)):
        name = resolve_semantic_parameter_name(schema, role)
        definition = schema.get(name) if name is not None else None
        if not is_json_dict(definition) or definition.get("type") != "integer":
            raise ValidationError("Image size metadata requires integer width and height roles.")
        if isinstance(size, ImageFixedSizes):
            coordinates = tuple(
                geometry.width if axis == 0 else geometry.height for geometry in size.sizes
            )
        else:
            first_width = (
                (size.minimum.width + size.alignment.width - 1) // size.alignment.width
            ) * size.alignment.width
            first_height = (
                (size.minimum.height + size.alignment.height - 1) // size.alignment.height
            ) * size.alignment.height
            minimum = first_width if axis == 0 else first_height
            alignment = size.alignment.width if axis == 0 else size.alignment.height
            other_minimum = first_height if axis == 0 else first_width
            maximum = (
                min(
                    size.maximum.width if axis == 0 else size.maximum.height,
                    size.maximum_pixels // other_minimum,
                )
                // alignment
                * alignment
            )
            coordinates = (minimum, maximum)
            choices = definition.get("enum", definition.get("choices"))
            if isinstance(choices, list):
                permitted = {
                    value
                    for value in choices
                    if isinstance(value, int)
                    and not isinstance(value, bool)
                    and minimum <= value <= maximum
                    and value % alignment == 0
                }
                if len(permitted) != (maximum - minimum) // alignment + 1:
                    raise ValidationError("Image size grid contradicts its parameter choices.")
        for coordinate in coordinates:
            validate_parameter_value(definition=definition, value=coordinate, label=role)
        default = definition.get("default")
        if isinstance(default, int) and not isinstance(default, bool):
            defaults.append(default)
    if len(defaults) == 2:
        validate_image_geometry(size, ImageGeometry(defaults[0], defaults[1]))


def _semantic_definition(definition: JSONDict) -> JSONDict:
    semantic = {field: value for field, value in definition.items() if field in _SEMANTIC_FIELDS}
    role = semantic.get("semantic_role")
    if isinstance(role, str):
        semantic["semantic_role"] = role.strip().lower()
    aliases = semantic.get("aliases")
    if isinstance(aliases, list):
        semantic["aliases"] = sorted(aliases, key=serialize_json_compact_stable)
    choices = semantic.pop("choices", None)
    values = semantic.get("enum", choices)
    if isinstance(values, list):
        semantic["enum"] = sorted(values, key=serialize_json_compact_stable)
    return semantic


def resolve_image_parameter_profile(
    definitions: JSONDict, profile_id: str, profile: JSONValue
) -> ImageParameterProfile:
    schema = project_image_parameter_schema(definitions, profile)
    semantic_schema: JSONDict = {
        name: _semantic_definition(definition)
        for name, definition in schema.items()
        if is_json_dict(definition)
    }
    if not is_json_dict(profile):
        raise ValidationError("Validated image profile became invalid.")
    operation = decode_image_operation(profile["operation"])
    for definition in schema.values():
        if not is_json_dict(definition) or "requires_mask" not in definition:
            continue
        if (
            operation != "image_edit"
            or definition.get("semantic_role") != "strength"
            or definition["requires_mask"] is not True
            or definition.get("has_default") is not True
            or definition.get("default") != 1
        ):
            raise ValidationError("Invalid mask-dependent image strength definition.")
    size = decode_image_size_constraint(profile["size"]) if "size" in profile else None
    if size is not None:
        _validate_geometry_definitions(schema, size)
    upscale = decode_image_upscale_constraint(profile.get("upscale"))
    if upscale is not None and operation != "image_upscale":
        raise ValidationError("Image upscale constraints belong only to an upscale profile.")
    preparation = (
        decode_image_source_preparation(profile["preparation"])
        if "preparation" in profile
        else None
    )
    if preparation is not None and (operation == "image_generation" or preparation.policy != "fit"):
        raise ValidationError("Image source fitting belongs only to an edit or upscale profile.")
    fingerprint = hashlib.sha256(
        serialize_json_compact_stable(
            {
                "operation": operation,
                "definitions": semantic_schema,
                "size": encode_image_size_constraint(size) if size is not None else None,
                "upscale": profile.get("upscale"),
                "preparation": (
                    encode_image_source_preparation(preparation)
                    if preparation is not None
                    else None
                ),
            }
        ).encode("utf-8")
    ).hexdigest()
    return ImageParameterProfile(
        profile_id, operation, freeze_json_dict(schema), fingerprint, size, upscale, preparation
    )
