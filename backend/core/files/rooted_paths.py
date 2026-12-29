"""SoAI - Root-scoped user path resolution helpers [backend/core/files/rooted_paths.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os

from core.files.path_policy import build_path_validation_error, ensure_path_within_base
from core.files.protected_subtrees import require_unprotected_file_path

__all__ = (
    "resolve_rooted_candidate_path",
    "resolve_rooted_lexical_path",
    "resolve_rooted_existing_file",
    "resolve_rooted_path",
)


def resolve_rooted_candidate_path(path_value: str, *, base_path: str) -> str:
    return os.path.realpath(resolve_rooted_lexical_path(path_value, base_path=base_path))


def resolve_rooted_lexical_path(path_value: str, *, base_path: str) -> str:
    stripped = path_value.strip()
    if os.path.isabs(stripped):
        candidate = stripped
    else:
        candidate = os.path.join(base_path, stripped)
    return os.path.abspath(candidate)


def resolve_rooted_path(
    path_value: str,
    *,
    base_path: str,
    description: str,
    error_cls: type[Exception] = ValueError,
    protected_paths: tuple[str, ...] = (),
) -> str:
    stripped = path_value.strip()
    if not stripped:
        raise build_path_validation_error(
            error_cls,
            f"{description} cannot be empty.",
            public_message="The file or directory path is empty. Select a non-empty path.",
        )
    candidate = resolve_rooted_lexical_path(stripped, base_path=base_path)
    require_unprotected_file_path(candidate, protected_paths, operation="files.resolve_rooted_path")
    resolved = ensure_path_within_base(
        base_path,
        candidate,
        description=description,
        error_cls=error_cls,
    )
    require_unprotected_file_path(resolved, protected_paths, operation="files.resolve_rooted_path")
    return resolved


def resolve_rooted_existing_file(
    path_value: str,
    *,
    base_path: str,
    description: str,
    error_cls: type[Exception] = ValueError,
    protected_paths: tuple[str, ...] = (),
) -> str:
    resolved = resolve_rooted_path(
        path_value,
        base_path=base_path,
        description=description,
        error_cls=error_cls,
        protected_paths=protected_paths,
    )
    if os.path.isdir(resolved):
        raise build_path_validation_error(
            error_cls,
            f"{description} is a directory: {path_value}. Use list_dir for directories.",
            public_message="The selected path is a directory. Use list_dir or select a regular file.",
        )
    if not os.path.exists(resolved):
        raise build_path_validation_error(
            error_cls,
            f"{description} does not exist: {path_value}",
            public_message="The selected file does not exist. Select an existing file and retry.",
        )
    if not os.path.isfile(resolved):
        raise build_path_validation_error(
            error_cls,
            f"{description} is not a file: {path_value}",
            public_message="The selected path is not a regular file. Select a regular file and retry.",
        )
    return resolved
