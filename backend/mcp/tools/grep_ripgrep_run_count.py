"""SoAI - MCP ripgrep file and line counts for grep_files [backend/mcp/tools/grep_ripgrep_run_count.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from mcp.tools.error import MCPToolError
from mcp.tools.grep_ripgrep_arguments import resolve_search_target
from mcp.tools.grep_ripgrep_events import read_record_with_poll
from mcp.tools.grep_ripgrep_process import (
    finish_ripgrep_process,
    open_ripgrep_process,
    terminate_process,
)
from mcp.tools.grep_types import GrepFileMatch, GrepRequest, GrepResult

__all__ = ("run_count",)


async def run_count(args: list[str], request: GrepRequest) -> GrepResult:
    count_lines = request.output_mode == "count"
    args.extend(["-c", "--with-filename"] if count_lines else ["--files-with-matches"])
    args.extend(["--null", "-e", request.pattern, resolve_search_target(request)])
    files: list[GrepFileMatch] = []
    skipped = 0
    truncated = False
    async with open_ripgrep_process(args, request) as (proc, stdout, stderr):
        while record := await read_record_with_poll(stdout, proc, b"\0"):
            if not record.endswith(b"\0"):
                raise MCPToolError(-32603, "Incomplete ripgrep path.")
            if len(files) == request.head_limit:
                truncated = True
                terminate_process(proc)
                break
            count = 1
            if count_lines:
                raw_count = (await read_record_with_poll(stdout, proc)).strip()
                if not raw_count.isdigit():
                    raise MCPToolError(-32603, "Invalid ripgrep count.")
                count = int(raw_count)
            if skipped < request.offset:
                skipped += 1
                continue
            path = record[:-1].decode("utf-8", errors="replace")
            files.append(GrepFileMatch(path=path, match_count=count, lines=()))
        await finish_ripgrep_process(proc, stderr, truncated=truncated)
    return GrepResult(
        files=tuple(files),
        truncated=truncated,
        total_matches=sum(entry.match_count for entry in files),
        truncated_reason="head_limit" if truncated else None,
    )
