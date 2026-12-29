"""SoAI - Secure directory hashing without following links [backend/app/backup/copy_no_symlinks/tree_hashing.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
import os

from app.backup.copy_no_symlinks.deadlines import check_deadline
from app.backup.copy_no_symlinks.file_copy import sync_copy_file_and_hash_no_symlinks
from app.backup.copy_no_symlinks.tree_hash_format import (
    update_tree_hasher_for_relative_directory,
    update_tree_hasher_for_relative_file,
    update_tree_hasher_for_relative_link,
)
from core.errors.exceptions import ValidationError
from core.filesystem.directory_walk import raise_directory_walk_error, take_directory_links
from core.filesystem.path_coercion import normalize_filesystem_path
from files.archive import sync_raise_if_symlink

__all__ = ("sync_hash_directory_no_symlinks",)


def sync_hash_directory_no_symlinks(
    source_root: str,
    *,
    deadline_monotonic: float | None = None,
) -> tuple[int, str]:
    if not source_root.strip():
        raise ValidationError("source_root is required.")
    sync_raise_if_symlink(source_root, context="tree hash source")
    if not os.path.isdir(normalize_filesystem_path(source_root)):
        raise ValidationError(f"Expected a directory at {source_root}.")

    dir_hasher = hashlib.sha256()
    total_bytes = 0

    for filesystem_root, dir_names, file_names in os.walk(
        normalize_filesystem_path(source_root),
        topdown=True,
        followlinks=False,
        onerror=raise_directory_walk_error,
    ):
        root = os.path.normpath(
            os.path.join(
                source_root,
                os.path.relpath(filesystem_root, normalize_filesystem_path(source_root)),
            )
        )
        check_deadline(deadline_monotonic, context=f"hash_dir:{root}")
        link_names = take_directory_links(filesystem_root, dir_names, file_names)
        relative_root = os.path.relpath(root, source_root)
        if relative_root == ".":
            relative_root = ""
        if relative_root:
            update_tree_hasher_for_relative_directory(dir_hasher, relative_root)
        for link_name in link_names:
            update_tree_hasher_for_relative_link(
                dir_hasher,
                os.path.join(relative_root, link_name),
                os.readlink(os.path.join(filesystem_root, link_name)),
            )
        for file_name in file_names:
            source_file = os.path.join(root, file_name)
            relative_file = os.path.relpath(source_file, source_root)
            check_deadline(deadline_monotonic, context=f"hash_dir_file:{source_file}")
            file_size, file_hash = sync_copy_file_and_hash_no_symlinks(
                source_file,
                None,
                deadline_monotonic=deadline_monotonic,
            )
            update_tree_hasher_for_relative_file(dir_hasher, relative_file, file_hash)
            total_bytes += file_size

    return total_bytes, dir_hasher.hexdigest()
