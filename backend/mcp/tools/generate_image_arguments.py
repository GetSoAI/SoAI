"""SoAI - Shared image tool argument bounds and parsing [backend/mcp/tools/generate_image_arguments.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.mcp.image_tool_parameters import (
    IMAGE_TOOL_DIMENSION_MULTIPLE,
    IMAGE_TOOL_MAX_DIMENSION,
    IMAGE_TOOL_MAX_GUIDANCE,
    IMAGE_TOOL_MAX_SEED,
    IMAGE_TOOL_MAX_STEPS,
    IMAGE_TOOL_MAX_TEXT_LENGTH,
    IMAGE_TOOL_MIN_DIMENSION,
    IMAGE_TOOL_MIN_EXTERNAL_GUIDANCE,
    IMAGE_TOOL_MIN_LOCAL_GUIDANCE,
)
from mcp.tools.argument_fields import optional_bounded_string, require_bounded_string
from mcp.tools.argument_scalars import parse_optional_int_strict, parse_optional_number_strict
from mcp.tools.error import MCPToolError
from mcp.tools.generate_image_types import ImageGenerationArguments

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "parse_generate_image_arguments",
    "require_image_tool_dimension_alignment",
)


def require_image_tool_dimension_alignment(value: int, *, field: str) -> int:
    if value % IMAGE_TOOL_DIMENSION_MULTIPLE != 0:
        raise MCPToolError(
            -32602, f"{field} must be a multiple of {IMAGE_TOOL_DIMENSION_MULTIPLE}."
        )
    return value


def _parse_dimension(value: JSONValue, *, field: str) -> int | None:
    parsed = parse_optional_int_strict(
        value,
        field_name=field,
        min_value=IMAGE_TOOL_MIN_DIMENSION,
        max_value=IMAGE_TOOL_MAX_DIMENSION,
    )
    return (
        require_image_tool_dimension_alignment(parsed, field=field) if parsed is not None else None
    )


def parse_generate_image_arguments(
    arguments: JSONDict, *, local: bool = False
) -> ImageGenerationArguments:
    return ImageGenerationArguments(
        prompt=require_bounded_string(
            arguments.get("prompt"), field="prompt", max_length=IMAGE_TOOL_MAX_TEXT_LENGTH
        ),
        negative_prompt=optional_bounded_string(
            arguments.get("negative_prompt"),
            field="negative_prompt",
            max_length=IMAGE_TOOL_MAX_TEXT_LENGTH,
        ),
        width=None if local else _parse_dimension(arguments.get("width"), field="width"),
        height=None if local else _parse_dimension(arguments.get("height"), field="height"),
        seed=parse_optional_int_strict(
            arguments.get("seed"), field_name="seed", min_value=0, max_value=IMAGE_TOOL_MAX_SEED
        ),
        steps=parse_optional_int_strict(
            arguments.get("steps"), field_name="steps", min_value=1, max_value=IMAGE_TOOL_MAX_STEPS
        ),
        cfg_scale=parse_optional_number_strict(
            arguments.get("cfg_scale"),
            field_name="cfg_scale",
            min_value=IMAGE_TOOL_MIN_LOCAL_GUIDANCE if local else IMAGE_TOOL_MIN_EXTERNAL_GUIDANCE,
            max_value=IMAGE_TOOL_MAX_GUIDANCE,
        ),
    )
