"""SoAI - File explorer search request options and cancellation [backend/features/api/routes/file_explorer/search_cancellation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from fastapi import Query

from core.files.directory_listing_models import DirectoryListingEntryType
from features.api.runtime.request_disconnect import run_with_request_disconnect_watch

if TYPE_CHECKING:
    from fastapi import Request

    from core.files.explorer_models import SearchResult
    from core.files.protocols_explorer import (
        FileExplorerSearchProtocol,
        FileSystemRootScopeProtocol,
    )

__all__ = (
    "DirectorySearchOptions",
    "directory_search_options",
    "run_file_explorer_directory_search_with_disconnect_watch",
)


@dataclass(frozen=True, slots=True)
class DirectorySearchOptions:
    query: str
    offset: int = 0
    case_sensitive: bool = False
    include_total: bool = False
    entry_type: DirectoryListingEntryType = "all"


def directory_search_options(
    query: str = Query(description="Search pattern (glob: *, ?, [abc])"),
    offset: int = Query(default=0, ge=0),
    case_sensitive: bool = Query(default=False),
    include_total: bool = Query(default=False, description="Scan full tree for exact total"),
    entry_type: Literal["all", "directory", "file"] = Query(default="all"),
) -> DirectorySearchOptions:
    return DirectorySearchOptions(
        query=query,
        offset=offset,
        case_sensitive=case_sensitive,
        include_total=include_total,
        entry_type=entry_type,
    )


async def run_file_explorer_directory_search_with_disconnect_watch(
    *,
    request: Request,
    file_explorer_search: FileExplorerSearchProtocol,
    root_scope: FileSystemRootScopeProtocol,
    path: str,
    limit: int | None,
    options: DirectorySearchOptions,
) -> SearchResult:
    async def run_search(cancellation_event: threading.Event) -> SearchResult:
        return await file_explorer_search.search_directory(
            root_scope,
            path,
            options.query,
            offset=options.offset,
            limit=limit,
            case_sensitive=options.case_sensitive,
            include_total=options.include_total,
            cancellation_event=cancellation_event,
            entry_type=options.entry_type,
        )

    return await run_with_request_disconnect_watch(
        request, run_search, cancel_operation_on_disconnect=True
    )
