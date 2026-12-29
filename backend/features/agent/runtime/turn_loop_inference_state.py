"""SoAI - Agent inference continuation state [backend/features/agent/runtime/turn_loop_inference_state.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from core.agent.prompt_replay import AgentInferencePromptReplay
from core.events.completion_waiting import EventPublicationReceipt, await_publication_receipt
from core.timing.retry_backoff import compute_exponential_backoff_seconds
from features.agent.runtime.tool_call_protocol_events import (
    ToolCallRejectionContext,
    reject_orphaned_detected_tool_calls,
)
from features.agent.runtime.tool_execution_steer_interrupt import (
    STEER_INTERRUPTED_ERROR_MESSAGE,
    should_interrupt_turn_for_steer,
)
from features.agent.runtime.turn_iteration_policy_messages import (
    build_finish_reason_length_continue_message,
)
from features.agent.runtime.turn_iteration_policy_types import is_next_iteration_blocked
from features.agent.runtime.turn_loop_retry_messages import build_turn_retry_messages
from features.agent.runtime.turn_loop_retry_wait import wait_turn_retry_delay
from features.agent.runtime.turn_terminal_state import (
    build_cancelled_turn_terminal_outcome,
    build_interrupted_turn_terminal_outcome,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from core.conversations.protocols_database_conversation_inputs import (
        DatabaseConversationInputsProtocol,
    )
    from core.events.protocols import EventBusProtocol
    from core.events.types_base import Event
    from core.types.json import JSONDict
    from features.agent.runtime.turn_loop_models import TurnLoopInferenceResult
    from features.agent.runtime.turn_loop_tool_sequences import TurnLoopToolSequenceState
    from features.agent.runtime.turn_terminal_state import TurnTerminalOutcome

__all__ = ("TurnLoopInferenceState",)


@dataclass(slots=True)
class TurnLoopInferenceState:
    rejection_context: ToolCallRejectionContext
    event_bus: EventBusProtocol | None
    database_input_queue: DatabaseConversationInputsProtocol
    tool_sequence_state: TurnLoopToolSequenceState
    message_history: list[JSONDict]
    boundary_source_messages: list[JSONDict]
    turn_cancelled: Callable[[], Awaitable[bool]]

    def can_retry(
        self,
        retries: int,
        iteration_index: int,
        max_iterations: int,
    ) -> bool:
        return retries < 2 and not is_next_iteration_blocked(
            iteration_index=iteration_index, max_iterations=max_iterations
        )

    async def checkpoint(
        self, inference: TurnLoopInferenceResult, iteration_index: int, retry_index: int
    ) -> TurnTerminalOutcome | None:
        if await self.turn_cancelled():
            return build_cancelled_turn_terminal_outcome()
        published_text = inference.assistant_text if inference.assistant_output_published else None
        messages = (
            build_turn_retry_messages(
                assistant_text=published_text,
                retry_message=build_finish_reason_length_continue_message(),
            )
            if published_text
            else []
        )
        await self.rejection_context.turn_state_writer.after_inference(
            iteration_index,
            published_text,
            [],
            prompt_replay=AgentInferencePromptReplay.from_messages(messages=messages),
        )
        self.message_history.extend(dict(message) for message in messages)
        self.boundary_source_messages.extend(dict(message) for message in messages)
        self.tool_sequence_state.apply_to_tool_calls(
            tool_calls=[],
            visible_text_chars=inference.visible_text_chars,
            thinking_text_chars=inference.thinking_text_chars,
            pre_offset=True,
        )
        cancelled = await wait_turn_retry_delay(
            delay_seconds=compute_exponential_backoff_seconds(
                retry_index, base_seconds=1.0, maximum_seconds=10.0, jitter_ratio=0.2
            ),
            turn_cancelled=self.turn_cancelled,
        )

        if cancelled:
            return build_cancelled_turn_terminal_outcome()
        if await should_interrupt_turn_for_steer(
            request_context=self.rejection_context.request_context,
            database_input_queue=self.database_input_queue,
            tool_context=self.rejection_context.tool_context,
        ):
            return build_interrupted_turn_terminal_outcome(STEER_INTERRUPTED_ERROR_MESSAGE)
        return None

    async def settle(self, inference: TurnLoopInferenceResult, iteration_index: int) -> None:
        self.tool_sequence_state.reserve_detected_tool_calls(inference.detected_tool_calls)
        await reject_orphaned_detected_tool_calls(
            detected_tool_calls=inference.detected_tool_calls,
            accepted_tool_calls=[],
            context=replace(
                self.rejection_context,
                iteration_index=iteration_index,
                emit_event=self.publish_reconciled_event,
            ),
        )

    async def publish_reconciled_event(self, event: Event) -> None:
        if self.event_bus is None:
            return
        receipt = EventPublicationReceipt.create(
            event_type=type(event).__name__, operation="agent.malformed_stream.reconcile_activity"
        )
        await self.event_bus.publish(event, wait_for_completion=receipt.completion_signal)
        await await_publication_receipt(receipt)
