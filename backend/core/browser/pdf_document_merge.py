"""SoAI - PDF document verification and cover/body merge [backend/core/browser/pdf_document_merge.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import io
from functools import partial
from typing import TYPE_CHECKING, override

from pypdfium2 import PdfDocument, PdfiumError

from core.concurrency.cancellation import check_cancellation_deadline
from core.errors.exceptions import PayloadTooLargeError, ValidationError
from core.files.pdfium_access import exclusive_pdfium_access
from core.files.staged_transfer import STAGED_TRANSFER_CHUNK_SIZE
from core.filesystem.atomic_binary_writes import atomic_write_binary
from core.filesystem.open_files import open_binary
from core.hardware.reservation_exceptions import DISK_RESERVATION_OPERATION_EXCEPTIONS
from core.hardware.reserved_writes import write_reserved_bytes
from core.timing.constants import CONTROL_TIMEOUT_SEC

if TYPE_CHECKING:
    from collections.abc import Buffer, Callable
    from threading import Event

    from core.concurrency.deadlines import MonotonicDeadline
    from core.hardware.protocols_storage import BinaryWriteHandleProtocol

__all__ = ("merge_pdf_documents", "require_readable_pdf")


class _PdfMergeWriter(io.BufferedIOBase):
    def __init__(
        self,
        handle: io.BufferedIOBase,
        maximum_bytes: int,
        write_bytes: Callable[[BinaryWriteHandleProtocol, bytes], int],
        deadline: MonotonicDeadline | None,
        stopped: Event | None,
    ) -> None:
        super().__init__()
        self.handle = handle
        self.maximum_bytes = maximum_bytes
        self.write_bytes = write_bytes
        self.deadline = deadline
        self.stopped = stopped
        self.size_bytes = 0
        self.pending = bytearray()
        self.failure: Exception | None = None

    @override
    def write(self, buffer: Buffer, /) -> int:
        if self.failure is not None:
            return 0
        try:
            check_cancellation_deadline(self.stopped, self.deadline, operation="pdf-merge")
            with memoryview(buffer) as data:
                if data.nbytes > self.maximum_bytes - self.size_bytes:
                    raise PayloadTooLargeError("Rendered PDF exceeds the configured maximum size.")
                written = data.nbytes
                if written >= STAGED_TRANSFER_CHUNK_SIZE:
                    self.finish()
                    self.write_bytes(self.handle, bytes(data))
                else:
                    self.pending.extend(data)
                    if len(self.pending) >= STAGED_TRANSFER_CHUNK_SIZE:
                        self.finish()
            self.size_bytes += written
            return written
        except DISK_RESERVATION_OPERATION_EXCEPTIONS as exception:
            self.failure = exception
            return 0

    def finish(self) -> None:
        if self.pending:
            self.write_bytes(self.handle, bytes(self.pending))
            self.pending.clear()


def require_readable_pdf(
    source_path: str, deadline: MonotonicDeadline, *, stopped: Event | None = None
) -> None:
    check_stopped = partial(
        check_cancellation_deadline, stopped, deadline, operation="pdf-verification"
    )
    check_stopped()
    with open_binary(source_path, mode="rb") as source:
        size_bytes = source.seek(0, io.SEEK_END)
        source.seek(max(0, size_bytes - 1024))
        if not source.read(1024).rstrip(b"\x00\t\n\x0c\r ").endswith(b"%%EOF"):
            raise ValidationError("The rendered PDF has an incomplete trailer.")
    with exclusive_pdfium_access(
        timeout_seconds=deadline.remaining_seconds(), check_cancelled=check_stopped
    ):
        check_stopped()
        try:
            with PdfDocument(source_path) as document:
                if not document:
                    raise ValidationError("The PDF contains no pages.")
        except PdfiumError as exception:
            raise ValidationError("The rendered PDF could not be opened.") from exception
        check_stopped()


def merge_pdf_documents(
    *,
    cover_pdf: bytes | str,
    body_pdf: bytes | str,
    output_path: str,
    lock_timeout_seconds: float = CONTROL_TIMEOUT_SEC,
    maximum_bytes: int | None = None,
    write_bytes: Callable[[BinaryWriteHandleProtocol, bytes], int] | None = None,
    deadline: MonotonicDeadline | None = None,
    stopped: Event | None = None,
) -> None:
    if isinstance(cover_pdf, bytes) and not cover_pdf.startswith(b"%PDF"):
        raise ValidationError("Cover render did not produce a PDF.")
    if isinstance(body_pdf, bytes) and not body_pdf.startswith(b"%PDF"):
        raise ValidationError("Conversation render did not produce a PDF.")
    with exclusive_pdfium_access(
        timeout_seconds=lock_timeout_seconds if deadline is None else deadline.remaining_seconds(),
        check_cancelled=partial(check_cancellation_deadline, stopped, operation="pdf-merge"),
    ):
        check_cancellation_deadline(stopped, deadline, operation="pdf-merge")
        with (
            PdfDocument.new() as merged,
            PdfDocument(cover_pdf) as cover,
            PdfDocument(body_pdf) as body,
        ):
            merged.import_pages(cover)
            check_cancellation_deadline(stopped, deadline, operation="pdf-merge")
            merged.import_pages(body)

            def write_merged_document(handle: io.BufferedIOBase) -> None:
                if maximum_bytes is None:
                    merged.save(handle)
                    return
                with _PdfMergeWriter(
                    handle,
                    maximum_bytes,
                    write_bytes or partial(write_reserved_bytes, reservation=None),
                    deadline,
                    stopped,
                ) as writer:
                    try:
                        merged.save(writer)
                    finally:
                        if writer.failure is not None:
                            raise writer.failure
                    writer.finish()
                check_cancellation_deadline(stopped, deadline, operation="pdf-merge")

            atomic_write_binary(output_path, write_merged_document)
