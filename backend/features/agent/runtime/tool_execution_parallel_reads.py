"""SoAI - Assistant parallel read eligibility [backend/features/agent/runtime/tool_execution_parallel_reads.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from core.agent_tool_policy import is_builtin_parallel_read
from core.runtime.request_context_cloning import clone_request_context
from core.runtime.soai_identifiers import create_prefixed_hex_id
from core.skills.execution_policy import skill_tool_is_permitted
from core.tool_calls.parallel_reads import ParallelReadBatch, ParallelReadResult
from core.tool_calls.plan_mode_policy import plan_mode_block_reason
from features.agent.runtime.tool_approval_gate import tool_approval_requirement
from features.agent.runtime.tool_call_execution_support import serialize_tool_arguments_for_event
from features.agent.runtime.tool_execution_single_call import finish_tool_call_with_agent_events
from features.agent.runtime.tool_execution_steer_interrupt import AgentTurnInterruptedBySteer

if TYPE_CHECKING:
    from core.events.types_base import Event
    from core.logging.protocols import LoggerProtocol
    from core.orchestrator.types import MCPToolContext
    from core.runtime.request_context import RequestContext
    from core.tool_calls.protocols import ToolCallProcessingProtocol
    from core.types.json import JSONDict
    from features.agent.runtime.tool_call_execution_support import (
        AgentToolCallExecutionOutcome,
        AgentToolCallPostprocessContext,
        AgentToolCallPostprocessResult,
    )

__all__ = ("execute_parallel_read_group", "find_parallel_read_group")


async def find_parallel_read_group(
    calls: list[JSONDict],
    start: int,
    *,
    request_context: RequestContext,
    tool_context: MCPToolContext,
    tool_call_processor: ToolCallProcessingProtocol,
) -> tuple[int, str | None]:
    end = start
    ripgrep_binary = None
    while end < len(calls):
        name = str(calls[end].get("name") or "").strip()
        if not is_builtin_parallel_read(name) or not skill_tool_is_permitted(
            request_context.skill_execution_context, name
        ):
            break
        entry = tool_context.tool_map.get(name)
        if (
            entry is None
            or entry.get("server_id") is not None
            or tool_approval_requirement(entry) is not False
        ):
            break
        if request_context.agent_mode == "plan" and plan_mode_block_reason(name, entry) is not None:
            break
        if name == "grep_files" and ripgrep_binary is None:
            try:
                ripgrep_binary = await tool_call_processor.find_installed_ripgrep()
            except TimeoutError:
                break
            if ripgrep_binary is None:
                break
        end += 1
    return end, ripgrep_binary


async def execute_parallel_read_group(
    *,
    group: list[JSONDict],
    all_calls: list[JSONDict],
    outcomes: list[AgentToolCallExecutionOutcome],
    workspace_path: str,
    ripgrep_binary: str | None,
    request_context: RequestContext,
    tool_context: MCPToolContext,
    tool_call_processor: ToolCallProcessingProtocol,
    logger: LoggerProtocol,
    deadline_monotonic: float | None,
    can_admit: Callable[[], Awaitable[bool]],
    persist_progress: (
        Callable[[list[JSONDict], list[AgentToolCallExecutionOutcome]], Awaitable[None]] | None
    ),
    next_action_sequence: Callable[[], Awaitable[int]],
    publish_event: Callable[[Event], Awaitable[None]],
    postprocess_tool_result: (
        Callable[[AgentToolCallPostprocessContext], Awaitable[AgentToolCallPostprocessResult]]
        | None
    ),
) -> None:
    for call in group:
        if not str(call.get("id") or "").strip():
            call["id"] = create_prefixed_hex_id("call")
    if persist_progress is not None:
        await persist_progress(all_calls, outcomes)
    start = len(outcomes)

    async def publish_prefix(results: list[ParallelReadResult]) -> None:
        offset = len(outcomes) - start
        for call, result in zip(group[offset : offset + len(results)], results, strict=True):
            call["started_at_ms"] = result.started_at_ms
            call["duration_ms"] = result.duration_ms
            outcomes.append(
                await finish_tool_call_with_agent_events(
                    result=result.result,
                    tool_call_id=str(call["id"]).strip(),
                    tool_name=str(call["name"]).strip(),
                    tool_arguments=serialize_tool_arguments_for_event(call),
                    started_at_ms=result.started_at_ms,
                    duration_ms=result.duration_ms,
                    logger=logger,
                    turn_id=request_context.agent_turn_id or "",
                    iteration_index=request_context.agent_iteration_index or 0,
                    user_id=tool_context.user_id,
                    conv_id=tool_context.conv_id,
                    next_action_sequence=next_action_sequence,
                    publish_event=publish_event,
                    postprocess_tool_result=postprocess_tool_result,
                )
            )
        if persist_progress is not None:
            await persist_progress(all_calls, outcomes)

    await tool_call_processor.execute_parallel_reads(
        request_context=clone_request_context(
            request_context,
            parallel_read_batch=ParallelReadBatch(workspace_path, ripgrep_binary),
        ),
        tool_context=tool_context,
        raw_tool_calls=group,
        logger=logger,
        deadline_monotonic=deadline_monotonic,
        can_admit=can_admit,
        publish_prefix=publish_prefix,
    )
    if len(outcomes) - start != len(group):
        raise AgentTurnInterruptedBySteer(len(outcomes))
