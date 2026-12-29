"""SoAI - MCP utility tool: read_image [backend/mcp/tools/read_image.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from contextvars import copy_context
from typing import TYPE_CHECKING

from core.concurrency.cancellation import CancellationToken
from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import ConfigurationError, SecurityError, SoAIError
from core.files.image_candidates import is_supported_image_candidate
from core.mcp.argument_validation import (
    require_no_unknown_keys,
    require_non_empty_string_value,
)
from core.media.vision_image_payload import vision_inspection_payload
from core.media.vision_image_policy import register_prepared_vision_policies
from core.media.vision_preparation_async import prepare_vision_image_async
from core.state.access import AccessAction
from core.tasks.identifiers import require_task_id
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from core.types.json import is_json_dict
from core.validation.strict_numbers import require_non_negative_int_strict
from mcp.tools.access_control import require_tool_action
from mcp.tools.argument_runtime import resolve_tool_request_context
from mcp.tools.error import (
    MCPToolError,
    build_invalid_params_error,
    get_arg,
    tool_error_from_soai_error,
)
from mcp.tools.file_guard import record_file_read_with_signature
from mcp.tools.file_stable_snapshot import StableFileSnapshot, read_stable_file_snapshot
from mcp.tools.read_image_arguments import resolve_read_image_options
from mcp.tools.read_image_config import resolve_read_image_config

if TYPE_CHECKING:
    from core.studio.artifact_refresh import StudioArtifactSnapshot
    from core.types.json import JSONDict, JSONValue
    from mcp.tools.internal_protocols import MCPUtilityToolsProtocol

__all__ = ("read_saved_image", "tool_read_image")

_ALLOWED_KEYS: frozenset[str] = frozenset(
    ("file_path", "studio_task", "crop", "resize", "frame_indices", "background")
)


def _require_only_allowed_keys(arguments: JSONDict) -> None:
    require_no_unknown_keys(
        arguments,
        _ALLOWED_KEYS,
        build_error=build_invalid_params_error,
        message=lambda unknown_keys: f"Unknown argument(s) for read_image: {', '.join(unknown_keys)}. Supported keys: file_path, studio_task, crop, resize, frame_indices, background.",
    )


async def read_saved_image(
    utility_tools: MCPUtilityToolsProtocol,
    saved_identity: JSONValue,
    *,
    tool_name: str,
    user_id: int,
    maximum_bytes: int,
    timeout: float = LOCAL_IO_TIMEOUT_SEC,
) -> StudioArtifactSnapshot:
    if not is_json_dict(saved_identity) or set(saved_identity) != {"task_id", "output_index"}:
        raise MCPToolError(-32602, "studio_task requires task_id and output_index.")
    task_id = require_task_id(
        saved_identity["task_id"], error_message="Invalid saved image task identity."
    )
    index = require_non_negative_int_strict(
        saved_identity["output_index"], error_message="Invalid saved image output index."
    )
    if utility_tools.studio is None:
        raise MCPToolError(-32603, "Saved image services are unavailable. Retry after startup.")
    context = resolve_tool_request_context(utility_tools, tool_name=tool_name)
    if context.user_id != user_id:
        raise SecurityError("Saved image inspection user differs from its authenticated owner.")
    return await utility_tools.studio.artifacts.read(
        task_id,
        index,
        context=context,
        timeout=min(timeout, LOCAL_IO_TIMEOUT_SEC),
        maximum_bytes=maximum_bytes,
    )


async def tool_read_image(utility_tools: MCPUtilityToolsProtocol, arguments: JSONDict) -> JSONDict:
    _require_only_allowed_keys(arguments)
    if ("file_path" in arguments) == ("studio_task" in arguments):
        raise MCPToolError(-32602, "Provide exactly one of file_path or studio_task.")
    try:
        limits = resolve_read_image_config(utility_tools.config)
    except ConfigurationError as exception:
        raise MCPToolError(-32603, str(exception)) from exception
    try:
        options = resolve_read_image_options(arguments, limits)
    except SoAIError as exception:
        raise tool_error_from_soai_error(exception, redact_unclassified=True) from exception
    snapshot = None
    saved_identity = None
    saved_sha256 = None
    if "studio_task" in arguments:
        saved_identity = arguments["studio_task"]
        user_id = await require_tool_action(
            utility_tools, action=AccessAction.FILE_EXPLORER_READ, tool_name="read_image"
        )
        artifact = await read_saved_image(
            utility_tools,
            saved_identity,
            tool_name="read_image",
            user_id=user_id,
            maximum_bytes=limits.max_source_bytes,
        )
        source_data = artifact.image_bytes
        source_mime_type = artifact.content_type
        source_path = artifact.workspace_path
        saved_sha256 = artifact.sha256
    else:
        normalized_file_path = require_non_empty_string_value(
            get_arg(arguments, "file_path"),
            build_error=build_invalid_params_error,
            type_message="file_path must be a non-empty string",
            empty_message="file_path must be a non-empty string",
        )

        def read_source() -> StableFileSnapshot:
            return read_stable_file_snapshot(
                utility_tools,
                normalized_file_path,
                max_bytes=limits.max_source_bytes,
                description="file_path",
            )

        read_context = copy_context()
        snapshot = await run_joined_thread_call(
            read_context.run,
            read_source,
            task_name="read-image-source",
            pool=utility_tools.file_content_pool,
            admission_deadline=deadline_after(LOCAL_IO_TIMEOUT_SEC),
            retain_resources_until_complete=True,
        )
        source_data = snapshot.data
        source_mime_type = snapshot.detected_mime_type or "application/octet-stream"
        source_path = snapshot.resolved_path
        if snapshot.exceeded_max_bytes:
            raise MCPToolError(
                -32602,
                "Image source exceeds TOOLS.MCP.READ_IMAGE.MAX_SOURCE_BYTES. Select a smaller image or increase the configured source limit.",
            )
        if not is_supported_image_candidate(path=source_path, content_type=source_mime_type):
            raise MCPToolError(-32602, "file is not a supported image candidate")

    preparation_deadline = deadline_after(30)
    try:
        prepared = await prepare_vision_image_async(
            source_data,
            options,
            resources=utility_tools.vision_preparation,
            cancellation=CancellationToken("read-image"),
            deadline=preparation_deadline,
        )
        result = await run_joined_thread_call(
            vision_inspection_payload,
            prepared,
            task_name="read-image-inspection-payload",
            pool=utility_tools.vision_preparation.pool,
            admission_deadline=preparation_deadline,
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        )
    except SoAIError as exception:
        raise tool_error_from_soai_error(exception, redact_unclassified=True) from exception
    if snapshot is not None:
        owner_key = utility_tools.runtime_sessions.current_owner_key()
        files_state = utility_tools.runtime_sessions.get_or_create_workspace_state(owner_key)
        record_file_read_with_signature(files_state, snapshot.resolved_path, snapshot.signature)
    preparation_context = utility_tools.active_request_context.get(None)
    register_prepared_vision_policies(
        preparation_context.vision_image_policies if preparation_context is not None else None,
        prepared,
        options,
        encoded_allowances=(
            preparation_context.vision_encoded_allowances
            if preparation_context is not None
            else None
        ),
    )
    result["path"] = source_path
    if saved_identity is not None:
        result["studio_task"] = saved_identity
        result["sha256"] = saved_sha256
    return result
