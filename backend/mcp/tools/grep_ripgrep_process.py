"""SoAI - MCP ripgrep subprocess lifecycle helpers for grep_files [backend/mcp/tools/grep_ripgrep_process.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import cancellation_cleanup, wait_for_task_completion
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.system.async_process_capture import terminate_and_drain_async_process
from core.system.async_process_spawning import (
    spawn_async_process,
    terminate_async_process_nowait,
    wait_for_async_process_exit,
)
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC
from mcp.tools.error import MCPToolError

if TYPE_CHECKING:
    from mcp.tools.grep_types import GrepRequest

__all__ = (
    "open_ripgrep_process",
    "finish_ripgrep_process",
    "terminate_process",
)


@asynccontextmanager
async def open_ripgrep_process(
    args: list[str],
    request: GrepRequest,
) -> AsyncGenerator[tuple[asyncio.subprocess.Process, asyncio.StreamReader, asyncio.Task[str]]]:
    spawn: asyncio.Task[asyncio.subprocess.Process] = create_ephemeral_task(
        spawn_async_process(
            args,
            cwd=request.search_root if request.candidate_file is None else None,
            stdin=None,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        ),
        name="mcp.ripgrep.spawn",
        log_exceptions=False,
    )
    process: asyncio.subprocess.Process | None = None
    stderr: asyncio.Task[str] | None = None
    try:
        spawned = await asyncio.shield(spawn)
        process = spawned
        if spawned.stdout is None:
            raise MCPToolError(-32603, "Ripgrep did not produce stdout.")
        stderr = create_ephemeral_task(
            _read_stderr(spawned), name="mcp.ripgrep.stderr", log_exceptions=False
        )
        yield spawned, spawned.stdout, stderr
    finally:
        await cancellation_cleanup(
            _finish_ripgrep_cleanup(spawn, process, stderr),
            propagate_cancellation=True,
            retain_resources_until_complete=True,
        )


async def _finish_ripgrep_cleanup(
    spawn: asyncio.Task[asyncio.subprocess.Process],
    process: asyncio.subprocess.Process | None,
    stderr: asyncio.Task[str] | None,
) -> None:
    if stderr is not None:
        stderr.cancel()
        await wait_for_task_completion(stderr, retain_resources_until_complete=True)
        if not stderr.cancelled():
            stderr.exception()
    if process is None:
        await wait_for_task_completion(spawn, retain_resources_until_complete=True)
        if spawn.cancelled() or spawn.exception() is not None:
            return
        process = spawn.result()
    open_pipes = any(
        reader is not None and not reader.at_eof() for reader in (process.stdout, process.stderr)
    )
    if process.returncode is None or open_pipes:
        await terminate_and_drain_async_process(process, operation="mcp.ripgrep.cleanup")


def terminate_process(proc: asyncio.subprocess.Process) -> None:
    terminate_async_process_nowait(proc)


def format_stderr_for_error(stderr_text: str) -> str:
    flattened = " ".join(line.strip() for line in stderr_text.splitlines() if line.strip())
    if not flattened:
        return ""
    if len(flattened) <= 400:
        return flattened
    return f"{flattened[:397]}..."


async def finish_ripgrep_process(
    proc: asyncio.subprocess.Process, stderr: asyncio.Task[str], *, truncated: bool
) -> None:
    if truncated:
        return
    stderr_text = await stderr
    await wait_for_async_process_exit(proc)
    _raise_for_returncode(proc, stderr_text=stderr_text)


async def _read_stderr(proc: asyncio.subprocess.Process) -> str:
    stderr = proc.stderr
    if stderr is None:
        return ""
    try:
        data = bytearray()
        async with asyncio.timeout(INTERACTIVE_TIMEOUT_SEC):
            while chunk := await stderr.read(8192):
                data.extend(chunk[: max(0, 8192 - len(data))])
    except OSError:
        return ""
    return data.decode("utf-8", errors="replace")


def _raise_for_returncode(
    proc: asyncio.subprocess.Process,
    *,
    stderr_text: str,
) -> None:
    if proc.returncode in (0, 1):
        return
    stderr_formatted = format_stderr_for_error(stderr_text)
    if proc.returncode == 2:
        suffix = f": {stderr_formatted}" if stderr_formatted else ""
        if "regex parse error" in stderr_text.lower():
            raise MCPToolError(-32602, f"Invalid regex pattern{suffix}")
        raise MCPToolError(-32602, f"Ripgrep error{suffix}")
    suffix = f" {stderr_formatted}" if stderr_formatted else ""
    raise MCPToolError(-32603, f"Ripgrep exited with non-zero status {proc.returncode}.{suffix}")
