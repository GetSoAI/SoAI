"""SoAI - Provider projection for WebUI attachment content parts [backend/features/api/runtime/webui_attachments/provider_projection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.files.storage_root_resolution import resolve_managed_files_storage_root
from core.media.vision_animation_budget import VisionAnimationBudget
from core.types.json_value import copy_json_dict_list
from core.workspaces.soai_path_link_codec import SOAI_PATH_TOKEN_PREFIX
from features.api.runtime.webui_attachments.file_projection import (
    project_soai_file_for_provider,
)
from features.api.runtime.webui_attachments.knowledge_projection import (
    project_soai_knowledge_for_provider,
)
from features.api.runtime.webui_attachments.projection_context import (
    WebuiAttachmentProjectionContext,
)
from features.api.runtime.webui_attachments.provider_image_projection import (
    provider_image_encoded_char_limit,
)
from features.api.runtime.webui_attachments.provider_projection_session import (
    ProviderAttachmentProjectionSession,
)
from features.api.runtime.webui_attachments.provider_text_projection_budget import (
    resolve_provider_text_char_budget_for_projection,
)
from features.api.runtime.webui_attachments.provider_video_budget import (
    build_provider_video_allocations,
)
from features.api.runtime.webui_attachments.soai_path_projection import (
    project_soai_path_for_provider,
)
from features.api.runtime.webui_attachments.soai_path_tool_access import (
    resolve_soai_path_tool_access,
)
from features.api.runtime.webui_attachments.unavailable_projection import (
    project_unavailable_attachment_for_provider,
)

if TYPE_CHECKING:
    from core.orchestrator.types import MCPToolContext
    from core.runtime.request_context import RequestContext
    from core.types.json import JSONDict, JSONValue
    from features.agent.runtime.internal_protocols import ProviderMessageProjector
    from features.api.runtime.container.types import ApiDependencies

__all__ = (
    "build_webui_attachment_provider_projector",
    "project_webui_attachments_for_provider",
)


def build_webui_attachment_provider_projector(
    *,
    dependencies: ApiDependencies,
    conv_id: str,
    user_id: int,
    model_id: str | None,
) -> ProviderMessageProjector:
    session = ProviderAttachmentProjectionSession(
        dependencies=dependencies,
        model_id=model_id,
    )

    async def project_provider_messages(
        messages: list[JSONDict],
        *,
        tool_context: MCPToolContext | None = None,
        workspace_path: str | None = None,
        tool_choice: JSONValue = None,
        request_context: RequestContext | None = None,
    ) -> list[JSONDict]:
        return await _project_webui_attachments_with_session(
            dependencies=dependencies,
            conv_id=conv_id,
            user_id=user_id,
            model_id=model_id,
            messages=messages,
            session=session,
            request_context=request_context,
            tool_context=tool_context,
            workspace_path=workspace_path,
            tool_choice=tool_choice,
        )

    return project_provider_messages


def _string(value: JSONValue, *, field: str) -> str:
    if not isinstance(value, str):
        raise ValidationError(f"WebUI attachment projection field '{field}' must be a string.")
    return value


def _append_projected_part(projected_parts: list[JSONDict], part: JSONDict) -> None:
    if part.get("type") != "text":
        projected_parts.append(part)
        return
    text_value = _string(part.get("text"), field="text").strip()
    if not text_value:
        return
    last_part = projected_parts[-1] if projected_parts else None
    if isinstance(last_part, dict) and last_part.get("type") == "text":
        last_text = _string(last_part.get("text"), field="text").strip()
        last_part["text"] = f"{last_text}\n\n{text_value}" if last_text else text_value
        return
    projected_parts.append({"type": "text", "text": text_value})


def _append_projected_parts(projected_parts: list[JSONDict], parts: list[JSONDict]) -> None:
    for part in parts:
        _append_projected_part(projected_parts, part)


async def _project_content_parts(
    context: WebuiAttachmentProjectionContext,
    parts: list[JSONValue],
    *,
    user_input: bool,
    message_index: int,
) -> list[JSONDict]:
    projected_parts: list[JSONDict] = []
    for part_index, part_value in enumerate(parts):
        if not isinstance(part_value, dict):
            raise ValidationError("Message content part must be an object before projection.")
        part = dict(part_value)
        part_type = part.get("type")
        if part_type == "text":
            text = _string(part.get("text"), field="text")
            if user_input and SOAI_PATH_TOKEN_PREFIX in text:
                raise ValidationError(
                    "Provider-bound WebUI message contains an unresolved SoAI path token.",
                )
            if text.strip():
                _append_projected_part(projected_parts, {"type": "text", "text": text})
            continue
        if part_type == "soai_path":
            _append_projected_parts(
                projected_parts,
                await project_soai_path_for_provider(
                    context,
                    part=part,
                    video_allocation=context.video_allocations.get((message_index, part_index)),
                ),
            )
            continue
        if part_type == "soai_file":
            _append_projected_parts(
                projected_parts,
                await project_soai_file_for_provider(
                    context,
                    part=part,
                    video_allocation=context.video_allocations.get((message_index, part_index)),
                ),
            )
            continue
        if part_type == "soai_knowledge":
            _append_projected_parts(
                projected_parts,
                await project_soai_knowledge_for_provider(context, part=part),
            )
            continue
        unavailable_projection = project_unavailable_attachment_for_provider(part)
        if unavailable_projection is not None:
            _append_projected_part(projected_parts, unavailable_projection)
            continue
        if isinstance(part_type, str) and part_type.startswith("soai_"):
            raise ValidationError("Provider-bound WebUI message contains WebUI attachment content.")
        projected_parts.append(part)
    return projected_parts


async def _project_message(
    context: WebuiAttachmentProjectionContext,
    message: JSONDict,
    message_index: int,
) -> JSONDict:
    projected = dict(message)
    content = projected.get("content")
    user_input = message.get("role") == "user"
    if isinstance(content, str):
        if user_input and SOAI_PATH_TOKEN_PREFIX in content:
            raise ValidationError(
                "Provider-bound WebUI message contains an unresolved SoAI path token.",
            )
        return projected
    if isinstance(content, list):
        projected["content"] = await _project_content_parts(
            context,
            list(content),
            user_input=user_input,
            message_index=message_index,
        )
    return projected


def _assert_no_residual_webui_attachments(messages: list[JSONDict]) -> None:
    for message in messages:
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for part in content:
            if not isinstance(part, dict) or not isinstance(part.get("type"), str):
                raise ValidationError("Provider-bound message contains an invalid content part.")
            residual_type = part.get("type")
            if isinstance(residual_type, str) and residual_type.startswith("soai_"):
                raise ValidationError(
                    "Provider-bound WebUI message contains WebUI attachment content.",
                )


async def project_webui_attachments_for_provider(
    *,
    dependencies: ApiDependencies,
    conv_id: str,
    user_id: int,
    model_id: str | None,
    messages: list[JSONDict],
    tool_context: MCPToolContext | None = None,
    workspace_path: str | None = None,
    tool_choice: JSONValue = None,
    request_context: RequestContext | None = None,
) -> list[JSONDict]:
    return await _project_webui_attachments_with_session(
        request_context=request_context,
        dependencies=dependencies,
        conv_id=conv_id,
        user_id=user_id,
        model_id=model_id,
        messages=messages,
        tool_context=tool_context,
        workspace_path=workspace_path,
        tool_choice=tool_choice,
        session=ProviderAttachmentProjectionSession(
            dependencies=dependencies,
            model_id=model_id,
        ),
    )


async def _project_webui_attachments_with_session(
    *,
    dependencies: ApiDependencies,
    request_context: RequestContext | None,
    conv_id: str,
    user_id: int,
    model_id: str | None,
    messages: list[JSONDict],
    session: ProviderAttachmentProjectionSession,
    tool_context: MCPToolContext | None,
    workspace_path: str | None,
    tool_choice: JSONValue,
) -> list[JSONDict]:
    vision_supported = await session.vision_supported()
    soai_path_tool_access = None
    if tool_context is not None and workspace_path:
        soai_path_tool_access = resolve_soai_path_tool_access(
            messages=messages,
            tool_context=tool_context,
            workspace_path=workspace_path,
            tool_choice=tool_choice,
            parser_registry_factory=dependencies.parser_registry_factory,
        )
    provider_text_char_budget = await resolve_provider_text_char_budget_for_projection(
        dependencies=dependencies,
        model_id=model_id,
        messages=messages,
        vision_supported=vision_supported,
        soai_path_tool_access=soai_path_tool_access,
    )
    context = WebuiAttachmentProjectionContext(
        request_context=request_context,
        dependencies=dependencies,
        conv_id=conv_id,
        user_id=user_id,
        vision_supported=vision_supported,
        animation_budget=VisionAnimationBudget(
            remaining_encoded_chars=provider_image_encoded_char_limit(dependencies.config)
        ),
        soai_path_tool_access=soai_path_tool_access,
        storage_root=resolve_managed_files_storage_root(dependencies.config, dependencies.files),
        provider_text_char_budget=provider_text_char_budget,
        video_session=session,
        video_allocations=(
            build_provider_video_allocations(messages, session.video_settings)
            if vision_supported
            else {}
        ),
    )
    projected = [
        await _project_message(context, message, message_index)
        for message_index, message in enumerate(messages)
    ]
    _assert_no_residual_webui_attachments(projected)
    return copy_json_dict_list(projected)
