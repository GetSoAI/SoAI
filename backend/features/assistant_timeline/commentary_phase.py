"""SoAI - Native commentary using the assistant preface timeline [backend/features/assistant_timeline/commentary_phase.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import ModelOutputContractError
from core.openai.thinking_preface_display import (
    INLINE_THINKING_PREFACE_MAX_CHARS,
    THINKING_PREFACE_STREAM_MAX_DELAY_MS,
    THINKING_PREFACE_STREAM_MIN_CHARS,
)
from core.timing.epoch import epoch_ms
from core.timing.monotonic import monotonic_ms
from features.agent.runtime.injected_prompt_echo_stripping import resolve_streaming_echo_prefix
from features.assistant_timeline.assistant_text import flush_assistant_visible_chronology_locked
from features.assistant_timeline.processing_activity_support import can_start_timeline_activity
from features.assistant_timeline.publish import ensure_chat_stream_publish_lock
from features.assistant_timeline.thinking_phase import build_thinking_phase
from features.assistant_timeline.thinking_phase_state import (
    CommentaryPhaseState,
    next_thinking_phase_id,
)
from features.assistant_timeline.thinking_phase_upsert import (
    publish_thinking_phase_payload_locked,
    resolve_committed_phase_preface,
)
from features.assistant_timeline.tool_events_flushing import flush_pending_tool_events_locked

if TYPE_CHECKING:
    from core.openai.responses_commentary import ResponsesCommentary
    from features.assistant_timeline.stream_finalize_context import ChatStreamFinalizeContext


__all__ = ("consume_commentary", "finalize_commentary_locked")


async def consume_commentary(
    context: ChatStreamFinalizeContext, record: ResponsesCommentary
) -> None:
    async with ensure_chat_stream_publish_lock(context.runtime):
        if not can_start_timeline_activity(context.runtime):
            return
        if context.runtime.validate_non_agent_visible_output is not None:
            context.thinking_state.deferred_commentary.append(record)
            return
        await _consume_commentary_locked(context, record)


async def _consume_commentary_locked(
    context: ChatStreamFinalizeContext, record: ResponsesCommentary
) -> None:
    state = context.thinking_state.commentary
    if state is None:
        if not record.text:
            return
        state = CommentaryPhaseState(
            item_id=record.item_id,
            phase_id=next_thinking_phase_id(context.thinking_state),
            started_at_ms=epoch_ms(),
        )
        context.thinking_state.commentary = state
    if state.item_id != record.item_id:
        raise ModelOutputContractError("Commentary items overlap in the conversation stream.")
    if record.text:
        state.parts.append(record.text)
        state.characters += len(record.text)
    status = "completed" if record.complete else "error"
    await publish_commentary_locked(context, status=status if record.finished else "running")
    if record.finished:
        context.thinking_state.commentary = None


async def publish_commentary_locked(context: ChatStreamFinalizeContext, *, status: str) -> None:
    state = context.thinking_state.commentary
    if state is None:
        return
    now_ms = monotonic_ms()
    available = state.characters - state.published_characters
    if status == "running" and state.published_characters:
        if available <= 0:
            return
        if state.published_characters > INLINE_THINKING_PREFACE_MAX_CHARS:
            if available < max(THINKING_PREFACE_STREAM_MIN_CHARS, state.published_characters // 4):
                return
        elif (
            available < THINKING_PREFACE_STREAM_MIN_CHARS
            and now_ms - state.last_emit_ms < THINKING_PREFACE_STREAM_MAX_DELAY_MS
        ):
            return
    text = "".join(state.parts)
    if not state.prefix_resolved:
        decision = resolve_streaming_echo_prefix(text)
        if decision is None:
            return
        text = decision.sanitized_text
        state.parts = [text]
        state.characters = len(text)
        state.prefix_resolved = True
    if not text.strip():
        return
    if state.sequence_index is None:
        await flush_pending_tool_events_locked(
            runtime=context.runtime,
            database_messages=context.database_messages,
            database_tool_calls=context.database_tool_calls,
            event_bus=context.event_bus,
        )
        state.anchor_position = await flush_assistant_visible_chronology_locked(
            runtime=context.runtime,
            database_messages=context.database_messages,
            event_bus=context.event_bus,
        )
        state.sequence_index = len(context.thinking_phases)
    payload = build_thinking_phase(
        phase_id=state.phase_id,
        sequence_index=state.sequence_index,
        anchor_type="position",
        anchor_call_id=None,
        anchor_position=state.anchor_position,
        phase_text=text,
        duration_ms=None if status == "running" else max(0, epoch_ms() - state.started_at_ms),
        status=status,
        started_at_ms=state.started_at_ms,
        committed_preface_text=(
            resolve_committed_phase_preface(context.thinking_phases[state.sequence_index])
            if state.sequence_index < len(context.thinking_phases)
            else None
        ),
    )
    if payload is None:
        return
    await publish_thinking_phase_payload_locked(
        runtime=context.runtime,
        thinking_phases=context.thinking_phases,
        database_messages=context.database_messages,
        event_bus=context.event_bus,
        phase_payload=payload,
    )
    state.published_characters = state.characters
    state.last_emit_ms = now_ms


async def finalize_commentary_locked(context: ChatStreamFinalizeContext, *, status: str) -> None:
    deferred = context.thinking_state.deferred_commentary
    if context.runtime.terminal_finalization_started:
        if status == "completed":
            for record in deferred:
                await _consume_commentary_locked(context, record)
        deferred.clear()
    await publish_commentary_locked(context, status=status)
    context.thinking_state.commentary = None
