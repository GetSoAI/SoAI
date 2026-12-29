"""SoAI - MCP glob_files matching and sorting [backend/mcp/tools/glob_files_sorting.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import heapq
import os
from collections.abc import Iterator
from dataclasses import dataclass
from fnmatch import fnmatch
from threading import Event, Lock

from core.files.protected_subtrees import ProtectedFileRoots, require_unprotected_file_path
from mcp.tools.error import MCPToolError

__all__ = (
    "GlobFilesSearchResult",
    "GlobSearchProgress",
    "collect_glob_matches_sorted",
    "validate_glob_sort",
)


@dataclass(frozen=True, slots=True)
class GlobFilesSearchResult:
    matches: list[str]
    total_matches: int


@dataclass(frozen=True, slots=True)
class _GlobMatchCandidate:
    path: str
    relative_posix_path: str
    modified_time_ns: int


@dataclass(frozen=True, slots=True)
class _SortTextKey:
    descending: bool
    value: str

    def __lt__(self, other: _SortTextKey) -> bool:
        if self.descending != other.descending:
            return self.descending < other.descending
        if self.descending:
            return self.value > other.value
        return self.value < other.value


_GLOB_SORT_MODIFIED_DESC: str = "modified_desc"
_GLOB_SORT_MODIFIED_ASC: str = "modified_asc"
_GLOB_SORT_NAME_ASC: str = "name_asc"
_GLOB_SORT_NAME_DESC: str = "name_desc"

_SUPPORTED_GLOB_SORTS: tuple[str, ...] = (
    _GLOB_SORT_MODIFIED_DESC,
    _GLOB_SORT_MODIFIED_ASC,
    _GLOB_SORT_NAME_ASC,
    _GLOB_SORT_NAME_DESC,
)


def validate_glob_sort(sort: str) -> str:
    normalized_sort = str(sort or "").strip()
    if normalized_sort in _SUPPORTED_GLOB_SORTS:
        return normalized_sort
    supported_text = ", ".join(_SUPPORTED_GLOB_SORTS)
    raise ValueError(
        f"Unsupported sort: {normalized_sort or '(empty)'} (supported: {supported_text})",
    )


def _candidate_matches_patterns(
    *,
    candidate_basename: str,
    candidate_relative_posix_path: str,
    patterns_to_try: list[str],
) -> bool:
    for pattern in patterns_to_try:
        if pattern and (
            fnmatch(candidate_relative_posix_path, pattern) or fnmatch(candidate_basename, pattern)
        ):
            return True
    return False


def _build_worst_key(candidate: _GlobMatchCandidate, *, sort: str) -> tuple[int, _SortTextKey]:
    relpath = candidate.relative_posix_path
    if sort == _GLOB_SORT_MODIFIED_DESC:
        return (candidate.modified_time_ns, _SortTextKey(descending=True, value=relpath))
    if sort == _GLOB_SORT_MODIFIED_ASC:
        return (-candidate.modified_time_ns, _SortTextKey(descending=True, value=relpath))
    if sort == _GLOB_SORT_NAME_ASC:
        return (0, _SortTextKey(descending=True, value=relpath))
    if sort == _GLOB_SORT_NAME_DESC:
        return (0, _SortTextKey(descending=False, value=relpath))
    raise ValueError(f"Unsupported sort: {sort}")


def _sort_candidates_for_output(
    candidates: list[_GlobMatchCandidate],
    *,
    sort: str,
) -> list[_GlobMatchCandidate]:
    if sort == _GLOB_SORT_MODIFIED_DESC:
        return sorted(
            candidates,
            key=lambda item: (-item.modified_time_ns, item.relative_posix_path),
        )
    if sort == _GLOB_SORT_MODIFIED_ASC:
        return sorted(
            candidates,
            key=lambda item: (item.modified_time_ns, item.relative_posix_path),
        )
    if sort == _GLOB_SORT_NAME_ASC:
        return sorted(candidates, key=lambda item: item.relative_posix_path)
    if sort == _GLOB_SORT_NAME_DESC:
        return sorted(candidates, key=lambda item: item.relative_posix_path, reverse=True)
    raise ValueError(f"Unsupported sort: {sort}")


class GlobSearchProgress:
    def __init__(self) -> None:
        self._lock = Lock()
        self._counts = (0, 0)

    def update(self, directories: int, matches: int) -> None:
        with self._lock:
            self._counts = (directories, matches)

    def snapshot(self) -> tuple[int, int]:
        with self._lock:
            return self._counts


def collect_glob_matches_sorted(
    *,
    root_dir: str,
    patterns_to_try: list[str],
    limit: int,
    sort: str,
    protected_paths: tuple[str, ...],
    cancelled: Event | None = None,
    progress: GlobSearchProgress | None = None,
) -> GlobFilesSearchResult:
    require_unprotected_file_path(root_dir, protected_paths, operation="mcp.files.glob")
    validated_sort = validate_glob_sort(sort)
    normalized_limit = max(1, int(limit))
    requires_modified_time = validated_sort in (
        _GLOB_SORT_MODIFIED_DESC,
        _GLOB_SORT_MODIFIED_ASC,
    )

    best_heap: list[tuple[tuple[int, _SortTextKey], _GlobMatchCandidate]] = []
    total_matches = 0

    protected = ProtectedFileRoots(protected_paths)

    def raise_if_cancelled() -> None:
        if cancelled is not None and cancelled.is_set():
            raise asyncio.CancelledError

    def candidates(iterator: Iterator[os.DirEntry[str]], prefix: str) -> Iterator[os.DirEntry[str]]:
        for entry in iterator:
            raise_if_cancelled()
            if entry.is_dir(follow_symlinks=False) or _candidate_matches_patterns(
                candidate_basename=entry.name,
                candidate_relative_posix_path=f"{prefix}{entry.name}",
                patterns_to_try=patterns_to_try,
            ):
                yield entry

    def consider_candidate(entry: os.DirEntry[str], relative: str) -> None:
        nonlocal total_matches
        candidate = _GlobMatchCandidate(
            path=entry.path,
            relative_posix_path=relative,
            modified_time_ns=(
                entry.stat(follow_symlinks=False).st_mtime_ns if requires_modified_time else 0
            ),
        )
        total_matches += 1
        worst_key = _build_worst_key(candidate, sort=validated_sort)
        if len(best_heap) < normalized_limit:
            heapq.heappush(best_heap, (worst_key, candidate))
            return
        if worst_key > best_heap[0][0]:
            heapq.heapreplace(best_heap, (worst_key, candidate))

    visited = 0
    pending = [(root_dir, "")]
    try:
        while pending:
            raise_if_cancelled()
            directory, prefix = pending.pop()
            if prefix and os.path.islink(directory):
                continue
            with os.scandir(directory) as iterator:
                entries = protected.filter_directory_entries(
                    directory, candidates(iterator, prefix), raise_if_cancelled=raise_if_cancelled
                )
            for entry in entries:
                raise_if_cancelled()
                relative = f"{prefix}{entry.name}"
                if entry.is_dir(follow_symlinks=False):
                    pending.append((entry.path, f"{relative}/"))
                    if not _candidate_matches_patterns(
                        candidate_basename=entry.name,
                        candidate_relative_posix_path=relative,
                        patterns_to_try=patterns_to_try,
                    ):
                        continue
                consider_candidate(entry, relative)
            visited += 1
            if progress is not None:
                progress.update(visited, total_matches)
        raise_if_cancelled()
    except OSError as exception:
        raise MCPToolError(
            -32603, "Failed to scan directory entries for glob_files."
        ) from exception

    selected = [candidate for _, candidate in best_heap]
    ordered = _sort_candidates_for_output(selected, sort=validated_sort)
    return GlobFilesSearchResult(
        matches=[candidate.path for candidate in ordered],
        total_matches=total_matches,
    )
