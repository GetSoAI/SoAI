"""SoAI - Agent turn-loop tool execution phase [backend/features/agent/runtime/turn_loop_tool_phase.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.agent.prompt_replay import AgentInferencePromptReplay
from core.errors.exceptions import StateError
from core.mcp.tool_schema_search import TOOL_SCHEMA_SEARCH_NAME, TOOL_SCHEMA_SEARCH_PERMITTED_FIELD
from core.media.vision_preparation_async import VisionPreparationResources
from core.openai.agent_tool_messages import build_post_tool_prompt_messages
from core.skills.execution_policy import skill_tool_is_permitted
from core.tool_calls.conversation_stop_signal import (
    STOP_CONVERSATION_TOOL_NAME,
    is_stop_conversation_signal,
)
from core.tool_calls.visibility import should_persist_visible_tool_call_rows
from features.agent.runtime.skill_activation import build_skill_activation_callback
from features.agent.runtime.tool_call_execution_support import (
    AgentToolCallExecutionOutcome,
)
from features.agent.runtime.tool_execution import execute_tool_calls_with_agent_events
from features.agent.runtime.tool_execution_steer_interrupt import (
    AgentTurnInterruptedBySteer,
)
from features.agent.runtime.tool_image_relay_messages import (
    build_tool_image_relay_message_for_prompt,
)
from features.agent.runtime.tool_phase_execution_context import (
    ToolPhaseExecutionContext,
)
from features.agent.runtime.turn_tool_result_postprocessors import (
    build_turn_tool_result_postprocessor,
)
from features.agent.session.compaction_budget import resolve_agent_prompt_admission_limit

if TYPE_CHECKING:
    from core.agent.settings_types import AgentSettings
    from core.logging.protocols import LoggerProtocol
    from core.openai.provider_replay import ProviderReplay
    from core.openai.token_counter import PromptTokenCounter
    from core.runtime.request_context import RequestContext
    from core.tool_calls.tool_result_prompt_cache import ToolResultPromptShapeCache
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "ToolPhaseOutcome",
    "build_post_tool_messages",
    "build_persisted_tool_calls",
    "execute_turn_tool_phase",
)


@dataclass(frozen=True, slots=True)
class ToolPhaseOutcome:
    tool_results_count: int
    stop_requested: bool


def build_persisted_tool_calls(
    tool_calls: list[JSONDict],
    tool_outcomes: list[AgentToolCallExecutionOutcome],
) -> list[JSONDict]:
    persisted_tool_calls: list[JSONDict] = []
    outcomes_by_id: dict[str, deque[AgentToolCallExecutionOutcome]] = defaultdict(deque)
    for outcome in tool_outcomes:
        outcomes_by_id[str(outcome.tool_call_id or "").strip()].append(outcome)
    for tool_call in tool_calls:
        persisted_tool_call = dict(tool_call)
        tool_call_id = str(tool_call.get("id") or "").strip()
        matching = outcomes_by_id.get(tool_call_id)
        if tool_call_id and matching:
            outcome = matching.popleft()
            if outcome.started_at_ms >= 0:
                persisted_tool_call["started_at_ms"] = outcome.started_at_ms
            if outcome.duration_ms >= 0:
                persisted_tool_call["duration_ms"] = outcome.duration_ms
        persisted_tool_calls.append(persisted_tool_call)
    return persisted_tool_calls


def _has_stop_conversation_outcome(
    tool_outcomes: list[AgentToolCallExecutionOutcome],
) -> bool:
    return any(
        tool_outcome.tool_name == STOP_CONVERSATION_TOOL_NAME
        and is_stop_conversation_signal(tool_outcome.result_payload)
        for tool_outcome in tool_outcomes
    )


async def _consume_checkpointed_interaction_secrets(
    phase_context: ToolPhaseExecutionContext,
) -> None:
    if phase_context.task_registry is not None:
        await phase_context.task_registry.database_tasks.consume_interaction_secrets_after_turn_checkpoint(
            turn_id=phase_context.primitives.turn_id,
            iteration_index=phase_context.iteration_index,
        )


async def execute_turn_tool_phase(
    *,
    phase_context: ToolPhaseExecutionContext,
    prompt_token_counter: PromptTokenCounter,
    base_request_payload: JSONDict,
    settings: AgentSettings,
) -> ToolPhaseOutcome:
    prior_tool_results = (
        list(phase_context.turn_state_writer.latest_tool_results)
        if phase_context.request_context.conversation_input_resume_phase is not None
        else []
    )
    completed_tool_count = len(prior_tool_results)
    if completed_tool_count > len(phase_context.tool_calls):
        raise StateError("Persisted tool results exceed persisted tool calls.")
    if (
        phase_context.request_context.skill_execution_context is not None
        and phase_context.request_context.skill_execution_context.snapshot.available
    ):
        phase_context.request_context.skill_activation_callback = build_skill_activation_callback(
            phase=phase_context,
            prompt_token_counter=prompt_token_counter,
            base_request_payload=base_request_payload,
            settings=settings,
        )

    async def persist_tool_progress(
        current_tool_calls: list[JSONDict],
        current_tool_outcomes: list[AgentToolCallExecutionOutcome],
    ) -> None:
        if current_tool_calls != phase_context.tool_calls[completed_tool_count:]:
            raise StateError("Tool progress call identity changed during execution.")
        await phase_context.turn_state_writer.after_tools(
            iteration_index=phase_context.iteration_index,
            assistant_text=phase_context.assistant_text,
            tool_calls=build_persisted_tool_calls(
                phase_context.tool_calls,
                current_tool_outcomes,
            ),
            tool_results=[
                *prior_tool_results,
                *(outcome.result_payload for outcome in current_tool_outcomes),
            ],
        )

    try:
        tool_outcomes = await execute_tool_calls_with_agent_events(
            request_context=phase_context.request_context,
            tool_context=phase_context.tool_context,
            tool_call_processor=phase_context.tool_call_processor,
            database_tool_calls=phase_context.database_tool_calls,
            task_registry=phase_context.task_registry,
            database_notifications=phase_context.database_notifications,
            conversation_attention=phase_context.conversation_attention,
            database_input_queue=phase_context.database_input_queue,
            database_users=phase_context.database_users,
            raw_tool_calls=phase_context.tool_calls[completed_tool_count:],
            message_index=int(phase_context.tool_context.message_index),
            logger=phase_context.logger,
            cancellation_history=phase_context.cancellation_history,
            cancellation_id=phase_context.current_cancellation_id,
            turn_id=phase_context.primitives.turn_id,
            iteration_index=phase_context.iteration_index,
            next_action_sequence=phase_context.sequence_tracker.next_sequence,
            publish_event=phase_context.emit_event,
            deadline_monotonic=None,
            parallel_reads_enabled=base_request_payload.get("parallel_tool_calls") is not False,
            persist_progress=persist_tool_progress,
            postprocess_tool_result=build_turn_tool_result_postprocessor(
                primitives=phase_context.primitives,
                turn_state_writer=phase_context.turn_state_writer,
                next_action_sequence=phase_context.sequence_tracker.next_sequence,
            ),
        )
    except AgentTurnInterruptedBySteer as exception:
        await _consume_checkpointed_interaction_secrets(phase_context)
        raise AgentTurnInterruptedBySteer(
            completed_tool_count + exception.executed_tool_calls,
        ) from exception
    finally:
        phase_context.request_context.skill_activation_callback = None
    if await phase_context.turn_cancelled():
        raise asyncio.CancelledError()
    tool_results: list[JSONValue] = [
        *prior_tool_results,
        *(outcome.result_payload for outcome in tool_outcomes),
    ]
    persisted_tool_calls = build_persisted_tool_calls(
        phase_context.tool_calls,
        tool_outcomes,
    )
    stop_requested = _has_stop_conversation_outcome(tool_outcomes)
    post_tool_messages = []
    if not stop_requested:
        base_request_payload = dict(base_request_payload)
        base_request_payload[TOOL_SCHEMA_SEARCH_PERMITTED_FIELD] = skill_tool_is_permitted(
            phase_context.request_context.skill_execution_context, TOOL_SCHEMA_SEARCH_NAME
        )
        post_tool_messages = await build_post_tool_messages(
            vision_preparation=phase_context.vision_preparation,
            request_context=phase_context.request_context,
            recovery_iteration=(
                phase_context.iteration_index
                if (
                    "memory_conversation_history" in phase_context.tool_context.tool_map
                    and should_persist_visible_tool_call_rows(phase_context.request_context)
                    and skill_tool_is_permitted(
                        phase_context.request_context.skill_execution_context,
                        "memory_conversation_history",
                    )
                )
                else None
            ),
            message_history=phase_context.message_history,
            persisted_tool_calls=persisted_tool_calls,
            tool_results=tool_results,
            assistant_text=phase_context.assistant_text,
            reasoning_text=phase_context.reasoning_text,
            provider_replay=phase_context.turn_state_writer.latest_provider_replay,
            logger=phase_context.logger,
            prompt_token_counter=prompt_token_counter,
            base_request_payload=base_request_payload,
            settings=settings,
            shape_cache=phase_context.shape_cache,
        )
    await phase_context.turn_state_writer.after_tools(
        iteration_index=phase_context.iteration_index,
        assistant_text=phase_context.assistant_text,
        tool_calls=persisted_tool_calls,
        tool_results=tool_results,
        prompt_replay=(
            AgentInferencePromptReplay.from_messages(messages=post_tool_messages)
            if not stop_requested
            else None
        ),
    )
    await _consume_checkpointed_interaction_secrets(phase_context)
    phase_context.message_history.extend(dict(message) for message in post_tool_messages)
    phase_context.boundary_source_messages.extend(dict(message) for message in post_tool_messages)
    return ToolPhaseOutcome(
        tool_results_count=len(tool_results),
        stop_requested=stop_requested,
    )


async def build_post_tool_messages(
    *,
    vision_preparation: VisionPreparationResources,
    request_context: RequestContext,
    message_history: list[JSONDict],
    persisted_tool_calls: list[JSONDict],
    tool_results: list[JSONValue],
    assistant_text: str | None,
    reasoning_text: str,
    provider_replay: ProviderReplay | None = None,
    logger: LoggerProtocol,
    prompt_token_counter: PromptTokenCounter,
    base_request_payload: JSONDict,
    settings: AgentSettings,
    shape_cache: ToolResultPromptShapeCache,
    recovery_iteration: int | None = None,
) -> list[JSONDict]:
    post_tool_messages = build_post_tool_prompt_messages(
        tool_calls=persisted_tool_calls,
        recovery_iteration=recovery_iteration,
        tool_results=tool_results,
        assistant_text=assistant_text,
        reasoning_content=reasoning_text,
        provider_replay=provider_replay,
        settings=settings,
        shape_cache=shape_cache,
    )
    prior_history = list(message_history)
    relay_message = await build_tool_image_relay_message_for_prompt(
        resources=vision_preparation,
        context=request_context,
        relay_enabled=settings.tool_result_image_relay_enabled,
        logger=logger,
        prompt_token_counter=prompt_token_counter,
        base_request_payload=base_request_payload,
        message_history=prior_history,
        pending_messages=post_tool_messages,
        tool_calls=persisted_tool_calls,
        tool_results=tool_results,
        max_prompt_tokens=resolve_agent_prompt_admission_limit(settings),
        max_encoded_chars=settings.tool_result_image_relay_max_encoded_chars,
        token_estimation_profile=settings.token_estimation_profile,
        max_pixels=settings.tool_result_image_relay_max_pixels,
    )
    if relay_message is not None:
        post_tool_messages.append(relay_message)
    return post_tool_messages
