"""SoAI - MCP apply_patch single-owner snapshot, apply and undo transaction [backend/mcp/tools/patch_transaction.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from mcp.tools.error import MCPToolError
from mcp.tools.patch_execution import apply_patch_operations
from mcp.tools.patch_parsing import parse_patch_operations
from mcp.tools.patch_reservations import (
    reserve_patch_operation_writes,
    reserve_patch_rollback_snapshots,
)
from mcp.tools.patch_snapshots import build_file_snapshots, undo_patch_mutations

if TYPE_CHECKING:
    from core.files.file_identity import FileIdentity
    from core.hardware.protocols_storage import (
        DiskSpaceReservationLeaseProtocol,
        StorageManagerProtocol,
    )
    from core.types.json import JSONDict
    from mcp.tools.patch_types import FileSnapshot
    from mcp.tools.runtime_types import FileSignature

__all__ = ("execute_patch_transaction",)


def _undo_applied_mutations(
    snapshots: dict[str, FileSnapshot],
    receipts: dict[str, FileIdentity | None],
    rollback_reservation: DiskSpaceReservationLeaseProtocol | None,
) -> str | None:
    restore_errors = undo_patch_mutations(
        snapshots, receipts, rollback_reservation=rollback_reservation
    )
    return f"Rollback failed: {'; '.join(restore_errors)}" if restore_errors else None


def execute_patch_transaction(
    patch_lines: list[str],
    *,
    workspace_path: str,
    protected_paths: tuple[str, ...],
    touched_paths: list[str],
    expected_signatures: dict[str, FileSignature] | None,
    storage_manager: StorageManagerProtocol,
) -> tuple[list[str], list[str], list[str], list[JSONDict], list[JSONDict]]:
    try:
        snapshots = build_file_snapshots(touched_paths)
    except ValidationError as exception:
        raise MCPToolError(-32602, str(exception)) from exception
    operations = parse_patch_operations(
        patch_lines,
        workspace_path=workspace_path,
        protected_paths=protected_paths,
        snapshots=snapshots,
    )
    write_reservation: DiskSpaceReservationLeaseProtocol | None = None
    rollback_reservation: DiskSpaceReservationLeaseProtocol | None = None
    reservations_ready = False
    try:
        write_reservation = reserve_patch_operation_writes(storage_manager, operations)
        rollback_reservation = reserve_patch_rollback_snapshots(storage_manager, snapshots)
        reservations_ready = True
    finally:
        if not reservations_ready and write_reservation is not None:
            write_reservation.release()
    receipts: dict[str, FileIdentity | None] = {}
    try:
        return apply_patch_operations(
            operations,
            workspace_root=os.path.realpath(workspace_path),
            snapshots=snapshots,
            receipts=receipts,
            expected_signatures=expected_signatures,
            write_reservation=write_reservation,
        )
    except MCPToolError as exception:
        rollback_failure = _undo_applied_mutations(snapshots, receipts, rollback_reservation)
        if rollback_failure is not None:
            raise MCPToolError(
                exception.rpc_code,
                f"{exception.message} {rollback_failure}",
                exception.data,
            ) from exception
        raise
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        rollback_failure = _undo_applied_mutations(snapshots, receipts, rollback_reservation)
        if rollback_failure is not None:
            raise MCPToolError(-32603, f"Patch failed. {rollback_failure}") from exception
        raise
    finally:
        if write_reservation is not None:
            write_reservation.release()
        if rollback_reservation is not None:
            rollback_reservation.release()
