"""SoAI - Secure directory copies that keep links without following them [backend/app/backup/copy_no_symlinks/tree_copy.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable
from typing import TYPE_CHECKING

from app.backup.copy_no_symlinks.deadlines import check_deadline
from app.backup.copy_no_symlinks.file_copy import (
    sync_copy_file_and_hash_no_symlinks,
    sync_copy_file_no_symlinks,
)
from app.backup.copy_no_symlinks.tree_hash_format import (
    update_tree_hasher_for_relative_directory,
    update_tree_hasher_for_relative_file,
    update_tree_hasher_for_relative_link,
)
from core.errors.exceptions import ValidationError
from core.filesystem.atomic_write_primitives import fsync_directory
from core.filesystem.directory_walk import raise_directory_walk_error, take_directory_links
from core.filesystem.path_coercion import normalize_filesystem_path
from files.archive import sync_raise_if_symlink

if TYPE_CHECKING:
    from core.hardware.protocols_storage import DiskSpaceReservationLeaseProtocol

    type IgnoreFunc = Callable[[str, list[str]], set[str]]

__all__ = (
    "sync_copy_directory_and_hash_no_symlinks",
    "sync_copy_tree_no_symlinks",
    "sync_fsync_directory_tree",
)


def sync_fsync_directory_tree(root_path: str) -> None:
    if not isinstance(root_path, str) or not root_path.strip():
        raise ValidationError("root_path is required.")
    sync_raise_if_symlink(root_path, context="directory durability root")
    if not os.path.isdir(normalize_filesystem_path(root_path)):
        raise ValidationError(f"Expected a directory at {root_path}.")
    for filesystem_root, _directory_names, _file_names in os.walk(
        normalize_filesystem_path(root_path),
        topdown=False,
        followlinks=False,
        onerror=raise_directory_walk_error,
    ):
        relative_root = os.path.relpath(filesystem_root, normalize_filesystem_path(root_path))
        current_root = root_path if relative_root == "." else os.path.join(root_path, relative_root)
        fsync_directory(current_root, strict=True)


def _copy_link(source_path: str, destination_path: str) -> str:
    filesystem_source = normalize_filesystem_path(source_path)
    link_target = os.readlink(filesystem_source)
    os.symlink(
        link_target,
        normalize_filesystem_path(destination_path),
        target_is_directory=os.path.isdir(filesystem_source),
    )
    return link_target


def _prepare_copy_tree_roots(source_root: str, destination_root: str) -> None:
    if not isinstance(source_root, str) or not source_root.strip():
        raise ValidationError("source_root is required.")
    if not isinstance(destination_root, str) or not destination_root.strip():
        raise ValidationError("destination_root is required.")
    sync_raise_if_symlink(source_root, context="tree copy source")
    if not os.path.isdir(normalize_filesystem_path(source_root)):
        raise ValidationError(f"Expected a directory at {source_root}.")
    if os.path.exists(normalize_filesystem_path(destination_root)):
        raise ValidationError(f"Destination already exists: {destination_root}")
    os.makedirs(normalize_filesystem_path(destination_root), mode=0o700, exist_ok=False)


def _prepare_copy_tree_roots_allow_existing_empty_destination(
    source_root: str,
    destination_root: str,
) -> None:
    if not isinstance(source_root, str) or not source_root.strip():
        raise ValidationError("source_root is required.")
    if not isinstance(destination_root, str) or not destination_root.strip():
        raise ValidationError("destination_root is required.")
    sync_raise_if_symlink(source_root, context="tree copy source")
    if not os.path.isdir(normalize_filesystem_path(source_root)):
        raise ValidationError(f"Expected a directory at {source_root}.")
    if os.path.lexists(normalize_filesystem_path(destination_root)) and os.path.islink(
        normalize_filesystem_path(destination_root)
    ):
        raise ValidationError(f"Destination must not be a symlink: {destination_root}")
    if not os.path.exists(normalize_filesystem_path(destination_root)):
        os.makedirs(normalize_filesystem_path(destination_root), mode=0o700, exist_ok=False)
        return
    if not os.path.isdir(normalize_filesystem_path(destination_root)):
        raise ValidationError(f"Destination must be a directory: {destination_root}")
    if os.listdir(normalize_filesystem_path(destination_root)):
        raise ValidationError(f"Destination directory must be empty: {destination_root}")


def sync_copy_directory_and_hash_no_symlinks(
    source_root: str,
    destination_root: str,
    *,
    deadline_monotonic: float | None = None,
    allow_existing_empty_destination: bool = False,
    write_reservation: DiskSpaceReservationLeaseProtocol | None = None,
) -> tuple[int, str]:
    if allow_existing_empty_destination:
        _prepare_copy_tree_roots_allow_existing_empty_destination(source_root, destination_root)
    else:
        _prepare_copy_tree_roots(source_root, destination_root)

    dir_hasher = hashlib.sha256()
    total_bytes = 0
    filesystem_source = normalize_filesystem_path(source_root)
    for filesystem_root, dir_names, file_names in os.walk(
        filesystem_source,
        topdown=True,
        followlinks=False,
        onerror=raise_directory_walk_error,
    ):
        relative_path = os.path.relpath(filesystem_root, filesystem_source)
        root = source_root if relative_path == "." else os.path.join(source_root, relative_path)
        check_deadline(deadline_monotonic, context=f"copy_dir:{root}")
        link_names = take_directory_links(filesystem_root, dir_names, file_names)
        relative_root = os.path.relpath(root, source_root)
        if relative_root == ".":
            relative_root = ""
        if relative_root:
            os.makedirs(
                normalize_filesystem_path(os.path.join(destination_root, relative_root)),
                mode=0o700,
                exist_ok=True,
            )
            update_tree_hasher_for_relative_directory(dir_hasher, relative_root)
        for directory_name in dir_names:
            directory_path = os.path.join(root, directory_name)
            relative_dir = os.path.relpath(directory_path, source_root)
            os.makedirs(
                normalize_filesystem_path(os.path.join(destination_root, relative_dir)),
                mode=0o700,
                exist_ok=True,
            )
        for link_name in link_names:
            relative_link = os.path.join(relative_root, link_name)
            link_target = _copy_link(
                os.path.join(root, link_name), os.path.join(destination_root, relative_link)
            )
            update_tree_hasher_for_relative_link(dir_hasher, relative_link, link_target)
        for file_name in file_names:
            source_file = os.path.join(root, file_name)
            relative_file = os.path.relpath(source_file, source_root)
            destination_file = os.path.join(destination_root, relative_file)
            check_deadline(deadline_monotonic, context=f"copy_dir_file:{source_file}")
            file_size, file_hash = sync_copy_file_and_hash_no_symlinks(
                source_file,
                destination_file,
                deadline_monotonic=deadline_monotonic,
                write_reservation=write_reservation,
            )
            update_tree_hasher_for_relative_file(dir_hasher, relative_file, file_hash)
            total_bytes += file_size

    return total_bytes, dir_hasher.hexdigest()


def sync_copy_tree_no_symlinks(
    source_root: str,
    destination_root: str,
    *,
    ignore: IgnoreFunc | None = None,
    deadline_monotonic: float | None = None,
    allow_existing_empty_destination: bool = False,
    write_reservation: DiskSpaceReservationLeaseProtocol | None = None,
) -> None:
    if allow_existing_empty_destination:
        _prepare_copy_tree_roots_allow_existing_empty_destination(source_root, destination_root)
    else:
        _prepare_copy_tree_roots(source_root, destination_root)

    filesystem_source = normalize_filesystem_path(source_root)
    for filesystem_root, dir_names, file_names in os.walk(
        filesystem_source,
        topdown=True,
        followlinks=False,
        onerror=raise_directory_walk_error,
    ):
        relative_path = os.path.relpath(filesystem_root, filesystem_source)
        root = source_root if relative_path == "." else os.path.join(source_root, relative_path)
        ignore_names: set[str] = set()
        if ignore is not None:
            ignore_names = set(ignore(root, dir_names + file_names) or [])

        check_deadline(deadline_monotonic, context=f"copy_tree:{root}")
        dir_names[:] = [
            directory_name for directory_name in dir_names if directory_name not in ignore_names
        ]
        file_names[:] = [file_name for file_name in file_names if file_name not in ignore_names]
        link_names = take_directory_links(filesystem_root, dir_names, file_names)

        for directory_name in dir_names:
            directory_path = os.path.join(root, directory_name)
            relative_dir = os.path.relpath(directory_path, source_root)
            os.makedirs(
                normalize_filesystem_path(os.path.join(destination_root, relative_dir)),
                mode=0o700,
                exist_ok=True,
            )

        for link_name in link_names:
            link_path = os.path.join(root, link_name)
            _copy_link(
                link_path, os.path.join(destination_root, os.path.relpath(link_path, source_root))
            )

        for file_name in file_names:
            source_file = os.path.join(root, file_name)
            relative_file = os.path.relpath(source_file, source_root)
            destination_file = os.path.join(destination_root, relative_file)
            check_deadline(deadline_monotonic, context=f"copy_tree_file:{source_file}")
            sync_copy_file_no_symlinks(
                source_file,
                destination_file,
                deadline_monotonic=deadline_monotonic,
                write_reservation=write_reservation,
            )
