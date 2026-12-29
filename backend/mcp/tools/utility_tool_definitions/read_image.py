"""SoAI - MCP utility tool definition: read_image [backend/mcp/tools/utility_tool_definitions/read_image.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.mcp.schema import build_tool_annotation_flags, build_tool_icon_entry
from mcp.tools.icons import ICON_IMAGE
from mcp.tools.utility_tool_definitions.workspace_path_schema import (
    build_workspace_file_path_schema,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("build_read_image_tool_definitions", "build_saved_image_identity_schema")


def build_saved_image_identity_schema() -> JSONDict:
    return {
        "type": "object",
        "additionalProperties": False,
        "description": "Identify the saved Studio image with its task_id and zero-based output_index.",
        "required": ["task_id", "output_index"],
        "properties": {
            "task_id": {"type": "string", "minLength": 1},
            "output_index": {"type": "integer", "minimum": 0},
        },
    }


def _frame_properties() -> JSONDict:
    return {
        "content_type": {"type": "string"},
        "image_base64": {"type": "string"},
        "size_bytes": {"type": "integer"},
        "encoded_chars": {"type": "integer"},
        "width": {"type": "integer"},
        "height": {"type": "integer"},
        "frame_index": {"type": "integer"},
        "duration_ms": {"type": ["number", "null"]},
        "timestamp_ms": {"type": ["number", "null"]},
        "prepared_sha256": {"type": "string"},
        "has_alpha": {"type": "boolean"},
        "transformations": {"type": "array", "items": {"type": "string"}},
        "prepared_orientation": {"type": "integer", "const": 1},
    }


def _resize_schema() -> JSONDict:
    return {
        "type": "object",
        "additionalProperties": False,
        "minProperties": 1,
        "maxProperties": 1,
        "description": "Exactly one target dimension; the other preserves the source aspect ratio.",
        "properties": {side: {"type": "integer", "minimum": 1} for side in ("width", "height")},
    }


def build_read_image_tool_definitions() -> dict[str, JSONDict]:
    return {
        "read_image": {
            "title": "Read Image",
            "description": (
                "Inspect a workspace image or a verified saved Studio output. Supply exactly "
                "one of file_path or studio_task. Use read_document for OCR."
            ),
            "icons": [build_tool_icon_entry(ICON_IMAGE)],
            "input_schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "crop": {
                        "type": "object",
                        "additionalProperties": False,
                        "description": "Rectangle in the oriented source; crop is applied before resize.",
                        "properties": {
                            "x": {"type": "integer", "minimum": 0},
                            "y": {"type": "integer", "minimum": 0},
                            "width": {"type": "integer", "minimum": 1},
                            "height": {"type": "integer", "minimum": 1},
                        },
                        "required": ["x", "y", "width", "height"],
                    },
                    "resize": _resize_schema(),
                    "frame_indices": {
                        "type": "array",
                        "items": {"type": "integer", "minimum": 0, "maximum": 999},
                        "minItems": 1,
                        "maxItems": 12,
                        "uniqueItems": True,
                        "description": "Strictly increasing source animation frame indices.",
                    },
                    "background": {"type": "string", "enum": ["white", "black"]},
                    "studio_task": build_saved_image_identity_schema(),
                    "file_path": build_workspace_file_path_schema(
                        description="Path to an image under workspace_path (or an absolute path within it).",
                    ),
                },
            },
            "output_schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    **_frame_properties(),
                    "source_sha256": {"type": "string"},
                    "source_orientation": {"type": "integer"},
                    "additional_frames": {
                        "type": "array",
                        "maxItems": 11,
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "properties": _frame_properties(),
                            "required": list(_frame_properties()),
                        },
                    },
                    "exif": {
                        "type": "object",
                        "description": "Bounded untrusted source EXIF with extraction status and omission counts.",
                    },
                    "animation": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "outcome": {
                                "type": "string",
                                "enum": ["complete", "sampled", "degraded"],
                            },
                            "source_frame_count": {"type": "integer"},
                            "selected_frame_indices": {
                                "type": "array",
                                "items": {"type": "integer"},
                            },
                            "omitted_frame_indices": {
                                "type": "array",
                                "items": {"type": "integer"},
                                "description": "All source frame indices absent from this result, including unsampled frames and selected frames that failed.",
                            },
                            "failed_frame_indices": {
                                "type": "array",
                                "items": {"type": "integer"},
                                "description": "Selected source frame indices that could not be prepared.",
                            },
                        },
                        "required": [
                            "outcome",
                            "source_frame_count",
                            "selected_frame_indices",
                            "omitted_frame_indices",
                        ],
                    },
                    "studio_task": {"type": "object"},
                    "sha256": {"type": "string"},
                    "path": {"type": "string"},
                    "source_size_bytes": {"type": "integer"},
                    "source_mime_type": {
                        "type": ["string", "null"],
                        "description": "Verified original image MIME. Use this when describing the source file's format.",
                    },
                    "source_width": {"type": "integer"},
                    "source_height": {"type": "integer"},
                },
                "required": [
                    "path",
                    "content_type",
                    "image_base64",
                    "size_bytes",
                    "source_size_bytes",
                    "source_mime_type",
                    "encoded_chars",
                    "width",
                    "height",
                    "source_width",
                    "source_height",
                ],
            },
            "annotations": build_tool_annotation_flags(read_only=True, idempotent=True),
        },
    }
