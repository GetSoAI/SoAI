"""SoAI - Pinned staged upload destination ownership [backend/features/file_explorer/secure_ops/staged_upload_destination.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import stat
from contextlib import ExitStack
from typing import TYPE_CHECKING

from core.errors.exceptions import SecurityError, ValidationError
from core.files.anchored_directory import (
    AnchoredEntryNotFoundError,
    open_anchored_workspace,
    open_anchored_workspace_parent,
)
from core.files.commit_preconditions import FileCommitPreconditions, FilePublicationRecovery
from core.files.commit_receipt import FileCommitReceipt, FilePublicationUncertainError
from core.files.content_errors import FileContentChangedError
from core.files.content_verification import require_descriptor_content
from core.files.file_identity import FileIdentity
from core.files.managed_storage_traversal import close_file_descriptor_stack
from core.files.path_policy import ensure_path_within_base_lexical
from core.files.secure_open_flags import secure_read_only_open_flags
from core.filesystem.descriptor_io import open_descriptor
from core.media.image_request_errors import build_image_service_unavailable_error
from features.file_explorer.secure_ops.link_checks import is_no_symlink_open_error

if TYPE_CHECKING:
    from core.concurrency.protocols import CancellationTokenProtocol

__all__ = (
    "verify_posix_upload_publication",
    "fsync_destination_directory",
    "open_pinned_destination_directory",
    "reconcile_staged_publication",
)


def reconcile_staged_publication(
    destination_root: str,
    destination_path: str,
    preconditions: FileCommitPreconditions,
    cancellation: CancellationTokenProtocol,
) -> FileCommitReceipt | None:
    source = preconditions.source
    name = os.path.basename(destination_path)
    with ExitStack() as authority:
        try:
            root, parent = authority.enter_context(
                open_anchored_workspace_parent(
                    destination_root,
                    destination_path,
                    deadline=preconditions.deadline,
                    cancellation=cancellation,
                    expected_root_identity=(
                        preconditions.destination_root.device,
                        preconditions.destination_root.inode,
                    ),
                )
            )
        except AnchoredEntryNotFoundError as exception:
            if preconditions.destination_parent is not None:
                raise FilePublicationUncertainError(
                    "The conversion destination folder is unavailable."
                ) from exception
            if preconditions.recovery is FilePublicationRecovery.RESUME and _stage_not_published(
                preconditions, cancellation
            ):
                return None
            raise build_image_service_unavailable_error(
                "The image destination folder is unavailable. Restore the folder or its storage, then verify the output again.",
                reason="image_location_unavailable",
            ) from exception
        preconditions.validate_destination_root(root.identity, cancellation)
        preconditions.validate_destination_parent(
            os.path.dirname(destination_path), parent.identity, cancellation
        )
        if preconditions.destination_parent is not None and preconditions.copy_abort_recorded():
            preconditions.retire_unpublished_copy(parent, name, aborted=True)
            return None
        try:
            descriptor = parent.open_file(name)
        except FileNotFoundError as exception:
            if (
                preconditions.destination_parent is not None
                and preconditions.retire_unpublished_copy(parent, name)
            ):
                return None
            if _stage_not_published(preconditions, cancellation):
                return None
            raise FilePublicationUncertainError(
                "The expected image is absent but prior publication cannot be ruled out."
            ) from exception
        try:
            identity = FileIdentity.from_stat(os.fstat(descriptor))
            moved_source = (
                source.file_identity.matches_file_object(identity)
                and source.file_identity.modified_ns == identity.modified_ns
            )
            if not moved_source:
                try:
                    copied = preconditions.read_copy_proof()
                except ValidationError as exception:
                    raise FilePublicationUncertainError(
                        "The prepared publication identity could not be read."
                    ) from exception
                if copied is None or not copied.identity.matches_file_object(identity):
                    if (
                        preconditions.destination_parent is not None
                        and preconditions.retire_unpublished_copy(parent, name)
                    ):
                        return None
                    raise FilePublicationUncertainError(
                        "The destination cannot be tied to its prepared publication."
                    )
            verified = _verify_retained_publication(descriptor, preconditions, cancellation)
            if not identity.matches_descriptor_snapshot(verified):
                raise FilePublicationUncertainError("The published image changed during recovery.")
            if (
                moved_source
                and os.name != "nt"
                and _detach_published_source(preconditions, verified, cancellation)
            ):
                verified = _verify_retained_publication(descriptor, preconditions, cancellation)
            parent.flush()
            current = parent.open_file(name)
            try:
                if not verified.matches_descriptor_snapshot(
                    FileIdentity.from_stat(os.fstat(current))
                ):
                    raise FilePublicationUncertainError(
                        "The published image changed during recovery."
                    )
            finally:
                close_file_descriptor_stack([current])
            return FileCommitReceipt(
                destination_root,
                os.path.relpath(destination_path, destination_root),
                root.identity,
                verified,
                source.sha256_hex,
            )
        finally:
            close_file_descriptor_stack([descriptor])


def _stage_not_published(
    preconditions: FileCommitPreconditions, cancellation: CancellationTokenProtocol
) -> bool:
    source = preconditions.source
    if preconditions.read_copy_proof() is not None:
        return False
    try:
        with open_anchored_workspace(
            source.root_path, deadline=preconditions.deadline, cancellation=cancellation
        ) as root:
            descriptor = root.open_file(source.relative_path)
            try:
                preconditions.validate_source(
                    source.destination_path,
                    FileIdentity.from_stat(os.fstat(descriptor)),
                    root.identity,
                )
            finally:
                close_file_descriptor_stack([descriptor])
    except (FileNotFoundError, FileContentChangedError):
        return False
    return True


def _verify_retained_publication(
    descriptor: int,
    preconditions: FileCommitPreconditions,
    cancellation: CancellationTokenProtocol,
) -> FileIdentity:
    source = preconditions.source
    try:
        return require_descriptor_content(
            descriptor,
            expected_size=source.file_identity.size,
            expected_sha256=source.sha256_hex,
            cancellation=cancellation,
            deadline=preconditions.deadline,
        )
    except FileContentChangedError as exception:
        raise FilePublicationUncertainError(
            "The retained publication no longer matches its staged bytes."
        ) from exception


def _detach_published_source(
    preconditions: FileCommitPreconditions,
    verified: FileIdentity,
    cancellation: CancellationTokenProtocol,
) -> bool:
    source = preconditions.source
    try:
        with open_anchored_workspace(
            source.root_path, deadline=preconditions.deadline, cancellation=cancellation
        ) as root:
            if root.identity != source.root_identity:
                return False
            try:
                descriptor = root.open_file(source.relative_path)
            except FileNotFoundError:
                root.flush()
                return False
            try:
                if verified.matches_descriptor_snapshot(
                    FileIdentity.from_stat(os.fstat(descriptor))
                ):
                    root.remove_file(source.relative_path)
                    root.flush()
                    return True
            finally:
                close_file_descriptor_stack([descriptor])
    except FileNotFoundError:
        return False
    return False


def open_pinned_destination_directory(
    destination_root: str,
    destination_parent: str,
    *,
    allow_symlinks: bool,
    expected_root_identity: tuple[int, int] | None = None,
) -> int:
    directory_flags = os.O_RDONLY | os.O_DIRECTORY
    if allow_symlinks:
        return open_descriptor(destination_parent, directory_flags)
    directory_flags |= os.O_NOFOLLOW
    root = os.path.abspath(destination_root)
    parent = ensure_path_within_base_lexical(
        root, destination_parent, description="Workspace destination", error_cls=SecurityError
    )
    current_descriptor = open_descriptor(root, directory_flags)
    descriptor_returned = False
    try:
        if expected_root_identity is not None:
            current_root = os.fstat(current_descriptor)
            if (current_root.st_dev, current_root.st_ino) != expected_root_identity:
                raise FileContentChangedError("The accepted publication workspace was replaced.")
        relative_parent = os.path.relpath(parent, root)
        if relative_parent == ".":
            descriptor_returned = True
            return current_descriptor
        for path_component in relative_parent.split(os.sep):
            try:
                next_descriptor = open_descriptor(
                    path_component,
                    directory_flags,
                    dir_fd=current_descriptor,
                )
            except OSError as exception:
                component_stat = os.stat(
                    path_component,
                    dir_fd=current_descriptor,
                    follow_symlinks=False,
                )
                if stat.S_ISLNK(component_stat.st_mode) or is_no_symlink_open_error(exception):
                    raise SecurityError(
                        "Upload destination contains a symbolic link."
                    ) from exception
                if not stat.S_ISDIR(component_stat.st_mode):
                    raise ValidationError(
                        "Upload destination parent path is not a directory."
                    ) from exception
                raise
            previous_descriptor = current_descriptor
            current_descriptor = next_descriptor
            close_file_descriptor_stack([previous_descriptor])
        descriptor_returned = True
        return current_descriptor
    finally:
        if not descriptor_returned:
            close_file_descriptor_stack([current_descriptor])


def fsync_destination_directory(directory_descriptor: int) -> None:
    os.fsync(directory_descriptor)


def verify_posix_upload_publication(
    root: str,
    destination: str,
    root_identity: tuple[int, int],
    parent: int,
    identity: FileIdentity,
    digest: str,
    *,
    expected_size: int,
    token: CancellationTokenProtocol,
    preconditions: FileCommitPreconditions | None,
) -> FileCommitReceipt:
    descriptor = open_descriptor(
        os.path.basename(destination),
        secure_read_only_open_flags(directory=False),
        dir_fd=parent,
    )
    try:
        if not identity.matches_descriptor_snapshot(FileIdentity.from_stat(os.fstat(descriptor))):
            raise FilePublicationUncertainError("The published file changed during commit.")
        verified = require_descriptor_content(
            descriptor,
            expected_size=expected_size,
            expected_sha256=digest,
            cancellation=token,
            deadline=(
                preconditions.publication_verification_deadline
                if preconditions is not None
                else None
            ),
        )
        root_stat = os.stat(root, follow_symlinks=False)
        parent_stat = os.stat(os.path.dirname(destination), follow_symlinks=False)
        pinned_parent = os.fstat(parent)
        final = FileIdentity.from_stat(
            os.stat(os.path.basename(destination), dir_fd=parent, follow_symlinks=False)
        )
        if (
            (root_stat.st_dev, root_stat.st_ino) != root_identity
            or (parent_stat.st_dev, parent_stat.st_ino)
            != (pinned_parent.st_dev, pinned_parent.st_ino)
            or not verified.matches_descriptor_snapshot(final)
        ):
            raise FilePublicationUncertainError(
                "The workspace or published file changed during commit."
            )
        return FileCommitReceipt(
            os.path.abspath(root),
            os.path.relpath(destination, root),
            root_identity,
            verified,
            digest,
        )
    finally:
        close_file_descriptor_stack([descriptor])
