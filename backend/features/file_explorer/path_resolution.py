"""SoAI - File explorer path resolution [backend/features/file_explorer/path_resolution.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from core.errors.exceptions import NotFoundError, SecurityError, StateError, ValidationError
from core.files.anchored_directory import ensure_anchored_directory, open_anchored_workspace
from core.files.commit_preconditions import FilePublicationRecovery
from core.files.commit_receipt import FilePublicationUncertainError
from core.files.file_identity import FileIdentity
from core.files.move_errors import DestinationExistsError
from core.files.path_policy import ensure_path_within_base_lexical
from core.files.protected_subtrees import ProtectedFileRoots, require_unprotected_file_path
from core.files.upload_relative_paths import normalize_batch_upload_relative_path

if TYPE_CHECKING:
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.commit_preconditions import FileCommitPreconditions
    from core.files.protocols_explorer import (
        FileExplorerCoreProtocol,
        FileSystemRootScopeProtocol,
    )

__all__ = (
    "canonicalize_virtual_path",
    "resolve_download_archive_real_path",
    "resolve_batch_upload_virtual_destination",
    "resolve_download_real_path",
    "resolve_existing_real_path",
    "resolve_single_upload_virtual_destination",
    "resolve_upload_destination",
)


def canonicalize_virtual_path(root_scope: FileSystemRootScopeProtocol, virtual_path: str) -> str:
    try:
        canonical_path = root_scope.canonicalize_virtual_path(virtual_path)
    except ValueError as exception:
        raise ValidationError(
            "Invalid virtual path.",
            operation="file_explorer.canonicalize_virtual_path",
        ) from exception
    if not canonical_path.startswith("/"):
        raise ValidationError("Canonical virtual path must be absolute.")
    return canonical_path


def resolve_download_real_path(root_scope: FileSystemRootScopeProtocol, virtual_path: str) -> str:
    canonical_path = canonicalize_virtual_path(root_scope, virtual_path)
    real_path = root_scope.resolve(canonical_path)
    if not os.path.isfile(real_path) and not os.path.isdir(real_path):
        raise NotFoundError(
            f"File not found: '{canonical_path}'.",
            operation="file_explorer.download",
        )
    return real_path


def resolve_download_archive_real_path(
    root_scope: FileSystemRootScopeProtocol,
    virtual_path: str,
) -> str:
    canonical_path = canonicalize_virtual_path(root_scope, virtual_path)
    real_path = ensure_path_within_base_lexical(
        root_scope.root_path,
        os.path.join(root_scope.root_path, canonical_path.lstrip("/")),
        description="File explorer download archive path",
        error_cls=ValidationError,
    )
    require_unprotected_file_path(
        real_path,
        root_scope.protected_paths,
        operation="file_explorer.download_archive",
        include_descendants=True,
    )
    if not os.path.lexists(real_path):
        raise NotFoundError(
            f"File not found: '{canonical_path}'.",
            operation="file_explorer.download_archive",
        )
    return real_path


def resolve_existing_real_path(root_scope: FileSystemRootScopeProtocol, virtual_path: str) -> str:
    canonical_path = canonicalize_virtual_path(root_scope, virtual_path)
    real_path = root_scope.resolve(canonical_path)
    if not os.path.exists(real_path):
        raise NotFoundError(
            f"Path not found: '{canonical_path}'.",
            operation="file_explorer.resolve_real_path",
        )
    return real_path


def resolve_single_upload_virtual_destination(
    root_scope: FileSystemRootScopeProtocol,
    file_explorer_core: FileExplorerCoreProtocol,
    *,
    base_path: str,
    safe_filename: str,
) -> str:
    return file_explorer_core.canonicalize_virtual_path(
        root_scope,
        base_path.rstrip("/") + f"/{safe_filename}",
    )


def resolve_batch_upload_virtual_destination(
    root_scope: FileSystemRootScopeProtocol,
    file_explorer_core: FileExplorerCoreProtocol,
    *,
    base_path: str,
    relative_path: str,
) -> str:
    safe_relative_path = normalize_batch_upload_relative_path(relative_path)
    return file_explorer_core.canonicalize_virtual_path(
        root_scope,
        base_path.rstrip("/") + f"/{safe_relative_path}",
    )


def _resolve_publication_path(
    scope: FileSystemRootScopeProtocol, canonical: str, retained: FileCommitPreconditions | None
) -> str:
    if retained is not None:
        parent, name = os.path.split(canonical)
        path = os.path.join(scope.resolve(parent), name)
        try:
            metadata = os.lstat(path)
        except FileNotFoundError:
            return scope.resolve(canonical)
        if (
            metadata.st_nlink > 1
            and retained.source.file_identity.matches_file_object(FileIdentity.from_stat(metadata))
            and not ProtectedFileRoots(scope.protected_paths).matches_location(path, False)
        ):
            return path
    return scope.resolve(canonical)


def resolve_upload_destination(
    root_scope: FileSystemRootScopeProtocol,
    virtual_path: str,
    *,
    create_missing_parents: bool = False,
    preconditions: FileCommitPreconditions | None = None,
    cancellation: CancellationTokenProtocol | None = None,
) -> str:
    if preconditions is not None:
        if cancellation is None:
            raise StateError("Owned upload destination requires its cancellation authority.")
        with open_anchored_workspace(
            root_scope.root_path, deadline=preconditions.deadline, cancellation=cancellation
        ) as root:
            preconditions.validate_destination_root(root.identity, cancellation)
    canonical_path = canonicalize_virtual_path(root_scope, virtual_path)
    recovery = preconditions.recovery if preconditions is not None else None
    reconciling = recovery in (FilePublicationRecovery.RESUME, FilePublicationRecovery.VERIFY)
    real_path = _resolve_publication_path(
        root_scope, canonical_path, preconditions if reconciling else None
    )
    parent_dir = os.path.dirname(real_path)
    if recovery is not None:
        lexical_path = os.path.join(
            root_scope.root_path, canonical_path.lstrip("/").replace("/", os.sep)
        )
        if os.path.normcase(lexical_path) != os.path.normcase(real_path):
            raise SecurityError("Owned image publication cannot use a symbolic link.")
    if create_missing_parents and parent_dir and not os.path.isdir(parent_dir):
        if os.path.lexists(parent_dir):
            raise ValidationError("Upload destination parent path is not a directory.")
        try:
            if preconditions is None:
                ensure_anchored_directory(root_scope.root_path, parent_dir)
            else:
                ensure_anchored_directory(
                    root_scope.root_path,
                    parent_dir,
                    deadline=preconditions.deadline,
                    cancellation=cancellation,
                    expected_root_identity=(
                        preconditions.destination_root.device,
                        preconditions.destination_root.inode,
                    ),
                )
        except (FileExistsError, NotADirectoryError) as exception:
            raise ValidationError(
                "Upload destination parent path is not a directory.",
            ) from exception
    if reconciling and os.path.isdir(real_path):
        raise FilePublicationUncertainError("The retained image destination is a directory.")
    if reconciling and not create_missing_parents:
        return real_path
    if not os.path.isdir(parent_dir):
        raise NotFoundError(
            "Upload destination parent directory does not exist.",
            operation="file_explorer.upload",
        )
    if not reconciling and os.path.exists(real_path):
        raise DestinationExistsError(
            "A file or directory with this name already exists.",
        )
    return real_path
