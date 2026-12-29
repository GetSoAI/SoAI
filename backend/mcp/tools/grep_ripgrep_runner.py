"""SoAI - MCP grep_files ripgrep runner [backend/mcp/tools/grep_ripgrep_runner.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import nullcontext
from typing import TYPE_CHECKING

from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import StateError
from mcp.tools.grep_ripgrep_arguments import build_base_ripgrep_args
from mcp.tools.grep_ripgrep_run_content import run_content
from mcp.tools.grep_ripgrep_run_count import run_count
from mcp.tools.grep_types import GrepRequest, GrepResult

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.tool_calls.parallel_reads import ParallelReadBatch

__all__ = ("run_ripgrep",)


async def run_ripgrep(
    resolve_binary: Callable[[], Awaitable[str]],
    request: GrepRequest,
    slots: asyncio.BoundedSemaphore,
    parallel: ParallelReadBatch | None = None,
    *,
    file_content_pool: BoundedBlockingPool,
) -> GrepResult:
    if parallel is None:
        binary_path = await resolve_binary()
    else:
        installed = parallel.ripgrep_binary
        if installed is None:
            raise StateError("Parallel grep requires an installed ripgrep executable.")
        binary_path = installed
    async with parallel.grep_admission if parallel is not None else nullcontext():
        await slots.acquire()
    try:
        return await _run_mode(
            binary_path, request, file_content_pool=file_content_pool, parallel=parallel
        )
    finally:
        slots.release()


async def _run_mode(
    binary_path: str,
    request: GrepRequest,
    *,
    file_content_pool: BoundedBlockingPool,
    parallel: ParallelReadBatch | None,
) -> GrepResult:
    admission_lock = parallel.file_admission if parallel is not None else None
    args = await run_joined_thread_call(
        build_base_ripgrep_args,
        binary_path,
        request,
        task_name="mcp.ripgrep.arguments",
        retain_resources_until_complete=True,
        pool=file_content_pool,
        admission_lock=admission_lock,
    )
    if request.output_mode in ("files_with_matches", "count"):
        return await run_count(args, request)
    return await run_content(
        args, request, file_content_pool=file_content_pool, admission_lock=admission_lock
    )
