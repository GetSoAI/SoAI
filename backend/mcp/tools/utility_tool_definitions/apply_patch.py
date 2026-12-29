"""SoAI - MCP utility tool definition: apply_patch [backend/mcp/tools/utility_tool_definitions/apply_patch.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.mcp.schema import build_tool_annotation_flags, build_tool_icon_entry
from mcp.tools.icons import ICON_PATCH
from mcp.tools.utility_tool_definitions.code_diffs_schema import build_code_diffs_schema

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("build_apply_patch_tool_definitions",)


def build_apply_patch_tool_definitions() -> dict[str, JSONDict]:
    return {
        "apply_patch": {
            "title": "Apply Patch",
            "description": (
                "Add, update, move, or delete workspace files using a SoAI patch. When guarded, "
                "read existing text targets with read_file or image targets with read_image "
                "first."
            ),
            "icons": [build_tool_icon_entry(ICON_PATCH)],
            "input_schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "input": {
                        "type": "string",
                        "description": (
                            "Wrap directives in *** Begin Patch and *** End Patch. Use *** Add File: path "
                            "with + lines, *** Delete File: path, or *** Update File: path with @@ hunks "
                            "and space/+/- lines. Use *** Move to: path within an update to rename. "
                            "Example:\n*** Begin Patch\n*** Add File: note.txt\n+Hello\n*** End Patch"
                        ),
                    },
                },
                "required": ["input"],
            },
            "output_schema": {
                "type": "object",
                "properties": {
                    "status": {"type": "string"},
                    "added": {"type": "array", "items": {"type": "string"}},
                    "updated": {"type": "array", "items": {"type": "string"}},
                    "deleted": {"type": "array", "items": {"type": "string"}},
                    "moved": {"type": "array", "items": {"type": "object"}},
                    "code_diffs": build_code_diffs_schema(),
                },
            },
            "annotations": build_tool_annotation_flags(destructive=True),
        },
    }
