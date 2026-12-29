"""SoAI - Root-scoped path containment enforcement helpers [backend/core/files/path_policy.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from collections.abc import Iterator

from core.errors.exceptions import SecurityError, SoAIError, ValidationError

__all__ = (
    "PathNameTooLongError",
    "SymbolicLinkPathError",
    "build_path_validation_error",
    "ensure_path_within_base",
    "ensure_path_within_base_lexical",
    "is_path_inside_directory",
    "is_path_overlap_with_base",
    "is_path_within_any_base",
    "is_path_within_base",
    "is_same_path",
    "iter_path_ancestors",
    "safe_join_relative_under_base",
    "safe_join_relative_under_base_lexical",
)


class PathNameTooLongError(ValidationError):
    code: str | int = "file_name_too_long"
    public_message: str | None = "A file or folder name in this path is too long."


class SymbolicLinkPathError(SecurityError):
    code: str | int = "file_symbolic_link_not_allowed"
    public_message: str | None = "This path contains a symbolic link, which is not allowed."


def build_path_validation_error[PathError: Exception](
    error_cls: type[PathError], diagnostic: str, *, public_message: str
) -> PathError:
    error = error_cls(diagnostic)
    if isinstance(error, SoAIError) and error.public_message is None:
        error.public_message = public_message
    return error


def _normalize_for_relationship(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def iter_path_ancestors(path: str) -> Iterator[str]:
    current = _normalize_for_relationship(path)
    while True:
        yield current
        parent = os.path.dirname(current)
        if parent == current:
            return
        current = parent


def is_same_path(left_path: str, right_path: str) -> bool:
    return _normalize_for_relationship(left_path) == _normalize_for_relationship(right_path)


def is_path_inside_directory(directory_path: str, candidate_path: str) -> bool:
    normalized_directory = _normalize_for_relationship(directory_path)
    normalized_candidate = _normalize_for_relationship(candidate_path)
    try:
        common_path = os.path.commonpath([normalized_directory, normalized_candidate])
    except ValueError:
        return False
    return common_path == normalized_directory


def is_path_within_base(base_path: str, candidate_path: str) -> bool:
    if not base_path:
        return False
    try:
        base_real = os.path.realpath(os.path.abspath(base_path))
        candidate_real = os.path.realpath(os.path.abspath(candidate_path))
        return os.path.commonpath([base_real, candidate_real]) == base_real
    except ValueError:
        return False


def is_path_within_any_base(base_paths: list[str], candidate_path: str) -> bool:
    for base_path in base_paths:
        if is_path_within_base(base_path, candidate_path):
            return True
    return False


def is_path_overlap_with_base(base_path: str, candidate_path: str) -> bool:
    if not base_path or not candidate_path:
        return False
    return is_path_within_base(base_path, candidate_path) or is_path_within_base(
        base_path=candidate_path,
        candidate_path=base_path,
    )


def ensure_path_within_base(
    base_path: str,
    candidate_path: str,
    *,
    description: str,
    error_cls: type[Exception] = ValueError,
) -> str:
    if not base_path:
        raise build_path_validation_error(
            error_cls,
            f"{description} base path is not configured.",
            public_message="The file root is not configured. Select a workspace before retrying.",
        )
    base_real = os.path.realpath(os.path.abspath(base_path))
    candidate_real = os.path.realpath(os.path.abspath(candidate_path))
    try:
        common = os.path.commonpath([base_real, candidate_real])
    except ValueError as exception:
        raise build_path_validation_error(
            error_cls,
            f"{description} '{candidate_path}' is not located within '{base_path}'.",
            public_message="The selected path is outside the permitted directory. Choose a path within it.",
        ) from exception
    if common != base_real:
        raise build_path_validation_error(
            error_cls,
            f"{description} '{candidate_path}' escapes '{base_path}'.",
            public_message="The selected path is outside the permitted directory. Choose a path within it.",
        )
    return candidate_real


def ensure_path_within_base_lexical(
    base_path: str,
    candidate_path: str,
    *,
    description: str,
    error_cls: type[Exception] = ValueError,
) -> str:
    if not base_path:
        raise error_cls(f"{description} base path is not configured.")
    base_abs = os.path.abspath(base_path)
    candidate_abs = os.path.abspath(candidate_path)
    try:
        common = os.path.commonpath([base_abs, candidate_abs])
    except ValueError as exception:
        raise error_cls(
            f"{description} '{candidate_path}' is not located within '{base_path}'.",
        ) from exception
    if common != base_abs:
        raise error_cls(f"{description} '{candidate_path}' escapes '{base_path}'.")
    return candidate_abs


def safe_join_relative_under_base_lexical(
    *,
    base_path: str,
    relative_path: str,
    description: str,
    error_cls: type[Exception] = ValueError,
    base_error_message: str | None = None,
    relative_error_message: str | None = None,
    absolute_error_message: str | None = None,
) -> str:
    if not base_path.strip():
        raise error_cls(base_error_message or f"{description} base path is not configured.")
    if not relative_path.strip():
        raise error_cls(relative_error_message or f"{description} relative path is required.")
    if os.path.isabs(relative_path):
        raise error_cls(
            absolute_error_message or f"{description} absolute paths are not permitted.",
        )
    base_abs = os.path.abspath(base_path)
    candidate = os.path.abspath(os.path.join(base_abs, relative_path))
    return ensure_path_within_base_lexical(
        base_abs,
        candidate,
        description=description,
        error_cls=error_cls,
    )


def safe_join_relative_under_base(
    *,
    base_path: str,
    relative_path: str,
    description: str,
    error_cls: type[Exception] = ValueError,
    base_error_message: str | None = None,
    relative_error_message: str | None = None,
    absolute_error_message: str | None = None,
) -> str:
    if not base_path.strip():
        raise error_cls(base_error_message or f"{description} base path is not configured.")
    if not relative_path.strip():
        raise error_cls(relative_error_message or f"{description} relative path is required.")
    if os.path.isabs(relative_path):
        raise error_cls(
            absolute_error_message or f"{description} absolute paths are not permitted.",
        )
    base_real = os.path.realpath(base_path)
    candidate = os.path.realpath(os.path.join(base_real, relative_path))
    return ensure_path_within_base(
        base_real,
        candidate,
        description=description,
        error_cls=error_cls,
    )
