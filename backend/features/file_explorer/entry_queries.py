"""SoAI - File explorer directory listing and metadata queries [backend/features/file_explorer/entry_queries.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import heapq
import os
import stat
from dataclasses import replace
from functools import partial

from core.concurrency.bounded_blocking import BoundedBlockingPool, run_bounded_blocking_call
from core.errors.exceptions import NotFoundError, SecurityError, StateError
from core.files.directory_size import read_directory_size_bytes
from core.files.explorer_models import FileEntryInfo, FileMetadata, ListDirectoryResult
from core.files.file_mime_metadata import MIME_SAMPLE_BYTES, resolve_file_preview_type
from core.files.protected_subtrees import ProtectedFileRoots, require_unprotected_file_path
from core.files.protocols_explorer import FileSystemRootScopeProtocol
from features.file_explorer.entry_metadata import build_file_entry_info
from features.file_explorer.internal_protocols import SecureFileOpsProtocol
from features.file_explorer.mime import (
    classify_file_entry_type,
    detect_mime_type,
    file_entry_type_sort_rank,
)
from features.file_explorer.workspace_hashing import read_workspace_hash

__all__ = (
    "build_file_metadata",
    "query_file_metadata",
    "build_list_directory_result",
)


def build_list_directory_result(
    *,
    secure_ops: SecureFileOpsProtocol,
    real_path: str,
    virtual_path: str,
    offset: int,
    limit: int,
    protected_paths: tuple[str, ...] = (),
) -> ListDirectoryResult:
    require_unprotected_file_path(
        real_path, protected_paths, operation="file_explorer.list_directory"
    )
    is_protected = ProtectedFileRoots(protected_paths).batch_matcher()
    raw_entries = [
        name
        for name in secure_ops.list_directory(real_path)
        if not is_protected(os.path.join(real_path, name))
    ]
    total = len(raw_entries)
    end_index = offset + limit
    if total and 0 < end_index < total:
        selected = heapq.nsmallest(end_index, raw_entries)
        page = selected[offset:end_index]
    else:
        raw_entries.sort()
        page = raw_entries[offset:end_index]
    entries: list[FileEntryInfo] = []
    for entry_name in page:
        try:
            entry_stat = secure_ops.stat_entry(real_path, entry_name)
        except (NotFoundError, OSError):
            continue
        is_dir = stat.S_ISDIR(entry_stat.st_mode)
        entries.append(build_file_entry_info(entry_name, entry_stat, is_dir))
    return ListDirectoryResult(
        path=virtual_path,
        entries=entries,
        total=total,
        offset=offset,
        limit=limit,
    )


def build_file_metadata(
    *,
    secure_ops: SecureFileOpsProtocol,
    real_path: str,
    virtual_path: str,
    protected_paths: tuple[str, ...] = (),
) -> tuple[FileMetadata, os.stat_result]:
    require_unprotected_file_path(
        real_path, protected_paths, operation="file_explorer.get_metadata", include_descendants=True
    )
    entry_stat = secure_ops.stat_path(real_path)
    is_dir = stat.S_ISDIR(entry_stat.st_mode)
    name = os.path.basename(real_path) or "/"
    mime = detect_mime_type(name, is_dir)
    if stat.S_ISREG(entry_stat.st_mode):
        try:
            sample = secure_ops.read_bytes_sample(real_path, max_bytes=MIME_SAMPLE_BYTES)
        except (NotFoundError, SecurityError, StateError, OSError):
            mime = "application/octet-stream"
        else:
            mime = resolve_file_preview_type(
                sample, name, mime, truncated=entry_stat.st_size > len(sample)
            )
    type_id = classify_file_entry_type(name, mime, is_directory=is_dir)
    perm_str = stat.filemode(entry_stat.st_mode)
    metadata = FileMetadata(
        name=name,
        path=virtual_path,
        is_directory=is_dir,
        size=0 if is_dir else entry_stat.st_size,
        modified_at_ms=int(entry_stat.st_mtime_ns // 1_000_000),
        mime_type=mime,
        type_id=type_id,
        type_rank=file_entry_type_sort_rank(type_id),
        permissions=perm_str,
        sha256=None,
    )
    return metadata, entry_stat


async def query_file_metadata(
    root_scope: FileSystemRootScopeProtocol,
    virtual_path: str,
    secure_ops: SecureFileOpsProtocol,
    pool: BoundedBlockingPool,
    directory_pool: BoundedBlockingPool | None,
    *,
    include_hash: bool,
) -> FileMetadata:
    real_path = await run_bounded_blocking_call(pool, root_scope.resolve, virtual_path)

    metadata, entry_stat = await run_bounded_blocking_call(
        pool,
        partial(
            build_file_metadata,
            secure_ops=secure_ops,
            real_path=real_path,
            virtual_path=virtual_path,
            protected_paths=root_scope.protected_paths,
        ),
    )
    if metadata.is_directory:
        if directory_pool is None:
            raise StateError("File explorer directory queries have not been initialized.")
        size = await read_directory_size_bytes(root_scope.root_path, real_path, directory_pool)
        return replace(metadata, size=size)
    if include_hash:
        sha256 = await read_workspace_hash(root_scope, real_path, pool, expected_stat=entry_stat)
        return replace(metadata, sha256=sha256)
    return metadata
