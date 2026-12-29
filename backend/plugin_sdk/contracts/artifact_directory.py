"""SoAI - Local model artifact directory ownership and enumeration [backend/plugin_sdk/contracts/artifact_directory.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import re
from collections.abc import Iterator

from core.errors.exceptions import ValidationError
from core.filesystem.directory_walk import raise_directory_walk_error
from plugin_sdk.contracts.model_artifacts import normalize_artifact_suffix

__all__ = ()

LOCAL_MODEL_DELETION_MANIFEST = ".soai-model-delete.json"
MODEL_TRANSFER_DIRECTORY = r"\.direct-model-download-.+|.+\.download-[0-9a-f]{64}"


def collect_artifact_directories(
    root_dir: str,
    *,
    directory_suffix: str | None = None,
    file_suffix: str | None = None,
    marker_files: tuple[str, ...] = (),
    require_readable_root: bool = False,
    ignored_directory_names: tuple[str, ...] = (),
    ignored_relative_files: tuple[str, ...] = (),
) -> list[str]:
    normalized_suffix = (
        normalize_artifact_suffix(directory_suffix) if directory_suffix is not None else None
    )
    normalized_file_suffix = (
        normalize_artifact_suffix(file_suffix) if file_suffix is not None else None
    )
    if not normalized_suffix and not normalized_file_suffix and not marker_files:
        raise ValueError("Artifact discovery requires file markers or a directory suffix.")
    if any(not marker or "/" in marker or "\\" in marker for marker in marker_files):
        raise ValueError("Artifact markers must be filenames.")
    if not require_readable_root and not os.path.isdir(root_dir):
        return []
    root_identity = os.stat(root_dir) if require_readable_root else None
    directories: set[str] = set()
    suffix_owners: dict[str, str] = {}
    file_owned_descendants: set[str] = set()
    marker_names = frozenset(marker_files)
    ignored = frozenset(map(os.path.normcase, ignored_directory_names))
    ignored_files = frozenset(map(os.path.normcase, ignored_relative_files))
    for current_root, child_dirs, filenames in os.walk(
        root_dir, onerror=raise_directory_walk_error if require_readable_root else None
    ):
        child_dirs[:] = [
            name
            for name in child_dirs
            if os.path.normcase(name) not in ignored
            and re.fullmatch(MODEL_TRANSFER_DIRECTORY, name) is None
        ]
        inherits_file_owner = current_root in file_owned_descendants
        file_owned_descendants.discard(current_root)
        suffix_owner = suffix_owners.pop(current_root, None)
        owns_suffix = normalized_suffix is not None and os.path.basename(
            os.path.normpath(current_root)
        ).lower().endswith(normalized_suffix)
        matches_files = normalized_file_suffix is not None and any(
            filename.lower().endswith(normalized_file_suffix)
            and (
                not ignored_files
                or os.path.normcase(os.path.relpath(os.path.join(current_root, filename), root_dir))
                not in ignored_files
            )
            for filename in filenames
        )
        pending_deletion = (
            normalized_file_suffix is not None and LOCAL_MODEL_DELETION_MANIFEST in filenames
        )
        if suffix_owner is not None:
            if matches_files:
                directories.add(suffix_owner)
            if suffix_owner in directories:
                child_dirs.clear()
            suffix_owners.update(
                (os.path.join(current_root, name), suffix_owner) for name in child_dirs
            )
        elif marker_names.intersection(filenames) or (
            owns_suffix and normalized_file_suffix is None
        ):
            directories.add(current_root)
            child_dirs.clear()
        elif owns_suffix:
            if matches_files or pending_deletion:
                directories.add(current_root)
                child_dirs.clear()
            else:
                suffix_owners.update(
                    (os.path.join(current_root, name), current_root) for name in child_dirs
                )
        elif inherits_file_owner or matches_files or pending_deletion:
            if not inherits_file_owner:
                directories.add(current_root)
            file_owned_descendants.update(os.path.join(current_root, name) for name in child_dirs)
    if root_identity is not None and not os.path.samestat(root_identity, os.stat(root_dir)):
        raise OSError("The model storage directory changed during enumeration.")
    return sorted(directories)


def walk_artifact_directory(
    directory_path: str,
    *,
    directory_suffix: str,
    file_suffix: str,
    ignored_directory_names: tuple[str, ...] = (),
    for_deletion: bool = False,
) -> Iterator[tuple[str, list[str], list[str]]]:
    if not for_deletion and os.path.lexists(
        os.path.join(directory_path, LOCAL_MODEL_DELETION_MANIFEST)
    ):
        error = ValidationError(
            "Model files are pending deletion. Retry model deletion to finish cleanup."
        )
        error.public_message = error.message
        raise error
    normalized_directory_suffix = normalize_artifact_suffix(directory_suffix)
    owns_tree = (
        os.path.basename(os.path.normpath(directory_path))
        .lower()
        .endswith(normalized_directory_suffix)
    )
    normalized_file_suffix = normalize_artifact_suffix(file_suffix)
    ignored = frozenset(map(os.path.normcase, ignored_directory_names))
    prune_nested = not owns_tree and for_deletion
    for current_root, child_dirs, filenames in os.walk(
        directory_path, followlinks=False, onerror=raise_directory_walk_error
    ):
        if current_root == directory_path and not owns_tree:
            prune_nested = prune_nested or any(
                filename.lower().endswith(normalized_file_suffix) for filename in filenames
            )
        child_dirs[:] = [
            name
            for name in child_dirs
            if os.path.normcase(name) not in ignored
            and (not prune_nested or not name.lower().endswith(normalized_directory_suffix))
        ]
        yield current_root, child_dirs, filenames
