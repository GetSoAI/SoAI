"""SoAI - Local Convert File tool schema [backend/mcp/tools/utility_tool_definitions/convert_file.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.mcp.schema import build_tool_annotation_flags, build_tool_icon_entry
from mcp.tools.icons import ICON_CONVERT
from mcp.tools.utility_tool_definitions.read_image import build_saved_image_identity_schema
from mcp.tools.utility_tool_definitions.workspace_path_schema import (
    build_workspace_file_path_schema,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("build_convert_file_tool_definitions",)


def build_convert_file_tool_definitions() -> dict[str, JSONDict]:
    return {
        "convert_file": {
            "title": "Convert File",
            "description": (
                "Inspect or convert a workspace file or your uploaded file with local SoAI "
                "converters. Inspect without a source to list supported pairs. Plan checks "
                "the requested pair and destination and reports possible losses that need consent. "
                "Convert returns after its new file "
                "is verified and saved. Register takes file_path for a workspace file or "
                "studio_task for a saved Studio image. It stores a verified "
                "copy in your SoAI files for mail attachments. Pass its file_id to "
                "mail_message_compose. Existing files are never overwritten."
            ),
            "icons": [build_tool_icon_entry(ICON_CONVERT)],
            "input_schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["inspect", "plan", "convert", "register"],
                        "default": "convert",
                    },
                    "file_path": build_workspace_file_path_schema(
                        description="Workspace-relative source. Supply one file_path or file_id."
                    ),
                    "studio_task": build_saved_image_identity_schema(),
                    "file_id": {"type": "string", "description": "ID of a file you uploaded."},
                    "target_format": {
                        "type": "string",
                        "description": "A supported format key from inspect, required for plan and convert. Use original for a verified copy of the input bytes.",
                    },
                    "output_path": build_workspace_file_path_schema(
                        description="Optional workspace-relative destination with a matching extension."
                    ),
                    "options": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "allow_metadata_loss": {
                                "type": "boolean",
                                "default": False,
                                "description": "Consent to the possible source losses reported by plan for this conversion.",
                            },
                            "sample_rate_hz": {
                                "type": "integer",
                                "minimum": 1,
                                "description": "Audio sample rate. Omit to keep the source rate.",
                            },
                            "channels": {
                                "type": "integer",
                                "enum": [1, 2],
                                "description": "Audio channel count. Omit to keep the source count.",
                            },
                            "bitrate_kbps": {"type": "integer", "minimum": 1},
                            "video_codec": {"type": "string", "enum": ["h264", "hevc", "vp9"]},
                            "width": {
                                "type": "integer",
                                "minimum": 1,
                                "description": "Image or video width in pixels. If omitted with a height, derive it from the source aspect ratio.",
                            },
                            "height": {
                                "type": "integer",
                                "minimum": 1,
                                "description": "Image or video height in pixels. If omitted with a width, derive it from the source aspect ratio.",
                            },
                            "image_quality": {
                                "type": "integer",
                                "minimum": 1,
                                "maximum": 10,
                                "description": "Image encoder quality level, or PNG compression level. Omit for the format default.",
                            },
                            "pdf_page": {
                                "type": "integer",
                                "minimum": 1,
                                "description": "Page number for a PDF image. Required for a PDF with multiple pages.",
                            },
                            "pdf_dpi": {
                                "type": "integer",
                                "minimum": 36,
                                "maximum": 300,
                                "description": "Rendering DPI for a PDF page image. Defaults to 144.",
                            },
                            "worksheet": {
                                "type": "string",
                                "description": "Exact worksheet name for XLSX or ODS table export. Required for a workbook with multiple sheets.",
                            },
                            "subtitle_track": {
                                "type": "integer",
                                "minimum": 1,
                                "description": "One-based subtitle track number for a video-to-subtitle conversion. Required when the source has multiple subtitle tracks.",
                            },
                        },
                    },
                },
            },
            "annotations": build_tool_annotation_flags(destructive=True),
        }
    }
