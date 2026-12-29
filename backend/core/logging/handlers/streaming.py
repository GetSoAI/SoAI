"""SoAI - Real-time log streaming handler and queue [backend/core/logging/handlers/streaming.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, override

from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_handled_exception
from core.logging.formatter_support import ROOT_LOGGER_NAME, resolve_log_level
from core.logging.handlers.retained_history import RetainedLogHistory
from core.logging.handlers.streaming_entries import (
    build_streaming_log_entry,
    clone_streaming_log_entry,
    prepare_streaming_log_record,
)
from core.logging.handlers.streaming_filter import StreamingFeedbackFilter
from core.types.json import JSONValue

if TYPE_CHECKING:
    from core.logging.handlers.retained_history import LogHistorySnapshot
    from core.types.json import JSONDict

__all__ = ("StreamingLogHandler",)

OPERATION_CORE_LOGGING_STREAMING_DISPATCH_MESSAGES = "core.logging.streaming.dispatch_messages"
OPERATION_CORE_LOGGING_STREAMING_EMIT_FORMAT_RECORD = "core.logging.streaming.emit.format_record"
OPERATION_CORE_LOGGING_STREAMING_EMIT_QUEUE = "core.logging.streaming.emit.queue"


NON_CRITICAL_STREAMING_EXCEPTIONS: tuple[type[Exception], ...] = (
    RuntimeError,
    TypeError,
    ValueError,
    LookupError,
    AttributeError,
    OSError,
)

_STREAMING_HANDLER_SOURCE_FILE: str = __file__
_QUEUE_FULL_WARNING_INTERVAL_SECONDS: float = 30.0


@dataclass(frozen=True, slots=True)
class ScopedLogListener:
    minimum_level: int
    watermark: int


class StreamingLogHandler(logging.Handler):
    def __init__(
        self,
        maxlen: int = 200,
        loop: asyncio.AbstractEventLoop | None = None,
        *,
        severity_history: bool = False,
    ) -> None:
        super().__init__()
        self.history = RetainedLogHistory(maxlen, severity_history=severity_history)
        self.queue = self.history.entries
        self._lock = threading.RLock()
        self.listeners: set[asyncio.Queue[JSONDict]] = set()
        self.loop = loop
        self._scoped_listeners: dict[asyncio.Queue[JSONDict], ScopedLogListener] = {}
        self._dispatch_scheduled_loop: asyncio.AbstractEventLoop | None = None
        self._pending_messages: deque[Mapping[str, JSONValue]] = deque(maxlen=maxlen)
        self._queue_full_last_warning_monotonic: float = 0.0
        self._queue_full_suppressed_warnings: int = 0
        self._total_dropped_messages: int = 0
        self.addFilter(StreamingFeedbackFilter(_STREAMING_HANDLER_SOURCE_FILE))

    @property
    def capacity(self) -> int:
        maxlen = self.queue.maxlen
        return maxlen if maxlen is not None else 0

    def clear_pending_messages(self) -> None:
        with self._lock:
            self._pending_messages.clear()

    def _deliver_batch_to_listener(
        self,
        queue: asyncio.Queue[JSONDict],
        messages: list[Mapping[str, JSONValue]],
    ) -> None:
        scoped = self._scoped_listeners.get(queue)
        dropped_count = 0
        for message_entry in messages:
            if scoped is not None and not self._matches_listener(message_entry, scoped):
                continue
            try:
                queue.put_nowait(
                    clone_streaming_log_entry(message_entry, scoped=scoped is not None)
                )
            except asyncio.QueueFull:
                dropped_count += 1
            except RuntimeError as exception:
                logging.getLogger(ROOT_LOGGER_NAME).debug(
                    "Failed to publish log message to listener: %s",
                    exception,
                )
                return
        if dropped_count > 0:
            self._total_dropped_messages += dropped_count
            now = time.monotonic()
            elapsed = now - self._queue_full_last_warning_monotonic
            if elapsed >= _QUEUE_FULL_WARNING_INTERVAL_SECONDS:
                suppressed = self._queue_full_suppressed_warnings
                self._queue_full_last_warning_monotonic = now
                self._queue_full_suppressed_warnings = 0
                if suppressed > 0:
                    logging.getLogger(ROOT_LOGGER_NAME).warning(
                        "Log listener queue full: %d message(s) dropped now, %d warning(s) suppressed since last report (total dropped: %d).",
                        dropped_count,
                        suppressed,
                        self._total_dropped_messages,
                    )
                else:
                    logging.getLogger(ROOT_LOGGER_NAME).warning(
                        "Log listener queue full: %d message(s) dropped (total dropped: %d).",
                        dropped_count,
                        self._total_dropped_messages,
                    )
            else:
                self._queue_full_suppressed_warnings += 1

    def add_listener(self, queue: asyncio.Queue[JSONDict]) -> None:
        with self._lock:
            self.listeners.add(queue)
            current_loop = self.loop
        if current_loop is None:
            try:
                self.set_loop(asyncio.get_running_loop())
            except RuntimeError as exception:
                logging.getLogger(ROOT_LOGGER_NAME).debug(
                    "Log listener loop unavailable: %s",
                    exception,
                )
        else:
            self._flush_pending_messages(current_loop)

    def remove_listener(self, queue: asyncio.Queue[JSONDict]) -> None:
        with self._lock:
            self.listeners.discard(queue)
            self._scoped_listeners.pop(queue, None)

    def set_loop(self, loop: asyncio.AbstractEventLoop | None) -> None:
        if loop is None:
            return
        with self._lock:
            self.loop = loop
            loop_running = loop.is_running()
            pending_messages_list = (
                list(self._pending_messages) if loop_running and self._pending_messages else []
            )
            if loop_running:
                self._pending_messages.clear()
            listener_list = list(self.listeners) if loop_running and self.listeners else []
            if loop_running:
                self._dispatch_messages(loop, listener_list, pending_messages_list)

    def _flush_pending_messages(self, loop: asyncio.AbstractEventLoop | None) -> None:
        if loop is None or not loop.is_running():
            return
        with self._lock:
            if loop is not self.loop or not self._pending_messages or (not self.listeners):
                return
            listener_list, pending_messages_list = (
                list(self.listeners),
                list(self._pending_messages),
            )
            self._pending_messages.clear()
            self._dispatch_messages(loop, listener_list, pending_messages_list)

    def _matches_listener(
        self, entry: Mapping[str, JSONValue], listener: ScopedLogListener
    ) -> bool:
        sequence = entry.get("sequence")
        level = entry.get("level")
        return (
            isinstance(sequence, int)
            and sequence > listener.watermark
            and isinstance(level, str)
            and resolve_log_level(level) >= listener.minimum_level
        )

    def _dispatch_messages(
        self,
        loop: asyncio.AbstractEventLoop,
        listeners: list[asyncio.Queue[JSONDict]],
        messages: list[Mapping[str, JSONValue]],
    ) -> None:
        if not listeners or not messages:
            return
        with self._lock:
            self._pending_messages.extend(messages)
            if loop.is_closed() or self._dispatch_scheduled_loop is loop:
                return
            self._dispatch_scheduled_loop = loop
        try:
            loop.call_soon_threadsafe(self._drain_dispatch, loop)
        except NON_CRITICAL_STREAMING_EXCEPTIONS as exception:
            with self._lock:
                if self._dispatch_scheduled_loop is loop:
                    self._dispatch_scheduled_loop = None
            log_handled_exception(
                logging.getLogger(ROOT_LOGGER_NAME),
                coerce_to_soai_error(
                    exception, operation=OPERATION_CORE_LOGGING_STREAMING_DISPATCH_MESSAGES
                ),
                message="Failed to enqueue log batch for streaming (non-critical).",
                operation=OPERATION_CORE_LOGGING_STREAMING_DISPATCH_MESSAGES,
                level="debug",
            )

    def _drain_dispatch(self, loop: asyncio.AbstractEventLoop) -> None:
        with self._lock:
            if self._dispatch_scheduled_loop is not loop:
                return
            self._dispatch_scheduled_loop = None
            if self.loop is not loop:
                return
            messages = list(self._pending_messages)
            self._pending_messages.clear()
            listeners = list(self.listeners)
        for queue in listeners:
            with self._lock:
                if queue not in self.listeners:
                    continue
                self._deliver_batch_to_listener(queue, messages)

    def register_scoped_listener(
        self, queue: asyncio.Queue[JSONDict], minimum_level: int
    ) -> tuple[int, LogHistorySnapshot]:
        with self._lock:
            watermark = self.history.sequence
            self._scoped_listeners[queue] = ScopedLogListener(minimum_level, watermark)
            self.listeners.add(queue)
            return watermark, self.history.snapshot(minimum_level)

    def get_recent(self, limit: int) -> list[JSONDict]:
        if limit <= 0:
            return []
        with self._lock:
            entries = list(self.queue)
        return [
            clone_streaming_log_entry(item)
            for item in (entries[-limit:] if limit < len(entries) else entries)
        ]

    @override
    def emit(self, record: logging.LogRecord) -> None:
        record_name = record.name
        try:
            summary_record = prepare_streaming_log_record(record)
            formatted_text = self.format(summary_record)
        except NON_CRITICAL_STREAMING_EXCEPTIONS as exception:
            coerced_error = coerce_to_soai_error(
                exception,
                operation="core.logging.streaming.emit.format_record",
            )
            log_handled_exception(
                logging.getLogger(ROOT_LOGGER_NAME),
                coerced_error,
                message="Failed to format log record for streaming (non-critical).",
                operation=OPERATION_CORE_LOGGING_STREAMING_EMIT_FORMAT_RECORD,
                level="debug",
            )
            self.handleError(record)
            return
        entry = build_streaming_log_entry(
            summary_record,
            formatted_text=formatted_text,
            logger_name=record_name,
            formatter=self.formatter,
        )
        listener_list: list[asyncio.Queue[JSONDict]] = []
        pending_messages_list: list[Mapping[str, JSONValue]] = []
        event_loop = None
        try:
            with self._lock:
                cloned_entry = self.history.append(entry, record.levelname)
                event_loop = self.loop
                if event_loop is None:
                    try:
                        event_loop = asyncio.get_running_loop()
                    except RuntimeError:
                        event_loop = None
                    else:
                        self.loop = event_loop
                if event_loop is None or not event_loop.is_running():
                    self._pending_messages.append(cloned_entry)
                    return
                listener_list = list(self.listeners)
                if listener_list and not any(
                    queue not in self._scoped_listeners
                    or self._matches_listener(cloned_entry, self._scoped_listeners[queue])
                    for queue in listener_list
                ):
                    return
                if self._pending_messages:
                    pending_messages_list.extend(self._pending_messages)
                    self._pending_messages.clear()
                pending_messages_list.append(cloned_entry)
                listener_list = list(self.listeners)
                self._dispatch_messages(event_loop, listener_list, pending_messages_list)
        except NON_CRITICAL_STREAMING_EXCEPTIONS as exception:
            coerced_error = coerce_to_soai_error(
                exception,
                operation="core.logging.streaming.emit.queue",
            )
            log_handled_exception(
                logging.getLogger(ROOT_LOGGER_NAME),
                coerced_error,
                message="Failed to append log record to streaming queue (non-critical).",
                operation=OPERATION_CORE_LOGGING_STREAMING_EMIT_QUEUE,
                level="debug",
            )
            self.handleError(record)
            return
