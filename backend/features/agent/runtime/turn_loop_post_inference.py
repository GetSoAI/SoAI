"""SoAI - Agent turn-loop post-inference handling [backend/features/agent/runtime/turn_loop_post_inference.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from core.agent.prompt_replay import AgentInferencePromptReplay
from core.openai.agent_tool_messages import (
    build_assistant_tool_message,
    build_post_tool_prompt_messages,
)
from core.openai.tool_call_arguments import normalize_openai_tool_call_arguments
from core.studio.tool_intent import STUDIO_TOOL_INTENT_KEY, StudioConversationLineage
from core.studio.tool_operations import LOCAL_IMAGE_TOOL_NAMES
from features.agent.runtime.model_output_contract_recovery import (
    payload_hidden_reasoning_contains_tool_call_markup,
)
from features.agent.runtime.openai_payload import (
    remove_rejected_assistant_tool_calls,
)
from features.agent.runtime.subagent_background_work_reminder import (
    remind_about_running_background_work,
)
from features.agent.runtime.tool_call_protocol_events import (
    ToolCallRejectionContext,
    publish_rejected_tool_call_events,
    reject_orphaned_detected_tool_calls,
)
from features.agent.runtime.tool_call_protocol_policy import (
    decide_tool_call_protocol_action,
)
from features.agent.runtime.tool_call_protocol_validation import (
    validate_tool_call_protocol,
)
from features.agent.runtime.turn_iteration_policy import decide_post_inference_action
from features.agent.runtime.turn_iteration_policy_types import (
    FINISH_REASON_INVALID_TOOL_CALL_JSON_CONTRACT_VIOLATION,
)
from features.agent.runtime.turn_loop_retry_messages import build_turn_retry_messages
from features.agent.runtime.turn_loop_tool_sequences import resolve_turn_loop_tool_calls

if TYPE_CHECKING:
    from core.agent.settings_types import AgentSettings
    from core.agent.turn_state_writer import TurnStateWriter
    from core.events.types_base import Event
    from core.openai.provider_replay import ProviderReplay
    from core.orchestrator.types import MCPToolContext
    from core.preview_contract.preview_contract import (
        PreviewContractOutputValidationResult,
    )
    from core.runtime.request_context import RequestContext
    from core.tool_calls.protocols import DatabaseToolCallsProtocol
    from core.tool_calls.tool_result_prompt_cache import ToolResultPromptShapeCache
    from core.types.json import JSONDict
    from features.agent.runtime.turn_engine import TurnPrimitives
    from features.agent.runtime.turn_iteration_policy_types import (
        AgentOutputPublicationMode,
        TurnIterationDecision,
        TurnIterationPolicyConfig,
        TurnIterationPolicyState,
    )
    from features.agent.runtime.turn_loop_tool_sequences import (
        TurnLoopToolSequenceState,
    )

__all__ = (
    "TurnLoopPostInferenceOutcome",
    "resolve_turn_loop_post_inference",
)


@dataclass(frozen=True, slots=True)
class TurnLoopPostInferenceOutcome:
    assistant_text: str | None
    assistant_output_published: bool
    tool_calls: list[JSONDict]
    decision: TurnIterationDecision
    next_policy_state: TurnIterationPolicyState
    reasoning_text: str = ""


async def resolve_turn_loop_post_inference(
    *,
    rejection_context: ToolCallRejectionContext,
    final_payload: JSONDict,
    reasoning_text: str = "",
    provider_replay: ProviderReplay | None = None,
    assistant_text: str | None,
    assistant_output_published: bool,
    current_inference_tool_calls: list[JSONDict],
    current_inference_detected_tool_calls: list[JSONDict],
    current_inference_visible_text_chars: int,
    current_inference_thinking_text_chars: int,
    finish_reason: str | None,
    output_publication_mode: AgentOutputPublicationMode,
    iteration_index: int,
    tool_sequence_state: TurnLoopToolSequenceState,
    turn_state_writer: TurnStateWriter,
    tool_context: MCPToolContext,
    request_context: RequestContext,
    primitives: TurnPrimitives,
    settings: AgentSettings,
    message_history: list[JSONDict],
    boundary_source_messages: list[JSONDict],
    iteration_policy_state: TurnIterationPolicyState,
    iteration_policy_config: TurnIterationPolicyConfig,
    next_action_sequence: Callable[[], Awaitable[int]],
    emit_event: Callable[[Event], Awaitable[None]],
    database_tool_calls: DatabaseToolCallsProtocol,
    shape_cache: ToolResultPromptShapeCache,
    validate_visible_assistant_output: (
        Callable[
            [str],
            Awaitable[PreviewContractOutputValidationResult],
        ]
        | None
    ),
    prepare_image_tool_intent: (
        Callable[[JSONDict, str, StudioConversationLineage | None], Awaitable[JSONDict | None]]
        | None
    ) = None,
) -> TurnLoopPostInferenceOutcome:
    resolved_assistant_text, preview_contract_validation, tool_calls = (
        await resolve_turn_loop_tool_calls(
            final_payload=final_payload,
            assistant_text=assistant_text,
            assistant_output_published=assistant_output_published,
            resolved_tool_calls=current_inference_tool_calls,
            visible_text_chars=current_inference_visible_text_chars,
            thinking_text_chars=current_inference_thinking_text_chars,
            tool_sequence_state=tool_sequence_state,
            offered_tool_names=frozenset(tool_context.tool_map.keys()),
            validate_visible_assistant_output=validate_visible_assistant_output,
        )
    )
    tool_sequence_state.reserve_detected_tool_calls(current_inference_detected_tool_calls)
    if (
        not tool_calls
        and not str(resolved_assistant_text or "").strip()
        and tool_context.tool_map
        and payload_hidden_reasoning_contains_tool_call_markup(final_payload)
    ):
        finish_reason = FINISH_REASON_INVALID_TOOL_CALL_JSON_CONTRACT_VIOLATION
    await reject_orphaned_detected_tool_calls(
        detected_tool_calls=current_inference_detected_tool_calls,
        accepted_tool_calls=tool_calls,
        context=replace(rejection_context, iteration_index=iteration_index),
    )
    published_assistant_text = resolved_assistant_text if assistant_output_published else None
    violation = validate_tool_call_protocol(
        tool_calls=tool_calls,
        finish_reason=finish_reason,
        available_tool_map=tool_context.tool_map,
    )
    if violation is not None:
        remove_rejected_assistant_tool_calls(final_payload, finish_reason=finish_reason)
        await publish_rejected_tool_call_events(
            prompt_tool_calls=violation.prompt_tool_calls,
            prompt_tool_results=violation.prompt_tool_results,
            tool_context=tool_context,
            primitives=primitives,
            iteration_index=iteration_index,
            turn_state_writer=turn_state_writer,
            next_action_sequence=next_action_sequence,
            emit_event=emit_event,
            database_tool_calls=database_tool_calls,
            request_context=request_context,
        )
        decision = decide_tool_call_protocol_action(
            config=iteration_policy_config,
            state=iteration_policy_state,
            iteration_index=iteration_index,
            violation=violation,
            output_publication_mode=output_publication_mode,
        )
        post_tool_messages = build_post_tool_prompt_messages(
            tool_calls=violation.prompt_tool_calls,
            tool_results=violation.prompt_tool_results,
            assistant_text=published_assistant_text,
            reasoning_content=reasoning_text,
            settings=settings,
            shape_cache=shape_cache,
        )
        if decision.retry_message is not None:
            post_tool_messages.append(dict(decision.retry_message))
        await turn_state_writer.after_tools(
            iteration_index=iteration_index,
            assistant_text=published_assistant_text,
            tool_calls=violation.prompt_tool_calls,
            tool_results=violation.prompt_tool_results,
            prompt_replay=AgentInferencePromptReplay.from_messages(messages=post_tool_messages),
        )
        message_history.extend(dict(message) for message in post_tool_messages)
        boundary_source_messages.extend(dict(message) for message in post_tool_messages)
        return TurnLoopPostInferenceOutcome(
            assistant_text=resolved_assistant_text,
            assistant_output_published=assistant_output_published,
            tool_calls=[],
            decision=decision,
            next_policy_state=decision.next_state,
        )
    decision = remind_about_running_background_work(
        decision=decide_post_inference_action(
            config=iteration_policy_config,
            state=iteration_policy_state,
            iteration_index=iteration_index,
            tool_calls=tool_calls,
            assistant_text=resolved_assistant_text,
            finish_reason=finish_reason,
            preview_contract_validation=preview_contract_validation,
            current_output_publication_mode=output_publication_mode,
        ),
        config=iteration_policy_config,
        iteration_index=iteration_index,
        running_session_ids_reader=tool_context.running_background_shell_ids_reader,
    )
    retry_messages = (
        build_turn_retry_messages(
            assistant_text=published_assistant_text, retry_message=decision.retry_message
        )
        if decision.retry_message is not None
        else []
    )
    if prepare_image_tool_intent is not None:
        for call in tool_calls:
            if call.get("name") in LOCAL_IMAGE_TOOL_NAMES:
                arguments, _, error = normalize_openai_tool_call_arguments(call.get("arguments"))
                if arguments is not None and error is None:
                    intent = await prepare_image_tool_intent(
                        arguments,
                        str(call["name"]),
                        (
                            StudioConversationLineage(
                                tool_context.user_id,
                                tool_context.conv_id,
                                tool_context.assistant_turn_at_ms,
                                tool_context.model_variant_index,
                            )
                            if tool_context.assistant_turn_at_ms is not None
                            and tool_context.model_variant_index is not None
                            else None
                        ),
                    )
                    if intent is not None:
                        call[STUDIO_TOOL_INTENT_KEY] = intent
    replay_messages = (
        [
            build_assistant_tool_message(
                tool_calls=tool_calls,
                content=published_assistant_text or "",
                reasoning_content=reasoning_text,
                provider_replay=provider_replay,
            )
        ]
        if tool_calls
        else retry_messages
    )
    await turn_state_writer.after_inference(
        iteration_index,
        published_assistant_text,
        tool_calls,
        reasoning_text=reasoning_text,
        prompt_replay=AgentInferencePromptReplay.from_messages(
            messages=replay_messages, pending=bool(tool_calls)
        ),
    )
    message_history.extend(dict(message) for message in retry_messages)
    boundary_source_messages.extend(dict(message) for message in retry_messages)
    return TurnLoopPostInferenceOutcome(
        assistant_text=resolved_assistant_text,
        assistant_output_published=assistant_output_published,
        tool_calls=tool_calls,
        decision=decision,
        next_policy_state=decision.next_state,
        reasoning_text=reasoning_text,
    )
