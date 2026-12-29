"""SoAI - Owned local image tool execution [backend/mcp/tools/generate_image_soai.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import SecurityError, SoAIError, SoAITimeoutError, StateError
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import project_public_error
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.files.inline_image_payload import (
    MAX_INLINE_IMAGE_BASE64_CHARS,
    build_inline_image_payload,
)
from core.logging.trace import get_logger
from core.media.image_request_codec import encode_image_request
from core.state.access import AccessAction
from core.studio.execution_policy import resolve_task_image_execution, resolve_task_image_failure
from core.studio.follow_up_upscale import requested_follow_up_upscale
from core.studio.image_artifacts import ImageProducedArtifact, ImagePublicationState
from core.studio.submission import build_studio_task_id, build_studio_tool_request_id
from core.studio.task_metadata import resolve_image_task_recipe
from core.studio.tool_intent import (
    StudioToolIntent,
    StudioToolIntentFailure,
    require_matching_tool_arguments,
)
from core.tasks.enums import TaskStatus
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from core.timing.epoch import epoch_ms
from mcp.config import read_mcp_tool_timeout_sec
from mcp.tools.access_control import require_tool_action
from mcp.tools.argument_runtime import resolve_tool_request_context
from mcp.tools.error import MCPToolError
from mcp.tools.generate_image_config import (
    resolve_generate_image_engine,
    resolve_generate_image_max_bytes,
)
from mcp.tools.generate_image_soai_intent import (
    prepare_soai_image_intent,
    project_image_tool_failure_param,
)
from mcp.tools.image_tool_activity import publish_image_tool_running
from mcp.tools.image_tool_wait import (
    cancel_image_tool_work,
    wait_for_image_tool_follow_up,
    wait_for_image_tool_task,
)
from mcp.tools.tool_call_row_scope import active_tool_call_lacks_persisted_row

if TYPE_CHECKING:
    from core.runtime.request_context import RequestContext
    from core.tasks.task import Task
    from core.types.json import JSONDict
    from mcp.tools.internal_protocols import MCPUtilityToolsProtocol

__all__ = ("generate_with_soai", "uses_soai_image_engine")

LOGGER_NAME = "SoAI.mcp.tools.generate_image_soai"
OPERATION_IMAGE_ACTIVITY = "mcp.generate_image.activity"


def uses_soai_image_engine(utility_tools: MCPUtilityToolsProtocol, arguments: JSONDict) -> bool:
    context = utility_tools.active_request_context.get(None)
    return (
        context is not None and context.studio_image_intent is not None
    ) or resolve_generate_image_engine(utility_tools.config, arguments) == "soai"


def _image_job_error(
    message: str,
    details: JSONDict,
    *,
    trace_id: str | None,
    public_error: ErrorPublicPayload | None = None,
) -> MCPToolError:
    failure = MCPToolError(-32603, message, details)
    failure.public_error = ErrorPublicPayload(
        code=public_error.code if public_error is not None else -32603,
        message=failure.message,
        param=public_error.param if public_error is not None else None,
        details=(
            {**(public_error.details or {}), **details} if public_error is not None else details
        ),
        trace_id=trace_id,
    )
    return failure


async def generate_with_soai(
    utility_tools: MCPUtilityToolsProtocol,
    arguments: JSONDict,
    *,
    tool_name: str = "generate_image",
) -> JSONDict:
    user_id = await require_tool_action(
        utility_tools, action=AccessAction.OPENAI_API, tool_name=tool_name
    )
    services = utility_tools.studio
    if services is None:
        raise MCPToolError(-32603, "Local image services are unavailable. Retry after startup.")
    context = resolve_tool_request_context(utility_tools, tool_name=tool_name)
    if context.user_id != user_id:
        raise SecurityError("Image tool user differs from its authenticated owner.")
    intent = context.studio_image_intent
    if intent is None:
        if (
            context.task_id is not None
            or utility_tools.active_tool_call_context.get(None) is not None
        ):
            raise MCPToolError(
                -32602, "Image tool provenance is missing. Make a new deliberate call."
            )
        intent = await prepare_soai_image_intent(
            utility_tools.config, services.submission, arguments, tool_name=tool_name
        )
    if intent is None:
        raise StateError("Local image tool has no accepted intent.")
    require_matching_tool_arguments(intent, arguments, tool_name=tool_name)
    if isinstance(intent, StudioToolIntent) and intent.tool_name != tool_name:
        raise SecurityError("Image intent belongs to another tool.")
    if isinstance(intent, StudioToolIntentFailure):
        rejection = MCPToolError(intent.rpc_code, intent.failure.message, intent.failure.to_dict())
        rejection.public_error = intent.failure
        raise rejection
    identity = utility_tools.active_tool_call_context.get(None)
    request_id = build_studio_tool_request_id(
        storage_call_id=identity.storage_call_id if identity is not None else None,
        parent_task_id=context.task_id,
    )
    task_id = build_studio_task_id(user_id, request_id, "studio_tool")
    reference: JSONDict = {"task_id": task_id, "output_index": 0}
    observation_timeout = read_mcp_tool_timeout_sec(utility_tools.config)
    follow_ups = (
        services.follow_ups
        if requested_follow_up_upscale(intent.request) is not None
        or intent.original_delivery is not None
        else None
    )
    submission_accepted = False
    try:
        await services.submission.submit(
            request_id=request_id,
            runtime_id=intent.runtime_id,
            request={**encode_image_request(intent.request), **dict(intent.provenance_references)},
            context=context,
            namespace="studio_tool",
            admission_deadline=intent.deadline,
            tool_execution_duration_ms=intent.execution_duration_ms,
            original_delivery=intent.original_delivery,
            tool_call_identity=(
                None
                if active_tool_call_lacks_persisted_row(utility_tools)
                else utility_tools.active_tool_call_context.get(None)
            ),
        )
        submission_accepted = True
        observation_deadline = deadline_after(observation_timeout)
        async with asyncio.timeout_at(observation_deadline.deadline_monotonic):
            try:
                await publish_image_tool_running(
                    utility_tools, context, reference, tool_name=tool_name
                )
            except RECOVERABLE_EXCEPTIONS as failure:
                log_handled_exception(
                    get_logger(LOGGER_NAME),
                    failure,
                    message="Studio tool activity delivery is unavailable; the accepted job remains active.",
                    operation=OPERATION_IMAGE_ACTIVITY,
                    details={"task_id": task_id},
                    level="warning",
                )
            parent = await wait_for_image_tool_task(
                utility_tools.task_registry, task_id, user_id, deadline=observation_deadline
            )
            task = parent
            if parent.status is TaskStatus.COMPLETED and follow_ups is not None:
                execution = resolve_task_image_execution(parent)
                if execution is None:
                    raise StateError("Completed Studio tool has no execution record.")
                recipe = resolve_image_task_recipe(parent.metadata, execution)
                if requested_follow_up_upscale(recipe.requested) is not None:
                    task = await wait_for_image_tool_follow_up(
                        utility_tools, follow_ups, parent, deadline=observation_deadline
                    )
    except (TimeoutError, SoAITimeoutError) as exception:
        message = (
            "Image job observation timed out. The job was accepted. Inspect its status in Studio before retrying."
            if submission_accepted
            else "Image admission timed out. Inspect the Studio job before retrying."
        )
        raise _image_job_error(
            message,
            {"studio_task": reference},
            trace_id=context.trace_id,
        ) from exception
    except asyncio.CancelledError:
        await uncancel_then_cleanup(
            cancel_image_tool_work(utility_tools.task_registry, task_id, user_id, follow_ups)
        )
        raise
    except SoAIError as exception:
        if not submission_accepted:
            project_image_tool_failure_param(exception, tool_name)
            raise
        public_error = project_public_error(exception, trace_id=context.trace_id)
        raise _image_job_error(
            f"{public_error.message} Inspect the accepted Studio job before retrying.",
            {"studio_task": reference, "error": public_error.to_dict()},
            trace_id=context.trace_id,
            public_error=public_error,
        ) from exception
    if task.status is not TaskStatus.COMPLETED:
        terminal_failure = resolve_task_image_failure(task)
        raise _image_job_error(
            (
                terminal_failure.message
                if terminal_failure is not None
                else task.public_error_message
                or f"Image job {task.status.value}. Inspect the Studio job."
            ),
            {"studio_task": {**reference, "task_id": task.task_id}},
            trace_id=context.trace_id,
            public_error=terminal_failure,
        )
    return await _result(utility_tools, task, parent, intent, context)


async def _result(
    utility_tools: MCPUtilityToolsProtocol,
    task: Task,
    parent: Task,
    intent: StudioToolIntent,
    context: RequestContext,
) -> JSONDict:
    reference: JSONDict = {"task_id": task.task_id, "output_index": 0}
    execution = resolve_task_image_execution(task)
    if execution is None or len(execution.outcomes) != 1:
        raise StateError("Completed image tool has no single recorded output.")
    output = execution.outcomes[0]
    if (
        not isinstance(output, ImageProducedArtifact)
        or output.publication is not ImagePublicationState.SAVED
    ):
        raise _image_job_error(
            "Image job has no saved output. Inspect its Studio outcome.",
            {"studio_task": reference},
            trace_id=context.trace_id,
        )
    result: JSONDict = {
        "provider": "soai",
        "studio_task": reference,
        "content_type": output.content_type,
        "size_bytes": output.staged.file_identity.size,
        "width": output.geometry.width,
        "height": output.geometry.height,
        "elapsed_ms": max(0, epoch_ms() - intent.deadline.accepted_at_ms),
        "inspection": {"tool": "read_image", "arguments": {"studio_task": reference}},
    }
    primary_execution = resolve_task_image_execution(parent) if parent is not task else execution
    primary_output = (
        primary_execution.outcomes[0]
        if primary_execution is not None and primary_execution.outcomes
        else None
    )
    if isinstance(primary_output, ImageProducedArtifact) and primary_output.actual_seed is not None:
        result["actual_seed"] = primary_output.actual_seed
    services = utility_tools.studio
    if services is None:
        raise StateError("Local image services were detached during execution.")
    if output.staged.file_identity.size > resolve_generate_image_max_bytes(utility_tools.config):
        result["inline_unavailable"] = {
            "code": "payload_too_large",
            "message": "The saved image exceeds the tool inline limit. Use read_image with its studio_task identity to request an inspectable preview.",
        }
        return result
    try:
        artifact = await services.artifacts.read(
            task.task_id, 0, context=context, timeout=LOCAL_IO_TIMEOUT_SEC
        )
    except SoAITimeoutError:
        result["inline_unavailable"] = {
            "code": "timeout_error",
            "message": "The saved image could not be read before its read deadline. Retry read_image with its studio_task identity.",
        }
        return result
    except SoAIError as exception:
        result["inline_unavailable"] = project_public_error(
            exception, trace_id=context.trace_id
        ).to_dict()
        return result
    result.update(workspace_path=artifact.workspace_path, sha256=artifact.sha256)
    try:
        inline, failure = await run_joined_thread_call(
            partial(
                build_inline_image_payload,
                content_type=artifact.content_type,
                image_bytes=artifact.image_bytes,
                max_base64_chars=MAX_INLINE_IMAGE_BASE64_CHARS,
            ),
            task_name="image-tool-inline-encoding",
            pool=utility_tools.file_content_pool,
            admission_deadline=deadline_after(LOCAL_IO_TIMEOUT_SEC),
            retain_resources_until_complete=True,
        )
    except TimeoutError:
        result["inline_unavailable"] = {
            "code": "timeout_error",
            "message": "Image preview preparation could not acquire capacity. Retry read_image with its studio_task identity.",
        }
        return result
    if inline is None:
        result["inline_unavailable"] = {
            "code": "payload_too_large",
            "message": failure or "Open the saved Studio image.",
        }
    else:
        result.update(inline)
    return result
