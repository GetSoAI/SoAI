"""SoAI - Non-agent streaming execution into assistant timeline [backend/features/api/streaming/assistant_timeline/non_agent/stream_execution.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from asyncio import CancelledError
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import (
    cancellation_cleanup,
    current_task_has_pending_cancellation,
)
from core.errors.exceptions import ApiError
from core.errors.public_projection import apply_public_error_payload
from core.logging.trace import get_logger
from core.openai.token_accounting import count_prompt_occupancy_async
from core.runtime.request_context import RequestContext
from core.runtime.request_sources import REQUEST_SOURCE_WEBUI_WS
from core.tasks.task import Task
from core.tasks.task_cancellation import cancel
from core.tasks.type_catalog import TASK_TYPE_CHAT_COMPLETION
from core.types.json_value import require_json_dict_list
from features.agent.runtime.streaming_inference_admission import (
    AgentStreamingTaskBundle,
    create_streaming_inference_task,
)
from features.api.runtime.chat_execution.quota import (
    ConversationTurnQuotaDenied,
    ConversationTurnQuotaReservation,
    reserve_conversation_turn_stream_quota,
)
from features.api.runtime.chat_execution.task_metadata import (
    build_ws_chat_stream_task_metadata_from_prompt_occupancy,
)
from features.api.runtime.preview_contract_retry import build_preview_contract_retry_message
from features.api.runtime.preview_contract_retry_settings import (
    resolve_preview_contract_max_retries,
)
from features.api.streaming.task_stream_generator import build_task_stream_generator
from features.assistant_timeline.assistant_timeline_terminal import (
    finalize_assistant_timeline_non_agentic,
)

if TYPE_CHECKING:
    from core.openai.usage.models import CanonicalUsage
    from core.types.json import JSONDict
    from features.api.runtime.container.types import ApiDependencies
    from features.api.streaming.types import StreamDependencies
    from features.assistant_timeline.assistant_timeline_session import (
        AssistantTimelineSession,
    )

__all__ = ("execute_timeline_non_agent_stream",)

LOGGER_NAME = "SoAI.features.api.stream_execution"


async def _admit_preview_retry(
    api_dependencies: ApiDependencies,
    *,
    session: AssistantTimelineSession,
    context: RequestContext,
    payload: JSONDict,
) -> AgentStreamingTaskBundle:
    runtime = session.runtime
    logger = get_logger(LOGGER_NAME)
    prompt_occupancy = await count_prompt_occupancy_async(
        prompt_token_counter=api_dependencies.prompt_token_counter,
        request_payload=payload,
    )
    await session.begin_preview_retry()
    async with runtime.quota_release_lock:
        await runtime.require_mutation_allowed()
        if runtime.cancellation_requested:
            raise CancelledError()
        quota = await cancellation_cleanup(
            reserve_conversation_turn_stream_quota(
                api_dependencies=api_dependencies,
                user_id=runtime.user_id,
                request_json=payload,
                logger=logger,
            ),
            retain_resources_until_complete=True,
        )
        if isinstance(quota, ConversationTurnQuotaDenied):
            raise ApiError(quota.message, code="quota_exceeded", http_status=429)
        if isinstance(quota, ConversationTurnQuotaReservation):
            runtime.quota_key_id = quota.key_id
            runtime.quota_token_reservation = quota.token_reservation
        if runtime.cancellation_requested or current_task_has_pending_cancellation():
            raise CancelledError()
        await runtime.require_mutation_allowed()
        if runtime.cancellation_requested:
            raise CancelledError()
        bundle = await cancellation_cleanup(
            create_streaming_inference_task(
                api_dependencies,
                context=context,
                request_json=payload,
                task_type=TASK_TYPE_CHAT_COMPLETION,
                user_id=runtime.user_id,
                owner_type="conversation",
                owner_id=runtime.conv_id,
                cancellation_id=runtime.task_cancellation_id,
                metadata=build_ws_chat_stream_task_metadata_from_prompt_occupancy(
                    runtime=runtime,
                    prompt_occupancy=prompt_occupancy,
                ),
                request_source=REQUEST_SOURCE_WEBUI_WS,
            ),
            retain_resources_until_complete=True,
        )
        runtime.active_task_id = bundle.task.task_id
        runtime.clear_quota_reservation()
    if runtime.cancellation_requested or current_task_has_pending_cancellation():
        reason = runtime.cancellation_reason or "Chat stream was cancelled."
        await cancellation_cleanup(
            cancel(api_dependencies.task_registry, bundle.task.task_id, reason, context=context),
            retain_resources_until_complete=True,
        )
        raise CancelledError()
    return bundle


async def execute_timeline_non_agent_stream(
    api_dependencies: ApiDependencies,
    *,
    stream_dependencies: StreamDependencies,
    session: AssistantTimelineSession,
    context: RequestContext,
    bundle: AgentStreamingTaskBundle,
    model: str | None,
    include_usage: bool,
    emit_done_marker: bool,
    allow_image_events: bool,
    task_lookup: Callable[[str], Awaitable[Task | None]],
) -> str:
    initial_payload = (
        bundle.payload if session.runtime.validate_non_agent_visible_output is not None else None
    )
    remaining_retries = (
        resolve_preview_contract_max_retries(api_dependencies.config)
        if initial_payload is not None
        else 0
    )
    prior_attempt_usage: list[CanonicalUsage | None] = []
    while True:
        stream_bundle = build_task_stream_generator(
            api_dependencies,
            reply_queue=bundle.reply_queue,
            stream_dependencies=stream_dependencies,
            context=context,
            task=bundle.task,
            stream_transcript=None,
            model=model,
            include_usage=include_usage,
            emit_done_marker=emit_done_marker,
            schedule_tool_calls=session.collect_tool_calls,
            collect_tool_calls=session.collect_tool_calls,
            allow_image_events=allow_image_events,
        )
        try:
            await session.consume_stream(stream_bundle.stream_generator)
        except ApiError as exception:
            if exception.code != "cancelled":
                public_error = stream_bundle.stream_state.public_error
                if public_error is not None:
                    apply_public_error_payload(exception, public_error)
                raise
            if session.runtime.cancellation_reason is None:
                session.runtime.cancellation_reason = exception.message
            raise CancelledError(exception.message) from exception
        rejected = await finalize_assistant_timeline_non_agentic(
            session,
            task=bundle.task,
            task_lookup=task_lookup,
            public_error=stream_bundle.stream_state.public_error,
            stream_usage=stream_bundle.stream_state.usage,
            retry_preview=remaining_retries > 0,
            prior_attempt_usage=prior_attempt_usage,
        )
        if rejected is None or initial_payload is None:
            return bundle.task.task_id
        validation, attempt_usage = rejected
        prior_attempt_usage.append(attempt_usage)
        remaining_retries -= 1
        messages = require_json_dict_list(
            initial_payload.get("messages"), label="Chat preview prompt"
        )
        retry_message = build_preview_contract_retry_message(validation.retry_detail)
        bundle = await _admit_preview_retry(
            api_dependencies,
            session=session,
            context=context,
            payload={**initial_payload, "messages": [*messages, retry_message]},
        )
