"""SoAI - Document OCR scratch budgets and reserved writes [backend/files/parsers/document_ocr_raster_storage.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import io
from contextlib import nullcontext
from dataclasses import dataclass
from os.path import dirname
from typing import TYPE_CHECKING, override

from core.bootstrap.install_filesystem import unlink_if_exists
from core.config.byte_sizes import mib_to_bytes
from core.errors.exceptions import PayloadTooLargeError
from core.filesystem.open_files import open_binary
from core.hardware.reservation_exceptions import DISK_RESERVATION_OPERATION_EXCEPTIONS
from core.hardware.reserved_writes import write_reserved_bytes

if TYPE_CHECKING:
    from collections.abc import Buffer, Callable
    from contextlib import AbstractContextManager

    from PIL.Image import Image

    from core.hardware.protocols_storage import (
        DiskSpaceReservationLeaseProtocol,
        DiskSpaceReservationProviderProtocol,
    )

__all__ = ("DocumentRasterStorage",)


class _RasterOutput(io.BufferedWriter):
    def __init__(
        self,
        storage: DocumentRasterStorage,
        directory: str,
        target: io.FileIO,
        check_stopped: Callable[[], None],
    ) -> None:
        super().__init__(target)
        self.storage = storage
        self.directory = directory
        self.target = target
        self.check_stopped = check_stopped

    @override
    def fileno(self) -> int:
        raise io.UnsupportedOperation("OCR encoding must use the reserved output sink.")

    @override
    def write(self, buffer: Buffer, /) -> int:
        self.check_stopped()
        with memoryview(buffer) as data, self.storage.reserve(self.directory, data.nbytes) as lease:
            return write_reserved_bytes(self.target, bytes(data), reservation=lease)


@dataclass(slots=True)
class DocumentRasterStorage:
    storage: DiskSpaceReservationProviderProtocol | None
    remaining_bytes: int = mib_to_bytes(512)

    def reserve(
        self, directory: str, size_bytes: int
    ) -> AbstractContextManager[DiskSpaceReservationLeaseProtocol | None]:
        if size_bytes > self.remaining_bytes:
            raise PayloadTooLargeError("Document OCR raster staging exceeds its byte limit.")
        self.remaining_bytes -= size_bytes
        if self.storage is None or size_bytes == 0:
            return nullcontext()
        return self.storage.reserve_disk_space(
            path=directory, required_bytes=size_bytes, operation="document OCR staging"
        )

    def save_page(self, image: Image, path: str, check_stopped: Callable[[], None]) -> None:
        check_stopped()
        remaining_before = self.remaining_bytes
        target = open_binary(path, mode="xb", buffering=0)
        try:
            with target, _RasterOutput(self, dirname(path), target, check_stopped) as encoded:
                image.save(encoded, format="PNG")
            check_stopped()
        except DISK_RESERVATION_OPERATION_EXCEPTIONS as exception:
            try:
                unlink_if_exists(path)
            except OSError as cleanup_error:
                exception.add_note(f"Removing the partial OCR raster failed: {cleanup_error}")
            else:
                self.remaining_bytes = remaining_before
            raise
