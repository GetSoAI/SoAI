"""SoAI - File explorer search service [backend/features/file_explorer/search_service.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import fnmatch
import os
import stat
import sys
import threading
from collections import deque
from collections.abc import Generator
from contextlib import ExitStack, contextmanager

from core.concurrency.cancellation import TaskCancelledError
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.config.protocols import ConfigProtocol
from core.errors.exceptions import ConflictError, NotFoundError, SecurityError, ValidationError
from core.files.directory_listing_models import DirectoryListingEntryType
from core.files.explorer_models import SearchResult, SearchResultEntry
from core.files.file_identity import FileIdentity
from core.files.managed_path_access import open_managed_directory_descriptor, stat_managed_path
from core.files.managed_storage_errors import FileStorageSecurityError
from core.files.protected_subtrees import ProtectedFileRoots
from core.files.protocols_explorer import FileSystemRootScopeProtocol
from core.files.windows_managed_path_handles import open_windows_managed_path_handles
from core.files.windows_reparse_points import is_windows_reparse_point
from core.filesystem.path_coercion import normalize_filesystem_path
from features.file_explorer.entry_metadata import build_file_entry_info
from features.file_explorer.path_resolution import canonicalize_virtual_path
from features.file_explorer.search_dependencies import (
    FileExplorerSearchServiceDependencies,
)

__all__ = ("FILE_EXPLORER_SEARCH_RESULT_LIMIT_MAX", "FileExplorerSearchService")

FILE_EXPLORER_SEARCH_RESULT_LIMIT_MAX = 5000


class FileExplorerSearchService:
    __slots__ = (
        "_config",
        "_listing_pagination_limit",
        "_search_pool",
    )

    def __init__(self, deps: FileExplorerSearchServiceDependencies) -> None:
        self._config: ConfigProtocol = deps.config
        self._listing_pagination_limit = 100
        self._search_pool = deps.search_pool

    def initialize(self) -> None:
        listing_limit = self._config.get_int("DATA.FILE_EXPLORER.LISTING_PAGINATION_LIMIT")
        if listing_limit <= 0:
            listing_limit = 200
        self._listing_pagination_limit = min(
            int(listing_limit),
            FILE_EXPLORER_SEARCH_RESULT_LIMIT_MAX,
        )

    async def search_directory(
        self,
        root_scope: FileSystemRootScopeProtocol,
        virtual_path: str,
        query: str,
        *,
        offset: int = 0,
        limit: int | None = None,
        case_sensitive: bool = False,
        include_total: bool = False,
        cancellation_event: threading.Event | None = None,
        entry_type: DirectoryListingEntryType = "all",
    ) -> SearchResult:
        raw_limit = limit if limit is not None else self._listing_pagination_limit
        effective_limit = min(max(1, raw_limit), FILE_EXPLORER_SEARCH_RESULT_LIMIT_MAX)
        effective_offset = max(0, offset)
        scanner_cancellation_event = cancellation_event or threading.Event()

        def _sync_search() -> SearchResult:
            canonical_path = canonicalize_virtual_path(root_scope, virtual_path)
            real_path = root_scope.resolve(canonical_path)
            match_func = fnmatch.fnmatchcase if case_sensitive else fnmatch.fnmatch
            has_glob = any(char in query for char in ("*", "?", "["))
            raw_pattern = query if case_sensitive else query.lower()
            query_pattern = raw_pattern if has_glob else f"*{raw_pattern}*"
            total = 0
            scanned = 0
            page: list[SearchResultEntry] = []
            start_index = effective_offset
            end_index = start_index + effective_limit
            display_virtual_path = _display_virtual_path_for_error(canonical_path)

            def raise_if_cancelled() -> None:
                if scanner_cancellation_event.is_set():
                    raise TaskCancelledError(
                        "file_explorer_search",
                        "File explorer search was cancelled.",
                    )

            @contextmanager
            def read_directory_entries(
                directory_path: str,
                expected_identity: FileIdentity | None,
                *,
                strict: bool,
            ) -> Generator[list[os.DirEntry[str]]]:
                raise_if_cancelled()
                if strict:
                    if not os.path.exists(directory_path):
                        _raise_search_root_not_found(display_virtual_path)
                    if not os.path.isdir(directory_path):
                        _raise_search_root_not_directory(display_virtual_path)
                with ExitStack() as ownership:
                    entries: list[os.DirEntry[str]] = []
                    opened_identity: FileIdentity | None = None
                    try:
                        scan_target: str | int
                        if os.name == "nt":
                            opened_path = ownership.enter_context(
                                open_windows_managed_path_handles(
                                    root_scope.root_path, directory_path, require_directory=True
                                )
                            )
                            scan_target = normalize_filesystem_path(opened_path.path)
                            opened_identity = FileIdentity.from_stat(opened_path.stat_result)
                        else:
                            descriptor = ownership.enter_context(
                                open_managed_directory_descriptor(
                                    root_scope.root_path, directory_path
                                )
                            )
                            scan_target = descriptor
                            opened_identity = FileIdentity.from_stat(os.fstat(descriptor))
                        if (
                            expected_identity is not None
                            and not expected_identity.matches_file_object(opened_identity)
                        ):
                            raise ConflictError("Search directory was replaced during traversal.")
                        protected = ProtectedFileRoots(root_scope.protected_paths)
                        with os.scandir(scan_target) as iterator:
                            entries = protected.filter_directory_entries(
                                directory_path, iterator, raise_if_cancelled=raise_if_cancelled
                            )
                    except (FileStorageSecurityError, OSError) as exception:
                        if isinstance(exception, FileStorageSecurityError) and not isinstance(
                            exception.__cause__, FileNotFoundError | PermissionError
                        ):
                            raise
                        if strict:
                            if isinstance(exception.__cause__, FileNotFoundError) or isinstance(
                                exception, FileNotFoundError
                            ):
                                _raise_search_root_not_found(display_virtual_path, cause=exception)
                            _raise_search_root_not_accessible(display_virtual_path, cause=exception)
                        opened_identity = None
                        entries = []
                    entries.sort(key=lambda entry: entry.name)
                    try:
                        yield entries
                    finally:
                        if sys.exception() is None and opened_identity is not None:
                            current_identity: FileIdentity | None
                            try:
                                if os.name == "nt":
                                    current_status = stat_managed_path(
                                        root_scope.root_path, directory_path
                                    )
                                else:
                                    with open_managed_directory_descriptor(
                                        root_scope.root_path, directory_path
                                    ) as current_descriptor:
                                        current_status = os.fstat(current_descriptor)
                                current_identity = FileIdentity.from_stat(current_status)
                            except FileStorageSecurityError as exception:
                                if not isinstance(exception.__cause__, FileNotFoundError):
                                    raise
                                if strict:
                                    _raise_search_root_not_found(
                                        display_virtual_path, cause=exception
                                    )
                                current_identity = None
                            if (
                                current_identity is not None
                                and not opened_identity.matches_file_object(current_identity)
                            ):
                                raise ConflictError(
                                    "Search directory was replaced during traversal."
                                )

            def append_result(
                entry: os.DirEntry[str],
                entry_stat: os.stat_result,
                is_dir: bool,
                virtual_entry_path: str,
            ) -> None:
                nonlocal total
                match_index = total
                total = match_index + 1
                if start_index <= match_index < end_index:
                    entry_info = build_file_entry_info(entry.name, entry_stat, is_dir)
                    page.append(
                        SearchResultEntry(
                            path=virtual_entry_path,
                            name=entry_info.name,
                            is_directory=entry_info.is_directory,
                            size=entry_info.size,
                            modified_at_ms=entry_info.modified_at_ms,
                            mime_type=entry_info.mime_type,
                            type_id=entry_info.type_id,
                            type_rank=entry_info.type_rank,
                            permissions=entry_info.permissions,
                        ),
                    )

            def scan_tree() -> bool:
                nonlocal scanned
                directory_queue: deque[tuple[str, FileIdentity | None]] = deque([(real_path, None)])
                while directory_queue:
                    raise_if_cancelled()
                    directory_path, expected_identity = directory_queue.popleft()
                    with read_directory_entries(
                        directory_path,
                        expected_identity,
                        strict=directory_path == real_path,
                    ) as entries:
                        for entry in entries:
                            raise_if_cancelled()
                            scanned += 1
                            name_to_check = entry.name if case_sensitive else entry.name.lower()
                            name_matches = match_func(name_to_check, query_pattern)
                            try:
                                if not name_matches and not entry.is_dir(follow_symlinks=False):
                                    continue
                                entry_stat = entry.stat(follow_symlinks=False)
                                if os.name == "nt" and stat.S_ISDIR(entry_stat.st_mode):
                                    entry_stat = os.stat(
                                        os.path.join(directory_path, entry.name),
                                        follow_symlinks=False,
                                    )
                            except OSError:
                                continue
                            is_dir = stat.S_ISDIR(entry_stat.st_mode)
                            if name_matches and _entry_type_admits(entry_type, is_dir):
                                try:
                                    virtual_entry_path = root_scope.to_virtual_path(
                                        os.path.join(directory_path, entry.name)
                                    )
                                except SecurityError:
                                    virtual_entry_path = None
                                if virtual_entry_path is not None:
                                    append_result(entry, entry_stat, is_dir, virtual_entry_path)
                            if not include_total and total > end_index:
                                return True
                            if is_dir and not is_windows_reparse_point(entry_stat):
                                directory_queue.append(
                                    (
                                        os.path.join(directory_path, entry.name),
                                        FileIdentity.from_stat(entry_stat),
                                    )
                                )
                return False

            truncated = scan_tree()
            return SearchResult(
                query=query,
                search_root=canonical_path,
                entries=page,
                total=total,
                offset=effective_offset,
                limit=effective_limit,
                truncated=truncated,
                scanned_entries=scanned,
            )

        return await run_joined_thread_call(
            _sync_search,
            task_name="file-explorer-directory-search",
            on_cancel=scanner_cancellation_event.set,
            pool=self._search_pool,
        )


def _entry_type_admits(entry_type: DirectoryListingEntryType, is_directory: bool) -> bool:
    return entry_type == "all" or is_directory == (entry_type == "directory")


def _display_virtual_path_for_error(virtual_path: str) -> str:
    stripped = virtual_path.rstrip("/")
    if not stripped:
        return "/"
    name = os.path.basename(stripped)
    return name or "/"


def _raise_search_root_not_found(
    display_virtual_path: str,
    *,
    cause: BaseException | None = None,
) -> None:
    if cause is None:
        raise NotFoundError(
            f"Directory not found: '{display_virtual_path}'.",
            operation="file_explorer.search_directory",
        )
    raise NotFoundError(
        f"Directory not found: '{display_virtual_path}'.",
        operation="file_explorer.search_directory",
    ) from cause


def _raise_search_root_not_directory(display_virtual_path: str) -> None:
    raise ValidationError(f"Path is not a directory: '{display_virtual_path}'.")


def _raise_search_root_not_accessible(
    display_virtual_path: str,
    *,
    cause: BaseException | None = None,
) -> None:
    if cause is None:
        raise ValidationError(f"Directory is not accessible: '{display_virtual_path}'.")
    raise ValidationError(f"Directory is not accessible: '{display_virtual_path}'.") from cause
