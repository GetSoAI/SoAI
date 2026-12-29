"""SoAI - Local image tool operation authority [backend/core/studio/tool_operations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError

if TYPE_CHECKING:
    from core.media.image_contracts import ImageOperation

__all__ = ("IMAGE_TOOL_PARAMETER_ROLES", "LOCAL_IMAGE_TOOL_NAMES", "image_tool_operation")

_GENERATE_IMAGE_TOOL = "generate_image"
_EDIT_IMAGE_TOOL = "edit_image"
_UPSCALE_IMAGE_TOOL = "upscale_image"
LOCAL_IMAGE_TOOL_NAMES = frozenset((_GENERATE_IMAGE_TOOL, _EDIT_IMAGE_TOOL, _UPSCALE_IMAGE_TOOL))
IMAGE_TOOL_PARAMETER_ROLES = (
    ("width", "width"),
    ("height", "height"),
    ("steps", "num_inference_steps"),
    ("cfg_scale", "guidance_scale"),
    ("seed", "image_seed"),
    ("negative_prompt", "negative_prompt"),
    ("strength", "strength"),
    ("scale_factor", "scale_factor"),
)


def image_tool_operation(tool_name: str) -> ImageOperation:
    if tool_name == _GENERATE_IMAGE_TOOL:
        return "image_generation"
    if tool_name == _EDIT_IMAGE_TOOL:
        return "image_edit"
    if tool_name == _UPSCALE_IMAGE_TOOL:
        return "image_upscale"
    raise ValidationError("Unknown local image tool identity.")
