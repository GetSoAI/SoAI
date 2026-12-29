"""SoAI - Complete bounded output and diagnostic-tail capture [backend/core/system/bounded_stream_capture.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import codecs
import sys
from collections.abc import Awaitable, Callable
from threading import Lock, Thread

from core.concurrency.deadlines import MonotonicDeadline
from core.errors.exceptions import PayloadTooLargeError, ProcessError
from core.errors.unexpected_exceptions import TERMINAL_RUNTIME_EXCEPTIONS
from core.streaming.byte_chunks import ByteChunkBuffer
from core.system.bounded_stream_tail import BoundedStreamTail
from core.system.protocols import SynchronousBinaryStreamProtocol
from core.timing.constants import BACKGROUND_TIMEOUT_SEC

__all__ = ("SynchronousCommandStreams", "capture_bounded_stream", "capture_stream_tail")


async def capture_bounded_stream(
    reader: asyncio.StreamReader,
    maximum_bytes: int | None,
    *,
    sink: Callable[[bytes], Awaitable[None]] | None = None,
    sink_batch_bytes: int | None = None,
) -> bytes:
    batches = ByteChunkBuffer(sink_batch_bytes) if sink_batch_bytes is not None else None
    content = bytearray()
    captured_bytes = 0
    while True:
        chunk_bytes = (
            65536 if maximum_bytes is None else min(65536, maximum_bytes + 1 - captured_bytes)
        )
        try:
            chunk = await asyncio.wait_for(reader.read(chunk_bytes), timeout=BACKGROUND_TIMEOUT_SEC)
        except TimeoutError:
            continue
        if not chunk:
            if sink is not None and batches is not None and (remaining := batches.finish()):
                await sink(remaining)
            return bytes(content)
        captured_bytes += len(chunk)
        if maximum_bytes is not None and captured_bytes > maximum_bytes:
            content.clear()
            raise PayloadTooLargeError("Captured subprocess output exceeded its byte limit.")
        if sink is None:
            content.extend(chunk)
        elif batches is None:
            await sink(chunk)
        else:
            for batch in batches.append(chunk):
                await sink(batch)


async def capture_stream_tail(reader: asyncio.StreamReader, maximum_bytes: int | None) -> bytes:
    if maximum_bytes is None:
        return await capture_bounded_stream(reader, None)
    tail = BoundedStreamTail(maximum_bytes)
    await tail.drain(reader)
    return bytes(tail.content)


class SynchronousCommandStreams:
    def __init__(
        self,
        *,
        stdout: SynchronousBinaryStreamProtocol | None,
        stderr: SynchronousBinaryStreamProtocol | None,
        stdin: SynchronousBinaryStreamProtocol | None,
        input_bytes: bytes | None,
        maximum_bytes: int | None,
        on_output_line: Callable[[str], None] | None = None,
        encoding: str = "utf-8",
        errors: str = "replace",
    ) -> None:
        self.stdout = BoundedStreamTail(maximum_bytes if maximum_bytes is not None else sys.maxsize)
        self.stderr = BoundedStreamTail(maximum_bytes if maximum_bytes is not None else sys.maxsize)
        self._on_output_line = on_output_line
        self._output_lock = Lock()
        self._encoding = encoding
        self._errors = errors
        self._workers: list[Thread] = []
        self._failures: list[Exception] = []
        if stdout is None or stderr is None:
            raise ProcessError("Captured command streams are unavailable.")
        for stream, tail in ((stdout, self.stdout), (stderr, self.stderr)):
            self._workers.append(Thread(target=self._drain, args=(stream, tail), daemon=True))
        if stdin is not None:
            self._workers.append(
                Thread(target=self._feed, args=(stdin, input_bytes or b""), daemon=True)
            )

    def start(self) -> None:
        for worker in self._workers:
            worker.start()

    def _drain(self, stream: SynchronousBinaryStreamProtocol, tail: BoundedStreamTail) -> None:
        pending = ""
        try:
            decoder = codecs.getincrementaldecoder(self._encoding)(errors=self._errors)
            while chunk := stream.read(16384):
                previous_bytes = tail.received_bytes
                tail.append(chunk)
                if self._on_output_line is not None:
                    if tail.received_bytes > tail.maximum_bytes:
                        if previous_bytes <= tail.maximum_bytes:
                            if pending:
                                self._emit_line(pending.rstrip("\r\n"))
                            self._emit_line(
                                f"[live output truncated after {tail.maximum_bytes} bytes; diagnostic tail retained]"
                            )
                        pending = ""
                        continue
                    pending += decoder.decode(chunk)
                    while "\n" in pending or len(pending) >= 16384:
                        end = pending.find("\n")
                        length = end + 1 if 0 <= end < 16384 else 16384
                        self._emit_line(pending[:length].rstrip("\r\n"))
                        pending = pending[length:]
            if self._on_output_line is not None and tail.received_bytes <= tail.maximum_bytes:
                pending += decoder.decode(b"", final=True)
                if pending:
                    self._emit_line(pending.rstrip("\r\n"))
        except TERMINAL_RUNTIME_EXCEPTIONS as exception:
            self._failures.append(exception)

    def _emit_line(self, line: str) -> None:
        with self._output_lock:
            if self._on_output_line is not None:
                self._on_output_line(line)

    def _feed(self, stream: SynchronousBinaryStreamProtocol, content: bytes) -> None:
        try:
            with stream:
                offset = 0
                while offset < len(content):
                    written = stream.write(content[offset : offset + 65536])
                    if written is None or written <= 0:
                        raise ProcessError("Captured command input made no progress.")
                    offset += written
                stream.flush()
        except BrokenPipeError:
            return
        except (OSError, ProcessError, ValueError) as exception:
            self._failures.append(exception)

    def join(self, deadline: MonotonicDeadline) -> None:
        for worker in self._workers:
            if worker.ident is not None:
                worker.join(timeout=deadline.remaining_seconds())
                if worker.is_alive():
                    raise ProcessError(
                        "Captured command streams did not finish before their deadline."
                    )

    def raise_if_failed(self) -> None:
        if self._failures:
            raise ProcessError(
                "Captured command stream communication failed.",
                cause=ExceptionGroup("Command stream failures", self._failures),
            )
