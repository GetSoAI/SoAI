"""SoAI - MCP apply_patch operation execution and diff output [backend/mcp/tools/patch_execution.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError
from core.files.anchored_directory import ensure_anchored_directory, open_anchored_workspace_parent
from core.files.code_diffs import (
    build_added_file_diff,
    build_deleted_file_diff,
    build_updated_file_diff,
)
from core.filesystem.atomic_writes import (
    atomic_create_text_content_exclusive,
    atomic_write_text_content,
)
from core.hardware.reservation_claims import claim_reserved_write
from mcp.tools.error import MCPToolError
from mcp.tools.file_signatures import signature_for_existing_file
from mcp.tools.patch_reservations import encoded_text_size_bytes
from mcp.tools.patch_snapshots import current_file_identity
from mcp.tools.patch_types import AddOperation, DeleteOperation, FileSnapshot, UpdateOperation
from mcp.tools.runtime_types import FileSignature

if TYPE_CHECKING:
    from core.files.file_identity import FileIdentity
    from core.hardware.protocols_storage import DiskSpaceReservationLeaseProtocol
    from core.types.json import JSONDict

__all__ = ("apply_patch_operations",)


def _verify_expected_signature(
    path: str,
    *,
    file_label: str,
    expected_signatures: dict[str, FileSignature] | None,
) -> None:
    if expected_signatures is None:
        return
    expected = expected_signatures.get(path)
    if expected is None:
        return
    current = signature_for_existing_file(path, file_label=file_label)
    if current != expected:
        raise MCPToolError(
            -32602,
            f"File has been modified since it was last read; read it again before editing it: {file_label}",
        )


def _mutate_endpoint(
    path: str,
    mutation: Callable[[], None],
    *,
    file_label: str,
    failure_label: str,
    workspace_root: str,
    snapshots: dict[str, FileSnapshot],
    receipts: dict[str, FileIdentity | None],
) -> None:
    expected = receipts[path] if path in receipts else snapshots[path].identity
    try:
        if expected is None:
            ensure_anchored_directory(workspace_root, os.path.dirname(path))
        with open_anchored_workspace_parent(workspace_root, path):
            if current_file_identity(path) != expected:
                raise MCPToolError(
                    -32602,
                    f"File changed while the patch was being applied; read it again before editing it: {file_label}",
                )
            try:
                mutation()
            finally:
                observed = current_file_identity(path)
                if observed != expected:
                    receipts.pop(path, None)
                    receipts[path] = observed
    except (OSError, StateError) as exception:
        raise MCPToolError(
            -32602,
            f"Failed to {failure_label} file {file_label}: {exception}",
        ) from exception


def apply_patch_operations(
    operations: list[AddOperation | DeleteOperation | UpdateOperation],
    *,
    workspace_root: str,
    snapshots: dict[str, FileSnapshot],
    receipts: dict[str, FileIdentity | None],
    expected_signatures: dict[str, FileSignature] | None = None,
    write_reservation: DiskSpaceReservationLeaseProtocol | None = None,
) -> tuple[list[str], list[str], list[str], list[JSONDict], list[JSONDict]]:
    added: list[str] = []
    updated: list[str] = []
    deleted: list[str] = []
    moved: list[JSONDict] = []
    code_diffs: list[JSONDict] = []
    for operation in operations:
        match operation:
            case AddOperation():
                with claim_reserved_write(
                    write_reservation,
                    size_bytes=encoded_text_size_bytes(operation.content_text),
                ):
                    _mutate_endpoint(
                        operation.target_path,
                        partial(
                            atomic_create_text_content_exclusive,
                            operation.target_path,
                            operation.content_text,
                            errors="replace",
                            newline="",
                        ),
                        file_label=operation.rel_path,
                        failure_label="add",
                        workspace_root=workspace_root,
                        snapshots=snapshots,
                        receipts=receipts,
                    )
                added.append(operation.target_path)
                code_diff = build_added_file_diff(
                    path=operation.rel_path,
                    new_content=operation.content_text,
                )
                if code_diff is not None:
                    code_diffs.append(code_diff)
            case DeleteOperation():
                _verify_expected_signature(
                    operation.target_path,
                    file_label=operation.rel_path,
                    expected_signatures=expected_signatures,
                )
                _mutate_endpoint(
                    operation.target_path,
                    partial(os.remove, operation.target_path),
                    file_label=operation.rel_path,
                    failure_label="delete",
                    workspace_root=workspace_root,
                    snapshots=snapshots,
                    receipts=receipts,
                )
                deleted.append(operation.target_path)
                code_diff = build_deleted_file_diff(
                    path=operation.rel_path,
                    old_content=operation.deleted_content,
                )
                if code_diff is not None:
                    code_diffs.append(code_diff)
                if expected_signatures is not None:
                    expected_signatures.pop(operation.target_path, None)
            case UpdateOperation():
                _verify_expected_signature(
                    operation.source_path,
                    file_label=operation.rel_path,
                    expected_signatures=expected_signatures,
                )
                with claim_reserved_write(
                    write_reservation,
                    size_bytes=encoded_text_size_bytes(operation.updated_text),
                ):
                    _mutate_endpoint(
                        operation.dest_path,
                        partial(
                            atomic_write_text_content,
                            operation.dest_path,
                            operation.updated_text,
                            errors="replace",
                            newline="",
                        ),
                        file_label=operation.rel_path,
                        failure_label="update",
                        workspace_root=workspace_root,
                        snapshots=snapshots,
                        receipts=receipts,
                    )
                if operation.dest_path != operation.source_path:
                    _mutate_endpoint(
                        operation.source_path,
                        partial(os.remove, operation.source_path),
                        file_label=operation.rel_path,
                        failure_label="update",
                        workspace_root=workspace_root,
                        snapshots=snapshots,
                        receipts=receipts,
                    )
                updated.append(operation.dest_path)
                if operation.dest_path != operation.source_path:
                    moved.append({"from": operation.source_path, "to": operation.dest_path})
                code_diff = build_updated_file_diff(
                    path=operation.diff_path,
                    old_content=operation.original_text,
                    new_content=operation.updated_text,
                )
                if code_diff is not None:
                    code_diffs.append(code_diff)
                if expected_signatures is not None:
                    expected_signatures[operation.dest_path] = signature_for_existing_file(
                        operation.dest_path,
                        file_label=operation.dest_path,
                    )
                    if operation.dest_path != operation.source_path:
                        expected_signatures.pop(operation.source_path, None)
    return added, updated, deleted, moved, code_diffs
