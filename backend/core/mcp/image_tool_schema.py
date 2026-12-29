"""SoAI - Local image tool schema projection from qualified descriptors [backend/core/mcp/image_tool_schema.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from core.mcp.image_tool_parameters import (
    IMAGE_TOOL_DELIVERY_FIELDS,
    IMAGE_TOOL_DIMENSION_MULTIPLE,
    IMAGE_TOOL_MAX_DIMENSION,
    IMAGE_TOOL_MIN_DIMENSION,
    IMAGE_TOOL_MIN_LOCAL_GUIDANCE,
)
from core.media.built_in_image_identity import is_built_in_image_universal_id
from core.media.image_contracts import ImageDimensionGrid, ImageFixedSizes
from core.media.image_geometry import image_grid_width_range
from core.models.image_operation_profiles import resolve_image_upscale_factors
from core.models.parameter_request_overrides import is_request_overridable_parameter
from core.models.parameter_schema_contract import (
    read_parameter_bounds,
    resolve_semantic_parameter_name,
)
from core.serialization.json import serialize_json_compact_stable
from core.studio.tool_operations import IMAGE_TOOL_PARAMETER_ROLES, image_tool_operation
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.types.json_value import copy_json_dict

if TYPE_CHECKING:
    from core.studio.image_tool_capability import StudioImageToolCapability

__all__ = ("MAXIMUM_IMAGE_TOOL_SCHEMA_BRANCHES", "project_local_image_tool_definition")

MAXIMUM_IMAGE_TOOL_SCHEMA_BRANCHES = 32
_UNAVAILABLE_NOTICE = (
    " Local SoAI image model constraints are unavailable right now; the selected model "
    "validates the request when it runs."
)
_NO_MODEL_NOTICE = " No local SoAI image model currently supports this operation."
_UNLISTED_NOTICE = (
    " Local SoAI image models declare too many distinct contracts to list here; the selected "
    "model validates the request when it runs."
)
_EXTERNAL_GENERATION_EXCLUSION: tuple[str, ...] = ("engine", "model", *IMAGE_TOOL_DELIVERY_FIELDS)


def _external_generation_branch() -> JSONDict:
    return {
        "not": {"anyOf": [{"required": [field]} for field in _EXTERNAL_GENERATION_EXCLUSION]},
        "properties": {
            field: {
                "minimum": IMAGE_TOOL_MIN_DIMENSION,
                "maximum": IMAGE_TOOL_MAX_DIMENSION,
                "multipleOf": IMAGE_TOOL_DIMENSION_MULTIPLE,
            }
            for field in ("width", "height")
        },
    }


def _parameter_schema(name: str, definition: JSONDict) -> JSONDict:
    choices = definition.get("enum", definition.get("choices"))
    if isinstance(choices, list) and choices:
        return {"enum": list(choices)}
    parameter_type = definition.get("type")
    if parameter_type not in ("integer", "float"):
        return {}
    minimum, maximum = read_parameter_bounds(definition, parameter_type, name)
    if minimum is not None and minimum == maximum:
        return {"const": minimum}
    schema: JSONDict = {}
    if minimum is not None:
        schema["minimum"] = minimum
    if maximum is not None:
        schema["maximum"] = maximum
    return schema


def _grid_pixel_branches(size: ImageDimensionGrid) -> list[JSONValue] | None:
    if size.maximum.width * size.maximum.height <= size.maximum_pixels:
        return []
    widths = image_grid_width_range(size)
    if len(widths) > MAXIMUM_IMAGE_TOOL_SCHEMA_BRANCHES:
        return None
    branches: list[JSONValue] = []
    for width in widths:
        maximum_height = min(size.maximum.height, size.maximum_pixels // width)
        maximum_height -= maximum_height % size.alignment.height
        branches.append(
            {"properties": {"width": {"const": width}, "height": {"maximum": maximum_height}}}
        )
    return branches


def _capability_branch(
    tool_properties: Mapping[str, JSONValue], capability: StudioImageToolCapability
) -> JSONDict | None:
    descriptor = capability.operation
    definitions = capability.parameter_definitions
    properties: JSONDict = {}
    forbidden: list[str] = []
    branch: JSONDict = {"properties": properties}
    for field, role in IMAGE_TOOL_PARAMETER_ROLES:
        if field not in tool_properties:
            continue
        name = resolve_semantic_parameter_name(definitions, role)
        definition = definitions.get(name) if name is not None else None
        if not is_json_dict(definition) or not is_request_overridable_parameter(definition):
            forbidden.append(field)
        elif role == "scale_factor" and descriptor.upscale is not None:
            factors = resolve_image_upscale_factors(descriptor, definitions)
            if factors:
                properties[field] = {"enum": list(factors)}
            else:
                forbidden.append(field)
        else:
            properties[field] = _parameter_schema(str(name), definition)
    size = descriptor.size
    if "width" in tool_properties and any(field in properties for field in ("width", "height")):
        if isinstance(size, ImageFixedSizes):
            branch["anyOf"] = [
                {
                    "properties": {
                        axis: {"const": coordinate}
                        for axis, coordinate in (("width", entry.width), ("height", entry.height))
                        if axis in properties
                    }
                }
                for entry in size.sizes
            ]
        else:
            for field, minimum, maximum, alignment in (
                ("width", size.minimum.width, size.maximum.width, size.alignment.width),
                ("height", size.minimum.height, size.maximum.height, size.alignment.height),
            ):
                if field in properties:
                    parameter = properties[field]
                    if is_json_dict(parameter):
                        properties[field] = {
                            "allOf": [
                                parameter,
                                {"minimum": minimum, "maximum": maximum, "multipleOf": alignment},
                            ]
                        }
            pixel_branches = _grid_pixel_branches(size)
            if pixel_branches is None:
                return None
            if pixel_branches:
                branch["anyOf"] = pixel_branches
    if "references" in tool_properties:
        properties["references"] = {
            "minItems": descriptor.references.minimum_count,
            "maxItems": descriptor.references.maximum_count,
        }
    if "mask" in tool_properties:
        if descriptor.mask.mode == "forbidden":
            forbidden.append("mask")
        elif descriptor.mask.mode == "required":
            branch["required"] = ["mask"]
    if forbidden:
        branch["not"] = {"anyOf": [{"required": [field]} for field in forbidden]}
    return branch


def _group_branches(
    tool_properties: Mapping[str, JSONValue],
    capabilities: tuple[StudioImageToolCapability, ...],
    operation: str,
) -> list[tuple[list[str], JSONDict]] | None:
    grouped: dict[str, tuple[list[str], JSONDict]] = {}
    for capability in capabilities:
        if capability.operation.operation != operation:
            continue
        branch = _capability_branch(tool_properties, capability)
        if branch is None:
            return None
        branch_key = serialize_json_compact_stable(branch)
        if branch_key not in grouped:
            grouped[branch_key] = ([], branch)
        models, _ = grouped[branch_key]
        if capability.model not in models:
            models.append(capability.model)
    return list(grouped.values())


def _append_notice(definition: JSONDict, notice: str) -> None:
    description = definition.get("description")
    definition["description"] = (description if isinstance(description, str) else "") + notice


def _project_follow_up_models(
    properties: JSONDict, capabilities: tuple[StudioImageToolCapability, ...] | None
) -> None:
    if capabilities is None:
        return
    follow_up = properties.get("follow_up_upscale")
    fields = follow_up.get("properties") if is_json_dict(follow_up) else None
    model = fields.get("model") if is_json_dict(fields) else None
    if not is_json_dict(model):
        return
    identities = tuple(
        dict.fromkeys(
            entry.model for entry in capabilities if entry.operation.operation == "image_upscale"
        )
    )
    if not identities:
        properties.pop("follow_up_upscale")
    elif len(identities) <= MAXIMUM_IMAGE_TOOL_SCHEMA_BRANCHES:
        model["enum"] = list(identities)
        built_ins = [
            identity for identity in identities if is_built_in_image_universal_id(identity)
        ]
        if built_ins:
            model["description"] = (
                "Select a qualified upscaler from the Studio model catalog. Built-in resize models are "
                f"{', '.join(built_ins)}."
            )


def project_local_image_tool_definition(
    tool_name: str,
    definition: Mapping[str, JSONValue],
    capabilities: tuple[StudioImageToolCapability, ...] | None,
    *,
    local_generation_default: bool | None,
) -> JSONDict:
    projected = copy_json_dict(dict(definition))
    schema = projected.get("input_schema")
    properties = schema.get("properties") if is_json_dict(schema) else None
    if not is_json_dict(schema) or not is_json_dict(properties):
        return projected
    external_generation = tool_name == "generate_image" and local_generation_default is False
    explicit_local_engine = tool_name == "generate_image" and local_generation_default is not True
    if tool_name == "generate_image" and local_generation_default is None:
        _append_notice(
            projected,
            " The configured image engine is invalid. Check TOOLS.MCP.GENERATE_IMAGE.ENGINE.",
        )
    operation = image_tool_operation(tool_name)
    grouped = (
        _group_branches(properties, capabilities, operation) if capabilities is not None else None
    )
    if grouped == []:
        if external_generation:
            for field in _EXTERNAL_GENERATION_EXCLUSION:
                properties.pop(field, None)
            external_dimensions = _external_generation_branch()["properties"]
            if is_json_dict(external_dimensions):
                for field, bounds in external_dimensions.items():
                    dimension = properties.get(field)
                    if is_json_dict(dimension) and is_json_dict(bounds):
                        dimension.update(bounds)
        else:
            _append_notice(projected, _NO_MODEL_NOTICE)
            schema["not"] = {}
        return projected
    _project_follow_up_models(properties, capabilities)
    if "output_size" in properties and "follow_up_upscale" in properties:
        schema["not"] = {"required": list(IMAGE_TOOL_DELIVERY_FIELDS)}
    if tool_name == "generate_image" and "model" in properties:
        if explicit_local_engine and "engine" in properties:
            _append_notice(
                projected,
                " For local SoAI generation, set engine=soai and supply a qualified model.",
            )
        elif not explicit_local_engine:
            _append_notice(
                projected, " Supply a qualified model for the configured local SoAI engine."
            )
    if grouped is None or len(grouped) > MAXIMUM_IMAGE_TOOL_SCHEMA_BRANCHES:
        _append_notice(projected, _UNAVAILABLE_NOTICE if capabilities is None else _UNLISTED_NOTICE)
        grouped = []
    external_branch = _external_generation_branch()
    guidance = properties.get("cfg_scale")
    if is_json_dict(guidance):
        external_properties = external_branch["properties"]
        if external_generation and is_json_dict(external_properties):
            external_properties["cfg_scale"] = copy_json_dict(guidance)
        guidance["minimum"] = IMAGE_TOOL_MIN_LOCAL_GUIDANCE
    branches: list[JSONValue] = []
    for models, branch in grouped:
        branch_properties = branch["properties"]
        if is_json_dict(branch_properties):
            branch_properties["model"] = {"enum": list(models)}
            if explicit_local_engine:
                branch_properties["engine"] = {"const": "soai"}
        if external_generation:
            required = branch.get("required")
            branch["required"] = [
                *(required if isinstance(required, list) else []),
                "model",
                "engine",
            ]
        branches.append(branch)
    if external_generation:
        if not branches:
            branches.append(
                {"required": ["model", "engine"], "properties": {"engine": {"const": "soai"}}}
            )
        branches.append(external_branch)
        schema["dependentRequired"] = {"engine": ["model"], "model": ["engine"]}
    elif tool_name == "generate_image":
        required = schema.get("required")
        schema["required"] = [
            *(required if isinstance(required, list) else []),
            "model",
            *(("engine",) if explicit_local_engine else ()),
        ]
    model_property = properties.get("model")
    if is_json_dict(model_property) and capabilities is not None:
        identities = dict.fromkeys(
            entry.model for entry in capabilities if entry.operation.operation == operation
        )
        if 0 < len(identities) <= MAXIMUM_IMAGE_TOOL_SCHEMA_BRANCHES:
            model_property["enum"] = list(identities)
    if branches:
        schema["anyOf"] = branches
    return projected
