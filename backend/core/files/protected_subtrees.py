"""SoAI - Generic Files exclusion of server-owned subtrees [backend/core/files/protected_subtrees.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import stat
from collections.abc import Callable, Iterable
from functools import partial

from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.concurrency.path_tree_lock import normalize_filesystem_lock_path
from core.errors.exceptions import SecurityError
from core.files.file_identity import FileIdentity
from core.files.path_policy import is_path_inside_directory
from core.files.windows_reparse_points import is_windows_reparse_point
from core.filesystem.path_coercion import remove_windows_path_namespace

__all__ = (
    "ProtectedFileAccessError",
    "ProtectedFileRoots",
    "is_protected_file_path",
    "require_unprotected_file_path",
    "check_file_access",
)


class ProtectedFileAccessError(SecurityError):
    public_message: str | None = (
        "This operation would access protected application-owned files. "
        "Select a different file or directory."
    )


def is_protected_file_path(
    path: str, protected_paths: tuple[str, ...], *, include_descendants: bool = False
) -> bool:
    return ProtectedFileRoots(protected_paths).matches(
        path, include_descendants=include_descendants
    )


class ProtectedFileRoots:
    def __init__(self, paths: tuple[str, ...]) -> None:
        self._roots = paths
        self._forms = tuple(dict.fromkeys(form for path in paths for form in _path_forms(path)))

    def matches(self, path: str, *, include_descendants: bool = False) -> bool:
        return self.batch_matcher(include_descendants)(path)

    def batch_matcher(self, include_descendants: bool = False) -> Callable[[str], bool]:
        links: set[tuple[int, int]] | None = None

        def matches(path: str) -> bool:
            nonlocal links
            if not self._forms:
                return False
            try:
                metadata = os.stat(path)
            except (FileNotFoundError, NotADirectoryError):
                return self.matches_location(path, include_descendants)
            if _has_multiple_file_links(metadata):
                if links is None:
                    links = _private_links(self._roots)
                if _file_key(metadata) in links:
                    return True
            return self.matches_location(path, include_descendants)

        return matches

    def matches_location(self, path: str, include_descendants: bool) -> bool:
        return any(
            is_path_inside_directory(protected, candidate)
            or (include_descendants and is_path_inside_directory(candidate, protected))
            for candidate in _path_forms(path)
            for protected in self._forms
        )

    def filter_directory_entries(
        self,
        directory_path: str,
        entries: Iterable[os.DirEntry[str]],
        *,
        raise_if_cancelled: Callable[[], None],
    ) -> list[os.DirEntry[str]]:
        directory_forms = _path_forms(directory_path) if self._forms else ()
        if any(
            is_path_inside_directory(protected, directory)
            for directory in directory_forms
            for protected in self._forms
        ):
            raise_if_cancelled()
            return []
        protected_names = frozenset(
            os.path.basename(protected)
            for protected in self._forms
            if normalize_filesystem_lock_path(os.path.dirname(protected)) in directory_forms
        )
        private_links: set[tuple[int, int]] | None = None
        admitted: list[os.DirEntry[str]] = []
        for entry in entries:
            raise_if_cancelled()
            if self._forms:
                try:
                    needs_resolution = entry.is_symlink() or "\\" in entry.name
                    metadata = (
                        os.stat(entry.path, follow_symlinks=False)
                        if os.name == "nt"
                        else entry.stat(follow_symlinks=False)
                    )
                    if _has_multiple_file_links(metadata):
                        if private_links is None:
                            private_links = _private_links(self._roots, raise_if_cancelled)
                        if _file_key(metadata) in private_links:
                            continue
                    if os.name == "nt":
                        needs_resolution = needs_resolution or is_windows_reparse_point(metadata)
                except OSError:
                    needs_resolution = True
                if needs_resolution:
                    if self.matches(os.path.join(directory_path, entry.name)):
                        continue
                elif normalize_filesystem_lock_path(entry.name) in protected_names:
                    continue
            admitted.append(entry)
        return admitted


def _file_key(metadata: os.stat_result) -> tuple[int, int]:
    identity = FileIdentity.from_stat(metadata)
    return identity.device, identity.inode


def _private_links(
    roots: tuple[str, ...],
    check_cancelled: Callable[[], None] | None = None,
) -> set[tuple[int, int]]:
    links: set[tuple[int, int]] = set()
    pending: list[str] = []
    for root in roots:
        try:
            current = os.stat(root)
        except FileNotFoundError:
            continue
        if _has_multiple_file_links(current):
            links.add(_file_key(current))
        if stat.S_ISDIR(current.st_mode):
            pending.append(root)
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                if check_cancelled:
                    check_cancelled()
                current = os.stat(entry.path, follow_symlinks=False)
                if stat.S_ISDIR(current.st_mode):
                    if os.name == "nt" and is_windows_reparse_point(current):
                        raise OSError("Unresolved protected reparse point.")
                    pending.append(entry.path)
                elif _has_multiple_file_links(current):
                    links.add(_file_key(current))
    return links


def _has_multiple_file_links(metadata: os.stat_result) -> bool:
    return stat.S_ISREG(metadata.st_mode) and metadata.st_nlink > 1


def _path_forms(path: str) -> tuple[str, str]:
    return (
        normalize_filesystem_lock_path(remove_windows_path_namespace(os.path.abspath(path))),
        normalize_filesystem_lock_path(remove_windows_path_namespace(os.path.realpath(path))),
    )


def require_unprotected_file_path(
    path: str,
    protected_paths: tuple[str, ...],
    *,
    operation: str,
    include_descendants: bool = False,
) -> None:
    if is_protected_file_path(path, protected_paths, include_descendants=include_descendants):
        raise ProtectedFileAccessError(
            "Generic Files operation includes server-owned private content.", operation=operation
        )


async def check_file_access(
    path: str,
    protected_paths: tuple[str, ...],
    *,
    pool: BoundedBlockingPool | None,
    operation: str,
    include_descendants: bool = False,
) -> None:
    if protected_paths:
        await run_joined_thread_call(
            partial(
                require_unprotected_file_path,
                path,
                protected_paths,
                operation=operation,
                include_descendants=include_descendants,
            ),
            task_name=operation,
            pool=pool,
        )
