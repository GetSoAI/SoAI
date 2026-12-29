"""SoAI - MCP utility tools: list_dir, glob_files [backend/mcp/tools/file_listing_tools.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
import stat
import sys
from collections.abc import Iterator
from functools import partial
from threading import Event
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import cancellation_cleanup
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.concurrency.task_finalization import cancel_and_await_task
from core.files.protected_subtrees import is_protected_file_path
from core.timing.constants import STANDARD_DELAY_SEC
from mcp.tools.argument_fields import reject_unexpected_parameters
from mcp.tools.argument_scalars import parse_bool_strict_default, parse_int
from mcp.tools.error import MCPToolError, get_arg
from mcp.tools.files_access import resolve_existing_dir, run_workspace_file_read
from mcp.tools.glob_files_patterns import build_normalized_patterns_to_try
from mcp.tools.glob_files_sorting import GlobSearchProgress, collect_glob_matches_sorted
from mcp.tools.internal_protocols import MCPUtilityToolsProtocol
from mcp.tools.tool_call_row_scope import (
    active_tool_call_lacks_persisted_row,
    publish_running_tool_result,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = (
    "tool_glob_files",
    "tool_list_dir",
)

_DEFAULT_LIST_OFFSET: int = 1
_DEFAULT_LIST_LIMIT: int = 25
_DEFAULT_LIST_DEPTH: int = 2
_MAX_LIST_LIMIT: int = 2000
_MAX_LIST_DEPTH: int = 20

_DEFAULT_GLOB_LIMIT: int = 250
_MAX_GLOB_LIMIT: int = 5000
_DEFAULT_GLOB_SORT: str = "modified_desc"
_ALLOWED_LIST_DIR_KEYS: frozenset[str] = frozenset(
    {"path", "offset", "limit", "depth", "show_hidden"}
)
_ALLOWED_GLOB_FILES_KEYS: frozenset[str] = frozenset({"pattern", "path", "limit", "sort"})


def _is_hidden_entry(entry: os.DirEntry[str]) -> bool:
    if entry.name.startswith("."):
        return True
    if sys.platform == "win32":
        return bool(
            entry.stat(follow_symlinks=False).st_file_attributes & stat.FILE_ATTRIBUTE_HIDDEN
        )
    if sys.platform == "darwin":
        return bool(entry.stat(follow_symlinks=False).st_flags & stat.UF_HIDDEN)
    return False


def _collect_dir_entries_page(
    *,
    root_dir: str,
    depth: int,
    offset: int,
    limit: int,
    show_hidden: bool,
    protected_paths: tuple[str, ...],
    cancelled: Event,
) -> tuple[list[tuple[str, str]], int | None, bool, bool]:
    hidden_omitted = False

    def visit(current_dir: str, current_depth: int) -> Iterator[tuple[str, str]]:
        nonlocal hidden_omitted
        if cancelled.is_set() or current_depth > depth:
            return
        entries: list[os.DirEntry[str]] = []
        with os.scandir(current_dir) as directory:
            for entry in directory:
                if cancelled.is_set():
                    return
                if not show_hidden and _is_hidden_entry(entry):
                    if not hidden_omitted and not is_protected_file_path(
                        entry.path, protected_paths
                    ):
                        hidden_omitted = True
                    continue
                entries.append(entry)
        entries.sort(key=lambda entry: entry.name)
        for entry in entries:
            if cancelled.is_set():
                return
            entry_path = entry.path
            if is_protected_file_path(entry_path, protected_paths):
                continue
            is_dir = entry.is_dir(follow_symlinks=False)
            yield (entry_path, "directory" if is_dir else "file")
            if is_dir and current_depth < depth:
                yield from visit(entry_path, current_depth + 1)

    start_index = max(1, offset)
    stop_index_exclusive = start_index + max(1, limit)
    page: list[tuple[str, str]] = []
    scanned_entries = 0
    has_more = False
    for entry in visit(root_dir, 1):
        scanned_entries += 1
        if scanned_entries < start_index:
            continue
        if scanned_entries < stop_index_exclusive:
            page.append(entry)
            continue
        has_more = True
        break
    total_entries = None if has_more else scanned_entries
    return page, total_entries, has_more, hidden_omitted


def _resolve_listing_directory(
    utility_tools: MCPUtilityToolsProtocol,
    arguments: JSONDict,
    workspace_path: str,
) -> str:
    path_value = arguments.get("path")
    if path_value is not None and not isinstance(path_value, str):
        raise MCPToolError(-32602, "Path must be a string")
    normalized_path = path_value.strip() if isinstance(path_value, str) else ""
    if not normalized_path:
        return workspace_path
    return resolve_existing_dir(
        utility_tools, normalized_path, description="path", workspace_path=workspace_path
    )


def _list_dir(
    utility_tools: MCPUtilityToolsProtocol,
    arguments: JSONDict,
    cancelled: Event,
    workspace_path: str,
) -> JSONDict:
    resolved_dir = _resolve_listing_directory(utility_tools, arguments, workspace_path)

    offset = parse_int(
        arguments.get("offset"),
        default=_DEFAULT_LIST_OFFSET,
        min_value=1,
        max_value=10_000_000,
    )
    limit = parse_int(
        arguments.get("limit"),
        default=_DEFAULT_LIST_LIMIT,
        min_value=1,
        max_value=_MAX_LIST_LIMIT,
    )
    depth = parse_int(
        arguments.get("depth"),
        default=_DEFAULT_LIST_DEPTH,
        min_value=1,
        max_value=_MAX_LIST_DEPTH,
    )

    show_hidden = parse_bool_strict_default(
        arguments.get("show_hidden"), field_name="show_hidden", default=False
    )
    page, total_entries, has_more, hidden_omitted = _collect_dir_entries_page(
        show_hidden=show_hidden,
        root_dir=resolved_dir,
        depth=depth,
        offset=offset,
        limit=limit,
        protected_paths=utility_tools.protected_paths,
        cancelled=cancelled,
    )
    next_offset = offset + len(page) if has_more else None

    return {
        "path": resolved_dir,
        "offset": offset,
        "limit": limit,
        "depth": depth,
        "hidden_omitted": hidden_omitted,
        "total_entries": total_entries,
        "truncated": has_more,
        "has_more": has_more,
        "next_offset": next_offset,
        "entries": [{"path": path, "type": entry_type} for path, entry_type in page],
    }


async def tool_list_dir(utility_tools: MCPUtilityToolsProtocol, arguments: JSONDict) -> JSONDict:
    reject_unexpected_parameters(arguments, _ALLOWED_LIST_DIR_KEYS)
    cancelled = Event()
    return await run_workspace_file_read(
        utility_tools,
        partial(_list_dir, utility_tools, arguments, cancelled),
        task_name="mcp.files.listing",
        on_cancel=cancelled.set,
    )


def _glob_files(
    utility_tools: MCPUtilityToolsProtocol,
    arguments: JSONDict,
    normalized_pattern: str,
    patterns_to_try: list[str],
    cancelled: Event,
    progress: GlobSearchProgress,
    workspace_path: str,
) -> JSONDict:
    root_dir = _resolve_listing_directory(utility_tools, arguments, workspace_path)

    limit = parse_int(
        arguments.get("limit"),
        default=_DEFAULT_GLOB_LIMIT,
        min_value=1,
        max_value=_MAX_GLOB_LIMIT,
    )

    sort_value = arguments.get("sort")
    if sort_value is None:
        normalized_sort = _DEFAULT_GLOB_SORT
    else:
        if not isinstance(sort_value, str):
            raise MCPToolError(-32602, "Sort must be a string")
        normalized_sort = sort_value.strip() or _DEFAULT_GLOB_SORT

    try:
        search_result = collect_glob_matches_sorted(
            root_dir=root_dir,
            patterns_to_try=patterns_to_try,
            limit=limit,
            sort=normalized_sort,
            protected_paths=utility_tools.protected_paths,
            cancelled=cancelled,
            progress=progress,
        )
    except ValueError as exception:
        raise MCPToolError(-32602, str(exception)) from exception

    truncated = search_result.total_matches > limit
    return {
        "pattern": normalized_pattern,
        "path": root_dir,
        "limit": limit,
        "sort": normalized_sort,
        "total_matches": search_result.total_matches,
        "truncated": truncated,
        "matches": search_result.matches,
    }


async def tool_glob_files(utility_tools: MCPUtilityToolsProtocol, arguments: JSONDict) -> JSONDict:
    reject_unexpected_parameters(arguments, _ALLOWED_GLOB_FILES_KEYS)
    pattern = get_arg(arguments, "pattern")
    if not isinstance(pattern, str) or not pattern.strip():
        raise MCPToolError(-32602, "Pattern must be a non-empty string")
    normalized_pattern = pattern.strip()
    patterns_to_try = build_normalized_patterns_to_try(normalized_pattern)
    cancelled = Event()
    progress = GlobSearchProgress()
    scan = create_ephemeral_task(
        run_workspace_file_read(
            utility_tools,
            partial(
                _glob_files,
                utility_tools,
                arguments,
                normalized_pattern,
                patterns_to_try,
                cancelled,
                progress,
            ),
            task_name="mcp.files.listing",
            on_cancel=cancelled.set,
        ),
        name="mcp.glob_files.scan",
        log_exceptions=False,
    )
    previous = None
    try:
        while not scan.done():
            done, _pending = await asyncio.wait((scan,), timeout=STANDARD_DELAY_SEC)
            if (
                done
                or utility_tools.active_tool_call_context.get(None) is None
                or active_tool_call_lacks_persisted_row(utility_tools)
            ):
                break
            counts = progress.snapshot()
            if counts == previous:
                continue
            previous = counts
            if not await publish_running_tool_result(
                utility_tools,
                "glob_files",
                {"directories_scanned": counts[0], "matches_found": counts[1]},
            ):
                break
        return await scan
    finally:
        if not scan.done():
            cancelled.set()
            await cancellation_cleanup(cancel_and_await_task(scan), propagate_cancellation=True)
