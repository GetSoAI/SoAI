"""SoAI - MCP shell transcript storage and reading [backend/mcp/tools/shell_transcript_store.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
import threading
from collections.abc import Generator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field

from core.config.byte_sizes import MIB_BYTES
from core.errors.exceptions import StateError
from core.filesystem.directory_removal import remove_directory_tree_if_present
from core.filesystem.open_files import open_binary
from core.terminal.shell_output_policy import DEFAULT_SHELL_OUTPUT_CHARS
from core.types.json import JSONDict
from mcp.tools.shell_transcript_index import ShellTranscriptIndex
from mcp.tools.shell_transcript_reads import ShellTranscriptSnapshot, build_shell_output_page
from mcp.tools.shell_transcript_search import search_shell_output_snapshot

__all__ = ("ShellTranscript", "build_empty_shell_output_payload")

_MAX_SHELL_TRANSCRIPT_BYTES: int = 64 * MIB_BYTES


@dataclass(slots=True)
class ShellTranscript:
    path: str
    total_bytes: int = 0
    delivered_offset_bytes: int = 0
    truncated: bool = False
    finished: bool = False
    lock: AbstractContextManager[bool] = field(default_factory=threading.RLock)
    cursor_lock: AbstractContextManager[bool] = field(default_factory=threading.Lock)
    incremental_request_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    active_reads: int = 0
    removal_requested: bool = False
    text_index: ShellTranscriptIndex = field(default_factory=ShellTranscriptIndex)

    def append(self, data: bytes) -> None:
        if not data:
            return
        with self.lock:
            if self.truncated or self.finished or self.removal_requested:
                return
            remaining = _MAX_SHELL_TRANSCRIPT_BYTES - self.total_bytes
            writable = data[:remaining]
            if len(writable) < len(data):
                self.truncated = True
            if not writable:
                return
            os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
            with open_binary(self.path, mode="ab") as file_handle:
                file_handle.write(writable)
            self.total_bytes += len(writable)
            self.text_index.append(writable)

    def finish(self) -> None:
        with self.lock:
            self.finished = True
            if not self.truncated:
                self.text_index.finish()

    @contextmanager
    def retain(self) -> Generator[None]:
        with self.lock:
            if self.removal_requested and not self.active_reads:
                raise StateError("Shell transcript is no longer retained.")
            self.active_reads += 1
        try:
            yield
        finally:
            with self.lock:
                self.active_reads -= 1
                if self.removal_requested and not self.active_reads:
                    remove_directory_tree_if_present(os.path.dirname(self.path))

    @contextmanager
    def open_snapshot(self) -> Generator[ShellTranscriptSnapshot]:
        with self.retain():
            with self.lock:
                file_handle = open_binary(self.path, mode="rb") if self.total_bytes else None
                snapshot = ShellTranscriptSnapshot(
                    file_handle=file_handle,
                    checkpoints=self.text_index.checkpoints,
                    total_bytes=self.total_bytes,
                    total_lines=self.text_index.total_lines,
                    truncated=self.truncated,
                    stream_complete=self.finished and not self.truncated,
                    checkpoint_count=len(self.text_index.checkpoints),
                )
            try:
                yield snapshot
            finally:
                if file_handle is not None:
                    file_handle.close()

    def read_incremental(self, *, limit: int, max_chars: int | None = None) -> JSONDict:
        with self.read_incremental_transaction(limit=limit, max_chars=max_chars) as result:
            return result

    @contextmanager
    def read_incremental_transaction(
        self, *, limit: int, max_chars: int | None = None
    ) -> Generator[JSONDict]:
        with self.cursor_lock:
            with self.open_snapshot() as snapshot:
                result = build_shell_output_page(
                    snapshot,
                    start=self.delivered_offset_bytes,
                    limit=limit,
                    max_chars=max_chars,
                )
            next_position = result["next_output_offset_bytes"]
            yield result
            if isinstance(next_position, int):
                self.delivered_offset_bytes = next_position

    def read_lines(
        self,
        *,
        offset: int,
        limit: int,
        from_end: bool,
        max_chars: int = DEFAULT_SHELL_OUTPUT_CHARS,
        output_offset_bytes: int | None = None,
    ) -> JSONDict:
        with self.open_snapshot() as snapshot:
            start_line = max(1, snapshot.total_lines - limit + 1) if from_end else offset
            start = snapshot.line_start(max(0, start_line - 1))
            if output_offset_bytes is not None:
                start = output_offset_bytes
            result = build_shell_output_page(
                snapshot, start=start, limit=limit, max_chars=max_chars
            )
            if output_offset_bytes is None:
                result["offset"] = start_line
            return result

    def search(
        self,
        *,
        query: str,
        offset: int,
        limit: int,
        case_sensitive: bool,
        max_chars: int = DEFAULT_SHELL_OUTPUT_CHARS,
    ) -> JSONDict:
        with self.open_snapshot() as snapshot:
            return search_shell_output_snapshot(
                snapshot,
                query=query,
                offset=offset,
                limit=limit,
                case_sensitive=case_sensitive,
                max_chars=max_chars,
            )

    def snapshot_page(self, *, limit: int, max_chars: int | None = None) -> JSONDict:
        with self.open_snapshot() as snapshot:
            return build_shell_output_page(snapshot, start=0, limit=limit, max_chars=max_chars)

    def remove(self) -> None:
        with self.lock:
            self.removal_requested = True
            if not self.active_reads:
                remove_directory_tree_if_present(os.path.dirname(self.path))


def build_empty_shell_output_payload(*, limit: int) -> JSONDict:
    return build_shell_output_page(
        ShellTranscriptSnapshot(None, (), 0, 0, False, True),
        start=0,
        limit=limit,
    )
