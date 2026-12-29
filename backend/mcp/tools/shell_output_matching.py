"""SoAI - Shell output pattern matching [backend/mcp/tools/shell_output_matching.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

import regex

from core.concurrency.bounded_blocking import BoundedBlockingTimeoutBase, run_bounded_blocking_call
from core.errors.exceptions import PayloadTooLargeError, StateError
from core.terminal.shell_output_policy import MAX_SHELL_OUTPUT_CHARS
from core.timing.monotonic import monotonic_ms
from mcp.tools.error import MCPToolError

if TYPE_CHECKING:
    from collections.abc import Callable

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.mcp.runtime_types import ShellSession
    from core.terminal.output_buffer import TerminalOutputBuffer
    from core.types.json import JSONValue

__all__ = (
    "MAX_SHELL_WAIT_PATTERN_CHARS",
    "ShellOutputLineMatcher",
    "compile_shell_wait_pattern",
)

MAX_SHELL_WAIT_PATTERN_CHARS = 512
_LINE_MATCH_TIMEOUT_SEC = 0.05
_RETAINED_OUTPUT_GUIDANCE = (
    "Use shell_output_read or shell_output_search to inspect retained output."
)


def compile_shell_wait_pattern(value: JSONValue) -> regex.Pattern[str] | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise MCPToolError(-32602, "pattern must be a non-empty string")
    if len(value) > MAX_SHELL_WAIT_PATTERN_CHARS:
        raise MCPToolError(
            -32602,
            f"pattern must be at most {MAX_SHELL_WAIT_PATTERN_CHARS} characters",
        )
    try:
        return regex.compile(value)
    except regex.error as exception:
        raise MCPToolError(-32602, f"Invalid regex pattern: {exception}") from exception


class ShellOutputLineMatcher:

    def __init__(self, pattern: regex.Pattern[str], *, offset: int = 0) -> None:
        self._pattern = pattern
        self._offset = offset
        self._prefix_loaded = False
        self._fragments: list[str] = []
        self._line_chars = 0
        self.matched_line: str | None = None

    def _append_fragment(self, fragment: str) -> None:
        self._line_chars += len(fragment)
        if self._line_chars > MAX_SHELL_OUTPUT_CHARS:
            raise PayloadTooLargeError(
                f"A shell output line exceeds the {MAX_SHELL_OUTPUT_CHARS:,}-character matching limit. {_RETAINED_OUTPUT_GUIDANCE}"
            )
        if fragment:
            self._fragments.append(fragment)

    def _take_line(self) -> str:
        line = "".join(self._fragments)
        self._fragments.clear()
        self._line_chars = 0
        return line

    def _match_line(self, line: str, timeout_seconds: float) -> None:
        candidate = line.rstrip("\r")
        try:
            if self._pattern.search(candidate, timeout=timeout_seconds) is not None:
                self.matched_line = candidate
        except TimeoutError as exception:
            raise MCPToolError(
                -32602,
                "The shell_wait pattern exceeded its matching time limit. Use a simpler pattern.",
            ) from exception

    def observe(self, text: str) -> bool:
        if self.matched_line is not None:
            return True
        lines = text.split("\n")
        tail = lines.pop()
        deadline_ms = monotonic_ms() + int(_LINE_MATCH_TIMEOUT_SEC * 1_000)
        for line in lines:
            self._append_fragment(line)
            self._match_line(self._take_line(), max(0, deadline_ms - monotonic_ms()) / 1_000)
            if self.matched_line is not None:
                return True
        self._append_fragment(tail)
        return False

    def finish(self) -> bool:
        if self.matched_line is None and self._line_chars:
            self._match_line(self._take_line(), _LINE_MATCH_TIMEOUT_SEC)
        return self.matched_line is not None

    def _load_prefix(self, buffer: TerminalOutputBuffer) -> None:
        prefix = buffer.read_range(max(0, self._offset - MAX_SHELL_OUTPUT_CHARS - 1), self._offset)
        boundary = prefix.output.rfind("\n")
        if boundary == -1 and prefix.start > 0 and len(prefix.output) <= MAX_SHELL_OUTPUT_CHARS:
            raise _unavailable_matching_output()
        self._append_fragment(prefix.output[boundary + 1 :])
        self._prefix_loaded = True

    async def observe_retained(
        self,
        session: ShellSession,
        *,
        pool: BoundedBlockingPool,
        deadline: MonotonicDeadline,
        finish: bool = False,
        include_previous_tail: bool = False,
    ) -> bool:
        if self.matched_line is not None:
            return True
        buffer = session.output_text
        target = session.output_drain_offset_chars
        if not self._prefix_loaded and (self._offset < target or include_previous_tail):
            self._load_prefix(buffer)
        while self._offset < target:
            span = buffer.read_range(
                self._offset, min(target, self._offset + MAX_SHELL_OUTPUT_CHARS)
            )
            if span.start != self._offset or not span.output:
                raise _unavailable_matching_output()
            matched = await self._evaluate(pool, deadline, self.observe, span.output)
            self._offset = span.end
            if matched:
                return True
        if finish and self._line_chars:
            return await self._evaluate(pool, deadline, self.finish)
        return self.matched_line is not None

    async def _evaluate[*Arguments](
        self,
        pool: BoundedBlockingPool,
        deadline: MonotonicDeadline,
        evaluate: Callable[[*Arguments], bool],
        *arguments: *Arguments,
    ) -> bool:
        remaining = deadline.remaining_seconds()
        if remaining > 0:
            try:
                return await run_bounded_blocking_call(
                    pool, evaluate, *arguments, total_timeout_sec=remaining
                )
            except BoundedBlockingTimeoutBase as exception:
                raise _matching_deadline_error() from exception
        raise _matching_deadline_error()


def _unavailable_matching_output() -> StateError:
    return StateError(
        f"Some shell output needed for matching is no longer retained. {_RETAINED_OUTPUT_GUIDANCE}"
    )


def _matching_deadline_error() -> StateError:
    return StateError(
        f"The shell wait ended before all observed output could be matched. {_RETAINED_OUTPUT_GUIDANCE}"
    )
