"""SoAI - Streaming bounded shell transcript search [backend/mcp/tools/shell_transcript_search.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.terminal.output_text import create_output_decoder, normalize_output_text
from core.terminal.shell_output_policy import DEFAULT_SHELL_OUTPUT_CHARS, MAX_SHELL_OUTPUT_CHARS
from core.types.json import JSONDict
from mcp.tools.shell_transcript_reads import ShellTranscriptSnapshot

__all__ = ("search_shell_output_snapshot",)

_SEARCH_BLOCK_BYTES: int = 64 * 1024
_SEARCH_MAX_LINES_PER_PAGE: int = 100_000


def _find_line_snippet(
    snapshot: ShellTranscriptSnapshot,
    *,
    line: int,
    start: int,
    query: str,
    case_sensitive: bool,
    max_chars: int,
) -> tuple[JSONDict | None, int]:
    file_handle = snapshot.file_handle
    if file_handle is None:
        return None, start
    position = start
    decoder = create_output_decoder()
    overlap = ""
    found: JSONDict | None = None
    block_bytes = max(_SEARCH_BLOCK_BYTES, min(snapshot.total_bytes, len(query) * 8))
    while position < snapshot.total_bytes:
        data = file_handle.readline(min(block_bytes, snapshot.total_bytes - position))
        if not data:
            break
        position += len(data)
        line_complete = data.endswith(b"\n")
        if found is None:
            text = overlap + normalize_output_text(
                decoder.decode(
                    data,
                    final=line_complete
                    or snapshot.stream_complete
                    and position == snapshot.total_bytes,
                )
            )
            searchable = text if case_sensitive else text.lower()
            match = searchable.find(query)
            if match >= 0:
                if not case_sensitive and len(searchable) != len(text):
                    normalized_length = 0
                    for original_index, character in enumerate(text):
                        normalized_length += len(character.lower())
                        if normalized_length > match:
                            match = original_index
                            break
                snippet_start = max(0, match - max_chars // 4)
                snippet = text[snippet_start : snippet_start + max_chars].rstrip("\n")
                found = {"line": line, "content": normalize_output_text(snippet)}
                if (
                    snippet_start
                    or not line_complete
                    and position < snapshot.total_bytes
                    or len(text.rstrip("\n")) > max_chars
                    or overlap
                ):
                    found["content_is_truncated"] = True
                    found["output_offset_bytes"] = start
            else:
                overlap = text[-max(1, len(query) - 1) :]
        if line_complete:
            break
    return found, position


def search_shell_output_snapshot(
    snapshot: ShellTranscriptSnapshot,
    *,
    query: str,
    offset: int,
    limit: int,
    case_sensitive: bool,
    max_chars: int = DEFAULT_SHELL_OUTPUT_CHARS,
) -> JSONDict:
    normalized_query = query if case_sensitive else query.lower()
    remaining = min(MAX_SHELL_OUTPUT_CHARS, max(1, max_chars))
    matches: list[JSONDict] = []
    next_offset: int | None = None
    start_line = max(1, min(offset, snapshot.total_lines + 1))
    position = snapshot.line_start(start_line - 1)
    if snapshot.file_handle is not None:
        snapshot.file_handle.seek(position)
    last_line = min(snapshot.total_lines, start_line + _SEARCH_MAX_LINES_PER_PAGE - 1)
    for line in range(start_line, last_line + 1):
        found, position = _find_line_snippet(
            snapshot,
            line=line,
            start=position,
            query=normalized_query,
            case_sensitive=case_sensitive,
            max_chars=max(1, remaining),
        )
        if found is None:
            continue
        if len(matches) >= limit or remaining <= 0:
            next_offset = line
            break
        content = found["content"]
        if isinstance(content, str):
            remaining -= len(content)
        matches.append(found)
    scan_limited = next_offset is None and last_line < snapshot.total_lines
    if scan_limited:
        next_offset = last_line + 1
    return {
        "query": query,
        "offset": start_line,
        "limit": limit,
        "total_lines": snapshot.total_lines,
        "returned_matches": len(matches),
        "next_offset": next_offset,
        "has_more": next_offset is not None,
        "search_scan_limited": scan_limited,
        "transcript_truncated": snapshot.truncated,
        "matches": matches,
    }
