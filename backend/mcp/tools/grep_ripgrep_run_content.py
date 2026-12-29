"""SoAI - MCP ripgrep --json content mode for grep_files [backend/mcp/tools/grep_ripgrep_run_content.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from mcp.tools.grep_ripgrep_arguments import resolve_search_target
from mcp.tools.grep_ripgrep_events import consume_json_events
from mcp.tools.grep_ripgrep_process import (
    finish_ripgrep_process,
    open_ripgrep_process,
)
from mcp.tools.grep_types import GrepRequest, GrepResult

if TYPE_CHECKING:
    import asyncio

    from core.concurrency.bounded_blocking import BoundedBlockingPool

__all__ = ("run_content",)


async def run_content(
    args: list[str],
    request: GrepRequest,
    *,
    file_content_pool: BoundedBlockingPool,
    admission_lock: asyncio.Lock | None,
) -> GrepResult:
    args.append("--json")
    if request.multiline:
        args.extend(["-U", "--multiline-dotall"])
    if request.before_context > 0:
        args.extend(["-B", str(request.before_context)])
    if request.after_context > 0:
        args.extend(["-A", str(request.after_context)])
    args.extend(["-m", str(request.max_count_per_file)])
    args.extend(["-e", request.pattern])
    args.append(resolve_search_target(request))
    async with open_ripgrep_process(args, request) as (proc, stdout, stderr):
        files, truncated = await consume_json_events(
            stdout,
            proc,
            request,
            file_content_pool=file_content_pool,
            admission_lock=admission_lock,
        )
        await finish_ripgrep_process(proc, stderr, truncated=truncated)
    return GrepResult(
        files=tuple(files),
        truncated=truncated,
        total_matches=sum(entry.match_count for entry in files),
        truncated_reason="head_limit" if truncated else None,
    )
