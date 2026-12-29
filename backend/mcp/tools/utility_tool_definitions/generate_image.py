"""SoAI - MCP utility tool definition: generate_image [backend/mcp/tools/utility_tool_definitions/generate_image.py]"""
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
from core.mcp.schema import build_tool_annotation_flags, build_tool_icon_entry
from core.validation.javascript_integer import JAVASCRIPT_SAFE_INTEGER_MAX
from mcp.tools.icons import ICON_IMAGE
from mcp.tools.utility_tool_definitions.read_image import build_saved_image_identity_schema

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("build_generate_image_tool_definitions", "build_image_operation_tool_definitions")


def _image_delivery_size() -> JSONDict:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["width", "height"],
        "properties": {
            field: {"type": "integer", "minimum": 1, "maximum": JAVASCRIPT_SAFE_INTEGER_MAX}
            for field in ("width", "height")
        },
    }


def _image_seed_property() -> JSONDict:
    return {
        "type": "integer",
        "minimum": 0,
        "maximum": IMAGE_TOOL_MAX_SEED,
        "description": "Optional deterministic generation seed.",
    }


def _image_synthesis_properties(*, edit: bool) -> JSONDict:
    native_size = (
        "in pixels for the selected local edit model. Use output_size for the exact final size."
        if edit
        else f"in pixels. Omit for the local model setting or the configured external generation size. External engines require {IMAGE_TOOL_MIN_DIMENSION} to {IMAGE_TOOL_MAX_DIMENSION} in steps of {IMAGE_TOOL_DIMENSION_MULTIPLE}."
    )
    output_size = (
        "Exact final edit size using built-in resizing. Use this field or follow_up_upscale."
        if edit
        else "Local SoAI final size using built-in resizing. Width and height at the top level select the native model size. Use this field or follow_up_upscale."
    )
    follow_up = (
        "Select an upscaler model for the edit. Omit output_size to deliver the original dimensions of the first reference."
        if edit
        else "Local SoAI model upscale followed by built-in delivery resizing as needed. Select a specific upscaler and supply the desired final size. Native dimensions are optional."
    )
    return {
        "prompt": {
            "type": "string",
            "minLength": 1,
            "maxLength": IMAGE_TOOL_MAX_TEXT_LENGTH,
            "description": "English image prompt, from 1 to 2000 characters.",
        },
        "negative_prompt": {
            "type": "string",
            "maxLength": IMAGE_TOOL_MAX_TEXT_LENGTH,
            "description": "Optional English negative prompt.",
        },
        **{
            field: {
                "type": "integer",
                "minimum": 1,
                "maximum": JAVASCRIPT_SAFE_INTEGER_MAX,
                "description": f"Native model {field} {native_size}",
            }
            for field in ("width", "height")
        },
        "output_size": {**_image_delivery_size(), "description": output_size},
        "follow_up_upscale": {
            "type": "object",
            "additionalProperties": False,
            "required": ["model"] if edit else ["model", "output_size"],
            "properties": {
                "model": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 1024,
                    "description": "Select a qualified upscaler from the Studio model catalog.",
                },
                "output_size": _image_delivery_size(),
            },
            "description": follow_up,
        },
        "steps": {
            "type": "integer",
            "minimum": 1,
            "maximum": IMAGE_TOOL_MAX_STEPS,
            "description": "Optional generation step count.",
        },
        "cfg_scale": {
            "type": "number",
            "minimum": IMAGE_TOOL_MIN_LOCAL_GUIDANCE if edit else IMAGE_TOOL_MIN_EXTERNAL_GUIDANCE,
            "maximum": IMAGE_TOOL_MAX_GUIDANCE,
            "description": "Optional classifier-free guidance scale.",
        },
        "seed": _image_seed_property(),
    }


def _image_tool_definition(
    title: str, description: str, required: list[str], properties: JSONDict
) -> JSONDict:
    return {
        "title": title,
        "description": description,
        "icons": [build_tool_icon_entry(ICON_IMAGE)],
        "input_schema": {
            "type": "object",
            "additionalProperties": False,
            "required": required,
            "properties": properties,
        },
        "output_schema": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "provider",
                "content_type",
                "size_bytes",
                "width",
                "height",
                "elapsed_ms",
            ],
            "anyOf": [
                {"required": ["image_base64"]},
                {"required": ["studio_task", "inline_unavailable"]},
            ],
            "properties": {
                "studio_task": build_saved_image_identity_schema(),
                "inline_unavailable": {"type": "object"},
                "inspection": {"type": "object"},
                "workspace_path": {"type": "string"},
                "sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
                "provider": {"type": "string"},
                "content_type": {
                    "type": "string",
                    "enum": ["image/jpeg", "image/png", "image/webp"],
                },
                "image_base64": {"type": "string"},
                "size_bytes": {"type": "integer"},
                "width": {"type": "integer"},
                "height": {"type": "integer"},
                "seed": {"type": "integer"},
                "actual_seed": {
                    "type": "string",
                    "pattern": "^(0|-?[1-9][0-9]*)$",
                    "maxLength": 21,
                },
                "elapsed_ms": {"type": "integer"},
            },
        },
        "annotations": {
            **build_tool_annotation_flags(open_world=True),
            "requiresApprovalHint": True,
        },
    }


def build_generate_image_tool_definitions() -> dict[str, JSONDict]:
    return {
        "generate_image": _image_tool_definition(
            "Generate Image",
            (
                "Generate an image from an English prompt using the configured engine, such as "
                "ComfyUI. Set dimensions for the requested aspect ratio (e.g. 16:9). Requires approval."
            ),
            ["prompt"],
            {
                "engine": {
                    "type": "string",
                    "enum": ["soai"],
                    "description": "Set to soai to use a local model through the API. Omit for the configured engine.",
                },
                "model": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 1024,
                    "description": "Qualified model from the SoAI catalog. Required for local generation; omit for external engines.",
                },
                **_image_synthesis_properties(edit=False),
            },
        ),
    }


def build_image_operation_tool_definitions() -> dict[str, JSONDict]:
    definitions: dict[str, JSONDict] = {}
    for tool_name, title, description in (
        (
            "edit_image",
            "Edit Image",
            (
                "Edit an image or generate a scene from ordered workspace references with a "
                "compatible local SoAI model. For a saved revision, put that output first, retain "
                "identity or style references, and identify it with source_output. Originals are "
                "preserved. Omit dimensions to deliver the first reference's original size. "
                "Supply output_size for an exact custom final size. Requires approval."
            ),
        ),
        (
            "upscale_image",
            "Upscale Image",
            "Upscale a workspace image with a qualified local SoAI model to explicit target dimensions. Supply source_output when upscaling a saved Studio result. Originals are preserved. This requires approval.",
        ),
    ):
        reference: JSONDict = {
            "type": "object",
            "additionalProperties": False,
            "required": ["workspace_path"],
            "properties": {
                "workspace_path": {"type": "string", "minLength": 1},
                "expected_sha256": {
                    "type": "string",
                    "pattern": "^[0-9a-f]{64}$",
                },
            },
        }
        source_output: JSONDict = {
            "type": "object",
            "additionalProperties": False,
            "description": "Identify the saved Studio source with its task_id and zero-based index.",
            "required": ["task_id", "index"],
            "properties": {
                "task_id": {"type": "string", "minLength": 1},
                "index": {"type": "integer", "minimum": 0, "maximum": 9},
            },
        }
        local_model: JSONDict = {
            "type": "string",
            "minLength": 1,
            "maxLength": 1024,
            "description": "Required SoAI model catalog identity. Select a model supporting this operation through the model catalog API.",
        }
        if tool_name == "edit_image":
            properties: JSONDict = {
                "model": local_model,
                **_image_synthesis_properties(edit=True),
                "references": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 16,
                    "items": reference,
                },
                "mask": reference,
                "strength": {"type": "number", "minimum": 0, "maximum": 1},
                "source_output": source_output,
            }
            required = ["model", "prompt", "references"]
        else:
            properties = {
                "model": local_model,
                "source": reference,
                "target": _image_delivery_size(),
                "scale_factor": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": JAVASCRIPT_SAFE_INTEGER_MAX,
                },
                "seed": _image_seed_property(),
                "source_output": source_output,
            }
            required = ["model", "source", "target"]
        definitions[tool_name] = _image_tool_definition(title, description, required, properties)
    return definitions
