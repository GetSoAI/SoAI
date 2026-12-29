"""SoAI - MCP ripgrep --json event parsing for grep_files [backend/mcp/tools/grep_ripgrep_events.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from core.concurrency.joined_thread_call import run_joined_thread_call
from core.config.byte_sizes import MIB_BYTES
from core.serialization.json_parsing import parse_json_dict
from core.system.async_process_spawning import terminate_async_process_nowait
from core.timing.constants import ASYNC_POLL_SLICE_SEC
from core.validation.integers import is_non_negative_strict_int, is_strict_int
from mcp.tools.error import MCPToolError
from mcp.tools.grep_types import GrepFileMatch, GrepLineHit, GrepRequest

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "consume_json_events",
    "read_record_with_poll",
)


_MAX_RECORD_BYTES = 12 * MIB_BYTES
_MAX_EXCERPT_CHARS = 2048
_MAX_INLINE_EVENT_BYTES = 8192


async def read_record_with_poll(
    stdout: asyncio.StreamReader,
    proc: asyncio.subprocess.Process,
    delimiter: bytes = b"\n",
) -> bytes:
    prefix = bytearray()
    while True:
        try:
            line = await asyncio.wait_for(stdout.readuntil(delimiter), timeout=ASYNC_POLL_SLICE_SEC)
        except asyncio.LimitOverrunError as overflow:
            if len(prefix) + overflow.consumed > _MAX_RECORD_BYTES:
                raise MCPToolError(
                    -32602,
                    "Search record exceeds the safe size. Narrow the pattern or use count mode.",
                ) from overflow
            async with asyncio.timeout(ASYNC_POLL_SLICE_SEC):
                prefix.extend(await stdout.readexactly(overflow.consumed))
            continue
        except asyncio.IncompleteReadError as incomplete:
            line = incomplete.partial
        except TimeoutError:
            if proc.returncode is not None and stdout.at_eof():
                return bytes(prefix)
            continue
        if len(prefix) + len(line) > _MAX_RECORD_BYTES:
            raise MCPToolError(
                -32602, "Search record exceeds the safe size. Narrow the pattern or use count mode."
            )
        if prefix:
            prefix.extend(line)
            return bytes(prefix)
        return line


def _parse_event(
    chunk: bytes, include_hits: bool
) -> tuple[str | None, str | None, GrepLineHit | None, int]:
    event = parse_json_dict(chunk, field="ripgrep json event")
    event_type = event.get("type")
    if not isinstance(event_type, str):
        return None, None, None, 0
    if event_type == "begin":
        return event_type, _event_path(event), None, 0
    if include_hits and event_type == "end":
        data = event.get("data")
        stats = data.get("stats") if isinstance(data, dict) else None
        matched_lines = stats.get("matched_lines") if isinstance(stats, dict) else None
        if not is_non_negative_strict_int(matched_lines):
            raise MCPToolError(-32603, "Invalid ripgrep matching line count.")
        return event_type, None, None, matched_lines
    if include_hits and event_type in ("match", "context"):
        return event_type, None, _line_hit_from_event(event, is_context=event_type == "context"), 0
    return event_type, None, None, 0


async def consume_json_events(
    stdout: asyncio.StreamReader,
    proc: asyncio.subprocess.Process,
    request: GrepRequest,
    *,
    file_content_pool: BoundedBlockingPool,
    admission_lock: asyncio.Lock | None,
) -> tuple[list[GrepFileMatch], bool]:
    files: list[GrepFileMatch] = []
    current_path: str | None = None
    current_lines: list[GrepLineHit] = []
    skipped = 0
    retained_chars = 0
    truncated = False
    while True:
        chunk = await read_record_with_poll(stdout, proc)
        if not chunk:
            break
        include_hits = skipped >= request.offset
        if len(chunk) > _MAX_INLINE_EVENT_BYTES:
            event_type, path, hit, matched_lines = await run_joined_thread_call(
                _parse_event,
                chunk,
                include_hits,
                task_name="mcp.ripgrep.event",
                pool=file_content_pool,
                admission_lock=admission_lock,
                retain_resources_until_complete=True,
            )
        else:
            event_type, path, hit, matched_lines = _parse_event(chunk, include_hits)
        if event_type == "begin":
            if len(files) == request.head_limit:
                truncated = True
                terminate_async_process_nowait(proc)
                break
            current_path = path
            current_lines = []
            continue
        if not include_hits:
            if event_type == "end":
                skipped += 1
            continue
        if event_type in ("match", "context"):
            if hit is not None:
                retained_chars += len(hit.text) + 128
                if retained_chars > 8 * MIB_BYTES:
                    raise MCPToolError(
                        -32602,
                        "Search output too large. Reduce head_limit, max_count_per_file or context.",
                    )
                current_lines.append(hit)
            continue
        if event_type == "end":
            if current_path is not None and (matched_lines > 0 or current_lines):
                files.append(
                    GrepFileMatch(
                        path=current_path,
                        match_count=matched_lines,
                        lines=tuple(current_lines),
                    ),
                )
            current_path = None
            current_lines = []
    return files, truncated


def _event_path(event: JSONDict) -> str | None:
    data = event.get("data")
    if not isinstance(data, dict):
        return None
    path_section = data.get("path")
    if not isinstance(path_section, dict):
        return None
    text_value = path_section.get("text")
    if isinstance(text_value, str) and text_value:
        return text_value
    bytes_value = path_section.get("bytes")
    if isinstance(bytes_value, str) and bytes_value:
        return bytes_value
    return None


def _line_hit_from_event(event: JSONDict, *, is_context: bool) -> GrepLineHit | None:
    data = event.get("data")
    if not isinstance(data, dict):
        return None
    line_number_value: JSONValue = data.get("line_number")
    if not is_strict_int(line_number_value):
        return None
    lines_section = data.get("lines")
    if not isinstance(lines_section, dict):
        return None
    text_value = lines_section.get("text")
    if isinstance(text_value, str):
        text = text_value.removesuffix("\n").removesuffix("\r")
    else:
        bytes_value = lines_section.get("bytes")
        if not isinstance(bytes_value, str):
            return None
        text = bytes_value.rstrip("\n").rstrip("\r")
    if len(text) <= _MAX_EXCERPT_CHARS:
        return GrepLineHit(line_number=int(line_number_value), text=text, is_context=is_context)
    if not isinstance(text_value, str):
        raise MCPToolError(-32602, "Match is not UTF-8 text. Use count or files_with_matches mode.")
    details: JSONDict = {
        "text_truncated": True,
        "end_line_number": line_number_value + text.count("\n"),
        "continuation": (
            "Use read_file mode=slice, render=raw, offset=line_number, limit=1, character_offset=0. "
            "Follow next_character_offset on that line until null. Then increment offset and reset "
            "character_offset=0 for each line through end_line_number inclusive."
        ),
    }
    start = end = 0
    if not is_context:
        matches = data.get("submatches")
        if not isinstance(matches, list) or not matches or not isinstance(matches[0], dict):
            raise MCPToolError(-32603, "Missing ripgrep match position.")
        first = matches[0]
        start_byte = first.get("start")
        end_byte = first.get("end")
        encoded = text_value.encode("utf-8")
        if (
            not is_non_negative_strict_int(start_byte)
            or not is_non_negative_strict_int(end_byte)
            or not start_byte <= end_byte <= len(encoded)
        ):
            raise MCPToolError(-32603, "Invalid ripgrep match position.")
        left_byte = start_byte
        right_byte = end_byte
        while 0 < left_byte < len(encoded) and encoded[left_byte] & 0xC0 == 0x80:
            left_byte -= 1
        while right_byte < len(encoded) and encoded[right_byte] & 0xC0 == 0x80:
            right_byte += 1
        if left_byte != start_byte or right_byte != end_byte:
            details.update(match_start_byte=start_byte, match_end_byte=end_byte)
        start = len(encoded[:left_byte].decode("utf-8"))
        end = start + len(encoded[left_byte:right_byte].decode("utf-8"))
        details.update(match_start=start, match_end=end)
        if end > len(text):
            text = text_value[:end]
    details["source_length"] = len(text)
    padding = max(0, (_MAX_EXCERPT_CHARS - (end - start)) // 2)
    left = min(len(text) - _MAX_EXCERPT_CHARS, max(0, start - padding))
    details["excerpt_offset"] = left
    return GrepLineHit(
        line_number=int(line_number_value),
        text=text[left : left + _MAX_EXCERPT_CHARS],
        is_context=is_context,
        excerpt=details,
    )
