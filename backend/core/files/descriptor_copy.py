"""SoAI - Reserved byte copies bounded by a captured source descriptor [backend/core/files/descriptor_copy.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import io
import os
from typing import TYPE_CHECKING

from core.config.byte_sizes import MIB_BYTES
from core.errors.exceptions import ValidationError
from core.files.content_errors import FileContentChangedError
from core.files.file_identity import FileIdentity
from core.hardware.reserved_writes import write_reserved_bytes

if TYPE_CHECKING:
    from core.hardware.protocols_storage import DiskSpaceReservationLeaseProtocol

__all__ = ("copy_descriptor_snapshot",)


def copy_descriptor_snapshot(
    source: io.BufferedIOBase | io.RawIOBase,
    target: io.BufferedIOBase | io.RawIOBase,
    snapshot: FileIdentity,
    *,
    reservation: DiskSpaceReservationLeaseProtocol | None,
) -> None:
    if not snapshot.is_regular_file:
        raise ValidationError("Copy source must be a regular file.")
    remaining = snapshot.size
    while remaining > 0:
        content = source.read(min(MIB_BYTES, remaining))
        if not content:
            raise FileContentChangedError("The source was truncated during the file copy.")
        write_reserved_bytes(target, content, reservation=reservation)
        remaining -= len(content)
    target.flush()
    if not snapshot.matches_descriptor_snapshot(FileIdentity.from_stat(os.fstat(source.fileno()))):
        raise FileContentChangedError("The source changed during the file copy.")
