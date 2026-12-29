"""SoAI - Tool eligibility for provider workspace attachments [backend/features/api/runtime/webui_attachments/soai_path_tool_access.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.files.content_types import content_type_extension, content_type_is_text
from core.files.document_type_detection import extract_extension
from core.files.image_candidates import is_supported_image_candidate
from core.mcp.tool_choice import normalize_tool_choice
from core.openai.message_content_parts import iter_message_content_parts
from features.api.runtime.webui_attachments.projection_context import SoaiPathToolAccess

if TYPE_CHECKING:
    from core.files.protocols import FileParserRegistryFactoryProtocol
    from core.orchestrator.types import MCPToolContext
    from core.types.json import JSONDict, JSONValue

__all__ = ("resolve_soai_path_tool_access", "resolve_soai_path_reader")

_WORKSPACE_READ_TOOLS = frozenset(
    ("read_file", "read_image", "read_video", "read_document", "list_dir")
)


def resolve_soai_path_tool_access(
    *,
    messages: list[JSONDict],
    tool_context: MCPToolContext | None,
    workspace_path: str | None,
    tool_choice: JSONValue,
    parser_registry_factory: FileParserRegistryFactoryProtocol,
) -> SoaiPathToolAccess | None:
    if (
        tool_context is None
        or not workspace_path
        or not any(part.get("type") == "soai_path" for part in iter_message_content_parts(messages))
    ):
        return None
    choice_mode, function_name = normalize_tool_choice(tool_choice)
    if choice_mode == "none":
        return None
    names = frozenset(
        name
        for name in _WORKSPACE_READ_TOOLS
        if (function_name is None or name == function_name)
        and (entry := tool_context.tool_map.get(name)) is not None
        and entry.get("server_id") is None
        and (tool_context.visible_tool_names is None or name in tool_context.visible_tool_names)
    )
    if not names:
        return None
    return SoaiPathToolAccess(
        workspace_path=workspace_path,
        tool_names=names,
        document_extensions=(
            frozenset(parser_registry_factory()) if "read_document" in names else frozenset()
        ),
    )


def resolve_soai_path_reader(access: SoaiPathToolAccess, part: JSONDict) -> str | None:
    if part.get("entry_type") == "folder":
        return "list_dir" if "list_dir" in access.tool_names else None
    if part.get("entry_type") != "file":
        return None
    preview_type = part.get("preview_type")
    mime_value = part.get("mime_type")
    mime_type = mime_value if isinstance(mime_value, str) else None
    title = str(part.get("title") or "")
    extension = extract_extension(title)
    if "read_file" in access.tool_names and (
        part.get("size_bytes") == 0 or content_type_is_text(mime_type)
    ):
        return "read_file"
    if (
        "read_image" in access.tool_names
        and preview_type == "image"
        and is_supported_image_candidate(path=title, content_type=mime_type)
    ):
        return "read_image"
    if "read_video" in access.tool_names and preview_type == "video":
        return "read_video"
    if "read_document" in access.tool_names and (
        extension in access.document_extensions
        or content_type_extension(mime_type) in access.document_extensions
    ):
        return "read_document"
    return None
