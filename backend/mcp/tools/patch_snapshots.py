"""SoAI - MCP apply_patch preimage snapshots and receipt-checked undo [backend/mcp/tools/patch_snapshots.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import io
import os
import stat
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.files.file_identity import FileIdentity
from core.filesystem.atomic_binary_writes import atomic_write_binary
from core.filesystem.open_files import open_binary
from core.hardware.reservation_claims import claim_reserved_write
from mcp.tools.patch_types import FileSnapshot

if TYPE_CHECKING:
    from core.hardware.protocols_storage import DiskSpaceReservationLeaseProtocol

__all__ = (
    "build_file_snapshots",
    "current_file_identity",
    "decode_snapshot_text",
    "undo_patch_mutations",
)


def current_file_identity(path: str) -> FileIdentity | None:
    try:
        return FileIdentity.from_stat(os.lstat(path))
    except FileNotFoundError:
        return None


def _read_snapshot(path: str) -> FileSnapshot:
    try:
        with open_binary(path, mode="rb") as handle:
            identity = FileIdentity.from_stat(os.fstat(handle.fileno()))
            if not identity.is_regular_file:
                raise ValidationError(f"Patch target path must be a file: {path}")
            content = handle.read()
    except FileNotFoundError:
        return FileSnapshot(path=path, existed=False, content=None, identity=None)
    except OSError as os_exception:
        raise ValidationError(f"Failed to snapshot file {path}: {os_exception}") from os_exception
    return FileSnapshot(path=path, existed=True, content=content, identity=identity)


def build_file_snapshots(paths: list[str]) -> dict[str, FileSnapshot]:
    snapshots: dict[str, FileSnapshot] = {}
    for path in paths:
        if os.path.lexists(path) and not os.path.isfile(path):
            raise ValidationError(f"Patch target path must be a file: {path}")
        snapshots[path] = _read_snapshot(path)
    return snapshots


def decode_snapshot_text(snapshot: FileSnapshot) -> str | None:
    if snapshot.content is None:
        return None
    return snapshot.content.decode("utf-8", errors="replace")


def _restore_snapshot_content(
    snapshot: FileSnapshot,
    *,
    receipt: FileIdentity | None,
    rollback_reservation: DiskSpaceReservationLeaseProtocol | None,
) -> None:
    content = snapshot.content or b""
    identity = snapshot.identity

    def write_content(handle: io.BufferedIOBase) -> None:
        handle.write(content)

    with claim_reserved_write(rollback_reservation, size_bytes=len(content)):
        atomic_write_binary(
            snapshot.path,
            write_content,
            file_mode=stat.S_IMODE(identity.mode) if identity is not None else None,
            exclusive=receipt is None,
        )


def undo_patch_mutations(
    snapshots: dict[str, FileSnapshot],
    receipts: dict[str, FileIdentity | None],
    *,
    rollback_reservation: DiskSpaceReservationLeaseProtocol | None,
) -> list[str]:
    errors: list[str] = []
    for path in reversed(tuple(receipts)):
        receipt = receipts[path]
        snapshot = snapshots[path]
        try:
            if current_file_identity(path) != receipt:
                errors.append(f"{path}: changed after the patch modified it; left unchanged")
                continue
            if snapshot.existed:
                _restore_snapshot_content(
                    snapshot,
                    receipt=receipt,
                    rollback_reservation=rollback_reservation,
                )
            elif receipt is not None:
                os.remove(path)
        except (OSError, ValidationError) as exception:
            errors.append(f"{path}: {exception}")
    return errors
