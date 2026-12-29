"""SoAI - Core files protocols [backend/core/files/protocols.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from core.files.protocols_archives import RarArchiveMemberProtocol, RarFileProtocol
from core.files.protocols_database import DatabaseFilesProtocol
from core.files.protocols_explorer import (
    FileExplorerBatchProtocol,
    FileExplorerCoreProtocol,
    FileExplorerDownloadProtocol,
    FileExplorerListingProtocol,
    FileExplorerSearchProtocol,
    FileExplorerTaskLauncherProtocol,
)
from core.files.protocols_manager import FileManagerProtocol
from core.files.protocols_streams import FileParserProtocol, SeekableStreamProtocol
from core.files.types import DocumentReadResult

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.types import ParseProgressCallback
    from core.runtime.request_context import RequestContext
    from core.studio.artifact_refresh import StudioArtifactSnapshot
    from core.tool_calls.current_tool_call import CurrentToolCallIdentity
    from core.types.json import JSONDict

__all__ = (
    "DatabaseFilesProtocol",
    "DescriptorConversionLimitsProtocol",
    "DocumentReadResult",
    "DocumentReaderProtocol",
    "FileExplorerBatchProtocol",
    "FileExplorerCoreProtocol",
    "FileExplorerDownloadProtocol",
    "FileExplorerListingProtocol",
    "FileExplorerSearchProtocol",
    "FileExplorerTaskLauncherProtocol",
    "FileConversionToolProtocol",
    "FileManagerProtocol",
    "FileParserProtocol",
    "FileParserRegistryFactoryProtocol",
    "FilesPathResolverProtocol",
    "RarArchiveMemberProtocol",
    "RarFileProtocol",
    "SeekableStreamProtocol",
)


class DescriptorConversionLimitsProtocol(Protocol):
    @property
    def input_bytes(self) -> int: ...

    @property
    def output_bytes(self) -> int: ...


class FileConversionToolProtocol(Protocol):
    async def execute(
        self,
        arguments: JSONDict | StudioArtifactSnapshot,
        *,
        workspace: str,
        caller: CurrentToolCallIdentity,
        context: RequestContext,
        deadline: MonotonicDeadline,
    ) -> JSONDict: ...


class DocumentReaderProtocol(Protocol):
    async def read_document_to_text(
        self,
        *,
        file_path: str,
        ocr_language: str,
        parser_registry: dict[str, FileParserProtocol],
        parse_timeout_sec: float,
        max_chars: int,
        offset_chars: int,
        display_name: str | None = None,
        request_context: RequestContext,
        cancellation_token: CancellationTokenProtocol | None = None,
        progress_callback: ParseProgressCallback | None = None,
    ) -> DocumentReadResult: ...


class FilesPathResolverProtocol(Protocol):
    def resolve_path(self, path: str) -> str: ...


class FileParserRegistryFactoryProtocol(Protocol):
    def __call__(self) -> dict[str, FileParserProtocol]: ...
