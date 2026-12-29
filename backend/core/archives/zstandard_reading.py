"""SoAI - Bounded Zstandard archive reads [backend/core/archives/zstandard_reading.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from io import BufferedIOBase, RawIOBase
from typing import override

from backports.zstd import DecompressionParameter, ZstdError, ZstdFile

from core.errors.exceptions import ValidationError
from core.files.staged_transfer import STAGED_TRANSFER_CHUNK_SIZE

__all__ = ("TAR_ZST_SCRATCH_PREFIX", "ArchiveCompressionError", "ZstandardArchiveReader")

TAR_ZST_SCRATCH_PREFIX = "soai_tar_zst_"


class ArchiveCompressionError(ValidationError): ...


class ZstandardArchiveReader(RawIOBase):
    def __init__(self, source: BufferedIOBase | RawIOBase) -> None:
        super().__init__()
        self._decoder = ZstdFile(source, options={DecompressionParameter.window_log_max: 27})

    @override
    def readable(self) -> bool:
        return True

    @override
    def read(self, size: int = -1) -> bytes:
        if not 0 <= size <= STAGED_TRANSFER_CHUNK_SIZE:
            raise ValidationError("Zstandard archive reads must be bounded.")
        try:
            return self._decoder.read(size)
        except (EOFError, ZstdError) as exception:
            raise ArchiveCompressionError("Invalid or incomplete Zstandard archive.") from exception

    @override
    def close(self) -> None:
        try:
            self._decoder.close()
        finally:
            super().close()
