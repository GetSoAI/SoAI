"""SoAI - Platform selected anchored workspace directory access [backend/core/files/anchored_directory.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import errno
import os
from collections.abc import Generator
from contextlib import ExitStack, contextmanager
from functools import partial

from core.concurrency.cancellation import check_cancellation_deadline
from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import StateError
from core.files.commit_receipt import FileCleanupIncompleteError, FileCommitReceipt
from core.files.content_errors import FileContentChangedError
from core.files.file_identity import FileIdentity
from core.files.managed_storage_traversal import close_file_descriptor_stack
from core.files.path_policy import ensure_path_within_base_lexical
from core.files.posix_anchored_directory import (
    PosixAnchoredDirectory,
    open_posix_anchored_directory,
)
from core.files.protocols_anchored import AnchoredDirectoryProtocol
from core.files.windows_anchored_directory import (
    WindowsAnchoredDirectory,
    open_windows_anchored_directory,
)
from core.filesystem.path_coercion import require_direct_entry_name

__all__ = (
    "AnchoredEntryNotFoundError",
    "open_anchored_workspace",
    "open_anchored_workspace_parent",
    "open_anchored_workspace_transfer",
    "read_anchored_workspace_identity",
    "require_anchored_directory_identity",
    "read_finalized_file_receipt",
    "ensure_anchored_directory",
    "relocate_anchored_directory",
)


class AnchoredEntryNotFoundError(FileNotFoundError):
    __slots__ = ()


@contextmanager
def open_anchored_workspace(
    path: str,
    *,
    deadline: MonotonicDeadline | None = None,
    cancellation: CancellationTokenProtocol | None = None,
) -> Generator[AnchoredDirectoryProtocol]:
    directory: AnchoredDirectoryProtocol
    if os.name == "nt":
        directory = open_windows_anchored_directory(
            path, deadline=deadline, cancellation=cancellation
        )
    else:
        directory = open_posix_anchored_directory(path)
    try:
        yield directory
    finally:
        directory.close()


def read_anchored_workspace_identity(
    path: str,
    *,
    deadline: MonotonicDeadline | None = None,
    cancellation: CancellationTokenProtocol | None = None,
) -> FileIdentity:
    with open_anchored_workspace(path, deadline=deadline, cancellation=cancellation) as root:
        identity = FileIdentity.from_stat(os.stat(path, follow_symlinks=False))
        if not identity.is_directory or (identity.device, identity.inode) != root.identity:
            raise FileContentChangedError("The workspace directory was replaced.")
        require_anchored_directory_identity(
            path, root.identity, deadline=deadline, cancellation=cancellation
        )
        return identity


def require_anchored_directory_identity(
    path: str,
    expected: tuple[int, int],
    *,
    deadline: MonotonicDeadline | None = None,
    cancellation: CancellationTokenProtocol | None = None,
) -> None:
    with open_anchored_workspace(path, deadline=deadline, cancellation=cancellation) as current:
        if current.identity != expected:
            raise StateError("The staging directory changed during file capture.")


def read_finalized_file_receipt(
    directory: AnchoredDirectoryProtocol,
    root_path: str,
    name: str,
    written_identity: FileIdentity,
    sha256_hex: str,
) -> FileCommitReceipt:
    descriptor = directory.open_file(name)
    try:
        identity = FileIdentity.from_stat(os.fstat(descriptor))
        if (
            not written_identity.matches_file_object(identity)
            or written_identity.size != identity.size
        ):
            raise FileContentChangedError(
                "The staged file changed before its receipt was finalized."
            )
        return FileCommitReceipt(root_path, name, directory.identity, identity, sha256_hex)
    finally:
        close_file_descriptor_stack([descriptor])


@contextmanager
def open_anchored_workspace_parent(
    root_path: str,
    file_path: str,
    *,
    deadline: MonotonicDeadline | None = None,
    cancellation: CancellationTokenProtocol | None = None,
    writable: bool = True,
    expected_root_identity: tuple[int, int] | None = None,
) -> Generator[tuple[AnchoredDirectoryProtocol, AnchoredDirectoryProtocol]]:
    file_path = ensure_path_within_base_lexical(
        root_path, file_path, description="Workspace source", error_cls=StateError
    )
    components = tuple(
        require_direct_entry_name(component)
        for component in os.path.relpath(file_path, root_path).split(os.sep)
    )
    check_cancellation_deadline(
        cancellation.thread_event if cancellation is not None else None,
        deadline,
        operation="workspace.open_parent",
    )
    require_identity = partial(
        require_anchored_directory_identity, deadline=deadline, cancellation=cancellation
    )
    with ExitStack() as directories:
        root = directories.enter_context(
            open_anchored_workspace(root_path, deadline=deadline, cancellation=cancellation)
        )
        if expected_root_identity is not None and root.identity != expected_root_identity:
            raise FileContentChangedError("The accepted workspace was replaced.")
        parent = root
        parent_path = root_path
        for component in components[:-1]:
            check_cancellation_deadline(
                cancellation.thread_event if cancellation is not None else None,
                deadline,
                operation="workspace.open_parent",
            )
            try:
                parent = (
                    parent.open_directory(component, writable=writable)
                    if isinstance(parent, WindowsAnchoredDirectory)
                    else parent.open_directory(component)
                )
            except (FileNotFoundError, NotADirectoryError) as exception:
                if expected_root_identity is not None:
                    require_identity(root_path, expected_root_identity)
                    require_identity(parent_path, parent.identity)
                raise AnchoredEntryNotFoundError(
                    errno.ENOENT, "An anchored workspace entry is absent."
                ) from exception
            directories.callback(parent.close)
            parent_path = os.path.join(parent_path, component)
            require_identity(parent_path, parent.identity)
        require_identity(root_path, root.identity)
        yield root, parent
        check_cancellation_deadline(
            cancellation.thread_event if cancellation is not None else None,
            deadline,
            operation="workspace.open_parent",
        )
        require_identity(parent_path, parent.identity)
        require_identity(root_path, root.identity)


@contextmanager
def open_anchored_workspace_transfer(
    root_path: str,
    source_path: str,
    destination_path: str,
    *,
    source_writable: bool = False,
) -> Generator[
    tuple[AnchoredDirectoryProtocol, AnchoredDirectoryProtocol, AnchoredDirectoryProtocol]
]:
    with ExitStack() as ownership:
        origin = ownership.enter_context(
            open_anchored_workspace_parent(root_path, source_path, writable=source_writable)
        )
        target = ownership.enter_context(
            open_anchored_workspace_parent(root_path, destination_path)
        )
        source_root, source_parent = origin
        destination_root, destination_parent = target
        if source_root.identity != destination_root.identity:
            raise StateError("Workspace transfer authority changed.")
        yield source_root, source_parent, destination_parent


def ensure_anchored_directory(
    root_path: str,
    directory_path: str,
    *,
    deadline: MonotonicDeadline | None = None,
    cancellation: CancellationTokenProtocol | None = None,
    flush_existing: bool = False,
    expected_root_identity: tuple[int, int] | None = None,
) -> None:
    directory_path = ensure_path_within_base_lexical(
        root_path, directory_path, description="Workspace directory", error_cls=StateError
    )
    with ExitStack() as directories:
        root = directories.enter_context(
            open_anchored_workspace(root_path, deadline=deadline, cancellation=cancellation)
        )
        parent = root
        if expected_root_identity is not None and root.identity != expected_root_identity:
            raise FileContentChangedError(
                "The accepted workspace root was replaced before directory creation."
            )
        relative = os.path.relpath(directory_path, root_path)
        for component in (() if relative == "." else relative.split(os.sep)):
            if cancellation is not None:
                cancellation.raise_if_cancelled()
            if deadline is not None and deadline.expired():
                raise TimeoutError("Workspace directory creation exceeded its deadline.")
            try:
                child = parent.open_directory(component)
            except FileNotFoundError:
                try:
                    child = parent.create_directory(component)
                except FileExistsError:
                    child = parent.open_directory(component)
                directories.callback(child.close)
                child.flush()
                parent.flush()
            else:
                directories.callback(child.close)
                if flush_existing:
                    child.flush()
                    parent.flush()
            parent = child
        if cancellation is not None:
            cancellation.raise_if_cancelled()
        if deadline is not None and deadline.expired():
            raise TimeoutError("Workspace directory creation exceeded its deadline.")
        require_anchored_directory_identity(root_path, root.identity)
        require_anchored_directory_identity(directory_path, parent.identity)


def relocate_anchored_directory(
    source_path: str,
    destination_path: str,
    *,
    expected_identity: tuple[int, int],
    expected_source_parent: tuple[int, int],
    expected_destination_parent: tuple[int, int],
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> None:
    source_parent = os.path.dirname(source_path)
    destination_parent = os.path.dirname(destination_path)
    with (
        open_anchored_workspace(
            source_parent, deadline=deadline, cancellation=cancellation
        ) as origin,
        open_anchored_workspace(
            destination_parent, deadline=deadline, cancellation=cancellation
        ) as target,
    ):
        if (
            origin.identity != expected_source_parent
            or target.identity != expected_destination_parent
        ):
            raise StateError("Owned directory relocation parent identity changed.")
        source = origin.open_directory(os.path.basename(source_path))
        try:
            if source.identity != expected_identity:
                raise StateError("Owned directory relocation source identity changed.")
        finally:
            source.close()
        require_anchored_directory_identity(source_parent, origin.identity)
        require_anchored_directory_identity(destination_parent, target.identity)
        cancellation.raise_if_cancelled()
        if deadline.expired():
            raise TimeoutError("Owned directory relocation exceeded its deadline.")
        try:
            if isinstance(origin, PosixAnchoredDirectory) and isinstance(
                target, PosixAnchoredDirectory
            ):
                origin.publish_directory(
                    os.path.basename(source_path),
                    os.path.basename(destination_path),
                    destination_directory=target,
                )
            elif isinstance(origin, WindowsAnchoredDirectory) and isinstance(
                target, WindowsAnchoredDirectory
            ):
                origin.publish_directory(
                    os.path.basename(source_path),
                    os.path.basename(destination_path),
                    destination_directory=target,
                )
            else:
                raise StateError("Owned directory relocation has incompatible native authorities.")
            require_anchored_directory_identity(destination_path, expected_identity)
            origin.flush()
            target.flush()
            require_anchored_directory_identity(source_parent, origin.identity)
            require_anchored_directory_identity(destination_parent, target.identity)
        except (OSError, StateError) as exception:
            raise FileCleanupIncompleteError(
                "Owned directory relocation requires reconciliation before cleanup.",
                details={"retained_paths": [source_path, destination_path]},
                cause=exception,
            ) from exception
