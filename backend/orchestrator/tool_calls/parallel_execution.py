"""SoAI - Ordered assistant parallel tool admission [backend/orchestrator/tool_calls/parallel_execution.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import cancellation_cleanup
from core.concurrency.task_groups import cancel_and_await
from core.concurrency.wait_race import wait_for_first_completed_tasks
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.timing.epoch import epoch_ms
from core.tool_calls.parallel_reads import PARALLEL_READ_LIMIT, ParallelReadResult
from orchestrator.tool_calls.execution import execute_single_tool_call
from orchestrator.tool_calls.execution_inputs import prepare_tool_call_execution_input

if TYPE_CHECKING:
    from core.logging.protocols import LoggerProtocol
    from core.orchestrator.types import MCPToolContext
    from core.runtime.request_context import RequestContext
    from core.types.json import JSONDict
    from orchestrator.tool_calls.dependencies import ToolCallProcessorDependencies

__all__ = ("run_parallel_reads",)


def _signal_admission(signal: asyncio.Event, _task: asyncio.Task[ParallelReadResult]) -> None:
    signal.set()


async def run_parallel_reads(
    deps: ToolCallProcessorDependencies,
    *,
    request_context: RequestContext,
    tool_context: MCPToolContext,
    calls: list[JSONDict],
    logger: LoggerProtocol,
    deadline_monotonic: float | None,
    can_admit: Callable[[], Awaitable[bool]],
    publish_prefix: Callable[[list[ParallelReadResult]], Awaitable[None]],
    limit: int = PARALLEL_READ_LIMIT,
) -> None:
    async def execute(call: JSONDict, admitted: asyncio.Event) -> ParallelReadResult:
        started = time.monotonic()
        started_at_ms = epoch_ms()
        result = await execute_single_tool_call(
            deps,
            request_context=request_context,
            tool_context=tool_context,
            tool_call=call,
            logger=logger,
            deadline_monotonic=deadline_monotonic,
            prepared_input=prepare_tool_call_execution_input(
                request_context=request_context, tool_context=tool_context, tool_call=call
            ),
            admission_complete=admitted,
        )
        return ParallelReadResult(result, started_at_ms, int((time.monotonic() - started) * 1000))

    pending: dict[asyncio.Task[ParallelReadResult], int] = {}
    completed: dict[int, ParallelReadResult] = {}
    next_call = 0
    next_result = 0
    admitting = True

    async def collect(done: set[asyncio.Task[ParallelReadResult]]) -> None:
        nonlocal next_result
        for task in done:
            result = task.result()
            completed[pending.pop(task)] = result
        prefix: list[ParallelReadResult] = []
        while next_result in completed:
            prefix.append(completed.pop(next_result))
            next_result += 1
        if prefix:
            await publish_prefix(prefix)

    try:
        while admitting or pending:
            await collect({task for task in pending if task.done()})
            if admitting and next_call < len(calls) and len(pending) < limit:
                admitting = await can_admit()
                if admitting:
                    admitted = asyncio.Event()
                    task = spawn_tracked_task(
                        execute(calls[next_call], admitted),
                        name=f"assistant-parallel-read:{request_context.agent_turn_id}:{next_call}",
                        logger=logger,
                        done_callback=partial(_signal_admission, admitted),
                        cancellation_binder=deps.cancellation_binder,
                        cancellation_id=request_context.cancellation_id,
                        owner="assistant_parallel_read",
                        finalizer_tracker=deps.finalizer_tracker,
                        owner_observes_result=True,
                    )
                    pending[task] = next_call
                    next_call += 1
                    await admitted.wait()
                    continue
            if not pending:
                break
            done = await wait_for_first_completed_tasks(set(pending), cancel_pending=False)
            await collect(done)
    finally:
        if pending:
            await cancellation_cleanup(
                cancel_and_await(pending, logger=logger),
                retain_resources_until_complete=True,
            )
